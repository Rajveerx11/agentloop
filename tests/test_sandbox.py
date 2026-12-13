import unittest
from unittest.mock import patch

from loop.contracts import ImportProblem
from loop.sandbox import check, probe


class Sandbox(unittest.TestCase):
    def test_real_function_hidden_cases_and_restrictions(self):
        probe()
        cases = [([1, 2], 3), ([], 0), ([-1], -1)]
        self.assertEqual(check('def solve(x): return sum(x)', cases), [])
        self.assertEqual(check('def solve(x): return len(x)', cases), [0, 2])
        self.assertEqual(check('def solve(x): return False', [([], 0)]), [0])
        for body in ('import os', 'return open("/etc/passwd")', 'return x.__class__',
                     'return 1 / 0', 'return', 'while True: pass'):
            self.assertTrue(check('def solve(x):\n    ' + body, cases))

    def test_absent_isolation_fails_closed(self):
        with patch('loop.sandbox.subprocess.run', side_effect=FileNotFoundError):
            with self.assertRaises(ImportProblem):
                check('def solve(x): return x', [(2, 2)])
