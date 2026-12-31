import logging
import os
from typing import Dict, Tuple


def find_source_code_paths(input_jar: str, jar_type: str, class_name: str, project_name: str) -> Dict[str, str]:
    """Finds the source code files for the given class name in the specified JAR path."""
    input_jar = input_jar.split(":")[0]
    if not os.path.exists(input_jar):
        logging.error("The provided jar path '%s' does not exist", input_jar)
        raise FileNotFoundError(f"The provided path '{input_jar}' does not exist")

    path_parts = input_jar.split(os.sep)
    if jar_type != "transformed" and jar_type != "original":
        raise ValueError("The provided path does not contain the expected jar type (transformed/original)")

    type_index = path_parts.index(jar_type)
    base_path = os.path.join("/", *path_parts[:type_index], "source")

    if not os.path.exists(base_path):
        raise FileNotFoundError(f"The base path '{base_path}' does not exist")

    java_files = {key: "" for key in ["base", "left", "right", "merge"]}

    for root, _, files in os.walk(base_path):
        java_candidates = [file for file in files if file.endswith(".java")]

        # Prioritize files within the class-named folder
        if os.path.basename(root) == class_name:
            for file in java_candidates:
                file_key = file.replace(".java", "")
                if file_key in java_files:
                    java_files[file_key] = os.path.join(root, file)

        # If any file is still missing, try to fill it in
        for file in java_candidates:
            file_key = file.replace(".java", "")
            if file_key in java_files and not java_files[file_key]:
                java_files[file_key] = os.path.join(root, file)

    missing_files = [key for key, path in java_files.items() if not path]
    if missing_files:
        raise FileNotFoundError(f"The following source code files were not found: {', '.join(missing_files)}")

    return java_files


def fetch_source_code_branch(input_jar: str, jar_type: str, class_name: str,
                             project_name: str) -> Tuple[str, str, Dict[str, str]]:
    """Retrieves the source code path and branch for the given JAR path."""
    source_code_paths = find_source_code_paths(input_jar, jar_type, class_name.split('.')[-1], project_name)
    branches = ["base", "left", "right", "merge"]

    branch = next((b for b in branches if b in input_jar), None)

    if branch:
        source_code_path = source_code_paths.get(branch)
        if source_code_path:
            return source_code_path, branch, source_code_paths

    available_branches = ", ".join(branches)
    raise ValueError(f"No corresponding branch found in '{input_jar}'. Available branches: {available_branches}")