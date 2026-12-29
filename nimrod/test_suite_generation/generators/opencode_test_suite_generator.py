import json
import logging
import os
import re
import shutil
import subprocess
from typing import Any, List, Tuple

import tree_sitter_java as tsjava
from tree_sitter import Language, Parser

from nimrod.core.merge_scenario_under_analysis import MergeScenarioUnderAnalysis
from nimrod.test_suite_generation.generators.test_suite_generator import TestSuiteGenerator
from nimrod.tests.utils import get_config
from nimrod.tools.bin import HAMCREST, JUNIT
from nimrod.utils import fetch_source_code_branch

DEFAULT_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "opencode_prompt.txt")

POM_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <groupId>smat.opencode</groupId>
  <artifactId>smat-opencode-tests</artifactId>
  <version>1.0</version>
  <properties>
    <maven.compiler.source>{java_version}</maven.compiler.source>
    <maven.compiler.target>{java_version}</maven.compiler.target>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>
  <dependencies>
{dependencies}
  </dependencies>
</project>
"""

DEPENDENCY_TEMPLATE = """    <dependency>
      <groupId>{group}</groupId>
      <artifactId>{artifact}</artifactId>
      <version>{version}</version>
      <scope>system</scope>
      <systemPath>{path}</systemPath>
    </dependency>"""

OPENCODE_CONFIG = {
    "$schema": "https://opencode.ai/config.json",
    "permission": {"edit": "allow", "bash": "allow", "webfetch": "deny"},
}

JAVA_LANGUAGE = Language(tsjava.language())


class OpenCodeTestSuiteGenerator(TestSuiteGenerator):
    """Runs the OpenCode CLI agent in a scaffolded Maven project and collects the JUnit 4 tests it writes."""

    def __init__(self, java_tool) -> None:
        super().__init__(java_tool)
        params = get_config().get("opencode_params", {})
        self.model: str = params.get("model", "")
        self.timeout_seconds = int(params.get("timeout_seconds", 1800))
        self.prompt_template_path: str = params.get("prompt_template_path") or DEFAULT_PROMPT_PATH
        self.java_version: str = str(params.get("java_version", "1.8"))

    def get_generator_tool_name(self) -> str:
        return "OPENCODE"

    def _execute_tool_for_tests_generation(self, input_jar: str, test_suite_path: str, scenario: MergeScenarioUnderAnalysis, use_determinism: bool) -> None:
        if use_determinism:
            logging.warning("OpenCode generation is not deterministic; ignoring generate_deterministic_test_suites")

        workspace = os.path.join(test_suite_path, "workspace")
        self._scaffold_workspace(workspace, input_jar, scenario)
        self._run_opencode(workspace, self._build_prompt(input_jar, scenario))

        test_dir = os.path.join(workspace, "src", "test", "java")
        java_files = sorted(
            os.path.join(root, f) for root, _, files in os.walk(test_dir) for f in files if f.endswith(".java"))
        for i, java_file in enumerate(java_files):
            with open(java_file, "r", encoding="utf-8") as f:
                source = f.read()
            for class_name, content in split_test_class(source, i):
                with open(os.path.join(test_suite_path, f"{class_name}.java"), "w", encoding="utf-8") as f:
                    f.write(content)

    def _scaffold_workspace(self, workspace: str, input_jar: str, scenario: MergeScenarioUnderAnalysis) -> None:
        os.makedirs(os.path.join(workspace, "src", "test", "java"), exist_ok=True)

        # input_jar may be a classpath (jar:dep:dep), each entry becomes a system dependency
        deps = [("junit", "junit", "4.12", JUNIT), ("org.hamcrest", "hamcrest-core", "1.3", HAMCREST)]
        for n, entry in enumerate(p for p in input_jar.split(os.pathsep) if p):
            deps.append(("smat.scenario", f"scenario-jar-{n}", "1.0", os.path.abspath(entry)))
        dependencies = "\n".join(
            DEPENDENCY_TEMPLATE.format(group=g, artifact=a, version=v, path=p) for g, a, v, p in deps)
        with open(os.path.join(workspace, "pom.xml"), "w", encoding="utf-8") as f:
            f.write(POM_TEMPLATE.format(java_version=self.java_version, dependencies=dependencies))

        with open(os.path.join(workspace, "opencode.json"), "w", encoding="utf-8") as f:
            json.dump(OPENCODE_CONFIG, f, indent=2)
        with open(os.path.join(workspace, "targets.json"), "w", encoding="utf-8") as f:
            json.dump(scenario.targets, f, indent=2)

        # Best effort: source of each target class (base/left/right/merge) when the jar layout provides it
        for class_name in scenario.targets:
            try:
                _, _, source_paths = fetch_source_code_branch(input_jar, scenario.jar_type, class_name, scenario.project_name)
            except (FileNotFoundError, ValueError) as e:
                logging.info("No source code available for %s: %s", class_name, e)
                continue
            dest = os.path.join(workspace, "sources", class_name.split(".")[-1])
            os.makedirs(dest, exist_ok=True)
            for version, source_path in source_paths.items():
                shutil.copy(source_path, os.path.join(dest, f"{version}.java"))

    def _build_prompt(self, input_jar: str, scenario: MergeScenarioUnderAnalysis) -> str:
        with open(self.prompt_template_path, "r", encoding="utf-8") as f:
            prompt = f.read()
        branch = next((b for b in ["base", "left", "right", "merge"] if b in input_jar), "")
        values = {
            "project_name": scenario.project_name,
            "targets": json.dumps(scenario.targets, indent=2),
            "jar_path": input_jar,
            "branch": branch,
        }
        # Plain replace instead of str.format so Java braces in the template need no escaping
        for key, value in values.items():
            prompt = prompt.replace("{" + key + "}", value)
        return prompt

    def _run_opencode(self, workspace: str, prompt: str) -> None:
        command = ["opencode", "run"] + (["--model", self.model] if self.model else []) + [prompt]
        log_path = os.path.join(workspace, "opencode.log")
        try:
            result = subprocess.run(command, cwd=workspace, timeout=self.timeout_seconds, capture_output=True, text=True)
            log = result.stdout + result.stderr
            if result.returncode != 0:
                logging.error("OpenCode exited with code %d; collecting whatever tests were written", result.returncode)
        except subprocess.TimeoutExpired as e:
            logging.error("OpenCode timed out after %ds; collecting whatever tests were written", self.timeout_seconds)
            log = _to_text(e.stdout) + _to_text(e.stderr)
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(log)

    def _get_test_suite_class_paths(self, test_suite_path: str) -> List[str]:
        # Only top-level files: the workspace subfolder holds OpenCode's unsplit originals
        return sorted(os.path.join(test_suite_path, f) for f in os.listdir(test_suite_path) if f.endswith(".java"))

    def _get_test_suite_class_names(self, test_suite_path: str) -> List[str]:
        return [os.path.basename(p)[:-len(".java")] for p in self._get_test_suite_class_paths(test_suite_path)]


def _to_text(value) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", errors="ignore") if isinstance(value, bytes) else value


def _is_test_annotation(node, source: bytes) -> bool:
    if node.type not in ("marker_annotation", "annotation"):
        return False
    name = node.child_by_field_name("name")
    return name is not None and source[name.start_byte:name.end_byte].decode() in ("Test", "org.junit.Test")


def split_test_class(source_text: str, file_index: int) -> List[Tuple[str, str]]:
    """Splits a JUnit 4 class into one class per @Test, in the default package, named
    <Class>_<file_index>_<k> with the test method renamed test<file_index><k>,
    which is the naming the test suite executor expects from LLM generators."""
    source = source_text.encode("utf-8")
    tree = Parser(JAVA_LANGUAGE).parse(source)
    root = tree.root_node

    package = next((c for c in root.children if c.type == "package_declaration"), None)
    test_class = next((c for c in root.children if c.type == "class_declaration"), None)
    name_node = test_class.child_by_field_name("name") if test_class else None
    body = test_class.child_by_field_name("body") if test_class else None
    if name_node is None or body is None:
        return []
    class_name = source[name_node.start_byte:name_node.end_byte].decode()

    # (method name node, its @Test annotation nodes) for each test method in the top-level class
    tests: List[Tuple[Any, List[Any]]] = []
    for member in body.children:
        if member.type != "method_declaration":
            continue
        modifiers = next((c for c in member.children if c.type == "modifiers"), None)
        annotations = [a for a in (modifiers.children if modifiers else []) if _is_test_annotation(a, source)]
        if annotations:
            tests.append((member.child_by_field_name("name"), annotations))

    results = []
    for k, (method_name_node, _) in enumerate(tests):
        new_class = f"{class_name}_{file_index}_{k}"
        edits: List[Tuple[int, int, bytes]] = []
        if package is not None:
            package_name = source[package.start_byte:package.end_byte].decode().split()[1].rstrip(";")
            edits.append((package.start_byte, package.end_byte, f"import {package_name}.*;".encode()))
        for j, (_, annotations) in enumerate(tests):
            if j != k:
                edits.extend((a.start_byte, a.end_byte, b"") for a in annotations)
        edits.append((method_name_node.start_byte, method_name_node.end_byte, f"test{file_index}{k}".encode()))

        out = source
        for start, end, replacement in sorted(edits, reverse=True):
            out = out[:start] + replacement + out[end:]
        text = re.sub(rf"\b{re.escape(class_name)}\b", new_class, out.decode("utf-8"))
        results.append((new_class, text))
    return results
