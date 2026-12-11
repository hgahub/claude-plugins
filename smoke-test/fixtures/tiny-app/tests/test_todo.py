import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import todo  # noqa: E402


class TodoTest(unittest.TestCase):
    def test_add_then_list(self):
        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            os.chdir(d)
            try:
                self.assertEqual(todo.main(["add", "Buy", "milk"]), 0)
                self.assertEqual(todo.load(), [{"text": "Buy milk"}])
            finally:
                os.chdir(cwd)

    def test_usage(self):
        self.assertEqual(todo.main([]), 2)


if __name__ == "__main__":
    unittest.main()
