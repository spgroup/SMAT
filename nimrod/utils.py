import logging
import os
import json
from typing import Dict


def get_class_files(path):
    return get_files(path, ext='.class')


def get_java_files(path):
    return get_files(path, ext='.java')


def get_files(path, root='', ext=None):
    files = []

    for node in os.listdir(path):
        node_path = os.path.join(path, node)
        if os.path.isdir(node_path):
            files += get_files(node_path, os.path.join(root, node), ext)
        elif ext is None or os.path.splitext(node_path)[1] == ext:
            files.append(os.path.join(root, node))

    return files


def generate_classpath(paths):
    return os.pathsep.join([p for p in paths if p is not None and len(p) > 0])


def package_to_dir(package):
    return package.replace('.', os.sep)


def dir_to_package(directory):
    return directory.replace(os.sep, '.')


def load_json(file_path):
    """Loads a JSON file and return its content as a dictionary"""
    with open(file_path, "r") as file:
        try:
            content = json.load(file)
        except json.JSONDecodeError:
            content = {}
    return content


def save_json(file_path, content):
    """Saves a dictionary as a JSON file"""
    try:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "w") as file:
            json.dump(content, file, indent=4)
    except (OSError, IOError) as e:
        print(f"Error saving JSON to {file_path}: {e}")


def find_source_code_paths(input_jar: str, jar_type: str, class_name: str, project_name: str) -> Dict[str, str]:
    """Finds the source code files for the given class name in the specified JAR path"""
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


def fetch_source_code_branch(input_jar: str, jar_type: str, class_name: str, project_name: str) -> tuple:
    """Retrieves the source code path and branch for the given JAR path"""
    source_code_paths = find_source_code_paths(input_jar, jar_type, class_name.split('.')[-1], project_name)
    branches = ["base", "left", "right", "merge"]

    branch = next((b for b in branches if b in input_jar), None)

    if branch:
        source_code_path = source_code_paths.get(branch)
        if source_code_path:
            return source_code_path, branch, source_code_paths

    available_branches = ", ".join(branches)
    raise ValueError(f"No corresponding branch found in '{input_jar}'. Available branches: {available_branches}")
