"""The test the fixture's `test` stage runs while it builds.

BREAK_THE_TEST=yes makes it fail. tests/container_test_target.py builds the
stage that way and expects the build to FAIL: a passing build alone cannot
show the tests ran, because if `--target` were ever dropped the shipped stage
would build instead, run no test, and pass.
"""

import os
import unittest

from app import greeting


class GreetingTest(unittest.TestCase):
    def test_greeting(self) -> None:
        self.assertEqual(greeting("x"), "hello, x")

    def test_not_told_to_fail(self) -> None:
        self.assertNotEqual(os.environ.get("BREAK_THE_TEST", "no"), "yes")


if __name__ == "__main__":
    unittest.main()
