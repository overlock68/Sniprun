import unittest

from sniprun.adapters import (
    CppAdapter,
    GenericAdapter,
    PythonAdapter,
    RustAdapter,
    get_adapter,
)
from sniprun.cli import strip_ansi


class TestAdapters(unittest.TestCase):
    def test_strip_ansi(self):
        self.assertEqual(strip_ansi("\x1b[31mERROR\x1b[0m: bad"), "ERROR: bad")

    def test_python_pass_and_fail(self):
        adapter = get_adapter(["pytest", "-q"])
        self.assertIsInstance(adapter, PythonAdapter)
        ok = adapter.parse("12 passed in 0.45s\n", 0, 0.45)
        self.assertEqual(ok.status, "PASS")
        self.assertIn("12 passed", ok.summary_line)

        fail = adapter.parse(
            "FAILED tests/test_a.py::test_one - AssertionError\nE   assert 1 == 2\n",
            1,
            0.5,
        )
        self.assertEqual(fail.status, "FAIL")
        self.assertEqual(len(fail.errors), 2)

    def test_cpp_fail(self):
        adapter = get_adapter(["g++", "main.cpp"])
        self.assertIsInstance(adapter, CppAdapter)
        fail = adapter.parse(
            "In file included from main.cpp:1:\nmain.cpp:4:5: error: 'x' was not declared\n",
            1,
            0.2,
        )
        self.assertEqual(fail.status, "FAIL")
        self.assertEqual(fail.errors, ["main.cpp:4:5: error: 'x' was not declared"])

    def test_rust_pass_and_fail(self):
        adapter = get_adapter(["cargo", "test"])
        self.assertIsInstance(adapter, RustAdapter)
        ok = adapter.parse("test result: ok. 5 passed; 0 failed\n", 0, 1.1)
        self.assertEqual(ok.status, "PASS")
        self.assertIn("5 passed", ok.summary_line)

        fail = adapter.parse("error[E0425]: cannot find value `x`\n --> src/main.rs:2:5\n", 1, 0.4)
        self.assertEqual(fail.status, "FAIL")
        self.assertEqual(len(fail.errors), 2)

    def test_generic_fallback(self):
        adapter = get_adapter(["javac", "Main.java"])
        self.assertIsInstance(adapter, GenericAdapter)
        fail = adapter.parse("Main.java:3: error: ';' expected\n", 1, 0.3)
        self.assertEqual(fail.status, "FAIL")
        self.assertEqual(fail.errors, ["Main.java:3: error: ';' expected"])


if __name__ == "__main__":
    unittest.main()
