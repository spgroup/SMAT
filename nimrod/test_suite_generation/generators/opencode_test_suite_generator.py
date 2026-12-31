from typing import Any, Dict, Optional
from nimrod.test_suite_generation.generators.test_suite_generator import TestSuiteGenerator

class OpencodeTestSuiteGenerator(TestSuiteGenerator):
    def __init__(self, java_tool, params: Optional[Dict[str, Any]] = None):
        super().__init__(java_tool)
        pass
    
    def get_generator_tool_name(self) -> str:
        return "OPENCODE"
    
    def _execute_tool_for_tests_generation(self):
        pass
        
    def _get_test_suite_class_names(self):
        pass
    
    def _get_test_suite_class_paths(self):
        pass
    
