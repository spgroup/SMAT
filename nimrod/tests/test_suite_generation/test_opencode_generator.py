import os
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import MagicMock, patch

from nimrod.core.merge_scenario_under_analysis import MergeScenarioUnderAnalysis, ScenarioInformation
from nimrod.test_suite_generation.generators.opencode_test_suite_generator import (
    OpenCodeTestSuiteGenerator, split_test_class)

SOURCE = """package com.example;

import org.junit.Test;
import static org.junit.Assert.*;

public class CalcTest {
    private int helper() { return 1; }

    @Test
    public void addsNumbers() { assertEquals(2, new Calc().add(helper(), 1)); }

    @org.junit.Test(timeout = 1000)
    public void subtracts() { CalcTest.class.getName(); }
}
"""


class OpenCodeGeneratorTest(TestCase):
    def test_split_one_class_per_test(self):
        result = split_test_class(SOURCE, 0)

        self.assertEqual([name for name, _ in result], ["CalcTest_0_0", "CalcTest_0_1"])
        first, second = result[0][1], result[1][1]
        self.assertNotIn("package com.example;", first)
        self.assertIn("import com.example.*;", first)
        self.assertIn("public class CalcTest_0_0", first)
        self.assertIn("@Test\n    public void test00()", first)
        self.assertNotIn("@org.junit.Test", first)
        self.assertIn("private int helper()", first)
        self.assertIn("public void subtracts()", first)
        self.assertIn("public void test01()", second)
        self.assertIn("CalcTest_0_1.class", second)
        self.assertNotIn("@Test\n    public void addsNumbers", second)

    def test_split_without_tests_or_class(self):
        self.assertEqual(split_test_class("public class Empty {}", 0), [])
        self.assertEqual(split_test_class("interface I {}", 0), [])

    def test_generation_scaffolds_runs_and_splits(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar = os.path.join(tmp, "left.jar")
            open(jar, "w").close()
            suite = os.path.join(tmp, "suite")
            scenario = MergeScenarioUnderAnalysis("proj", True, ScenarioInformation("b", "l", "r", "m"),
                                                  {"com.example.Calc": ["add(int,int)"]},
                                                  ScenarioInformation("", jar, "", ""), "original")

            def fake_opencode(command, cwd, **kwargs):
                self.assertEqual(command[:2], ["opencode", "run"])
                self.assertIn("com.example.Calc", command[-1])
                with open(os.path.join(cwd, "src", "test", "java", "CalcTest.java"), "w") as f:
                    f.write(SOURCE)
                return subprocess.CompletedProcess(command, 0, "done", "")

            generator = OpenCodeTestSuiteGenerator(MagicMock())
            with patch("subprocess.run", side_effect=fake_opencode):
                generator._execute_tool_for_tests_generation(jar, suite, scenario, False)

            with open(os.path.join(suite, "workspace", "pom.xml")) as f:
                self.assertIn(f"<systemPath>{jar}</systemPath>", f.read())
            self.assertTrue(os.path.exists(os.path.join(suite, "workspace", "opencode.log")))
            self.assertEqual(generator._get_test_suite_class_names(suite), ["CalcTest_0_0", "CalcTest_0_1"])

