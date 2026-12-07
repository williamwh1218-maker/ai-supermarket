"""Temporary fixture used only to record a failed CI run. Revert this file."""

import unittest


class CiFailureFixture(unittest.TestCase):
    def test_temporary_ci_failure_fixture(self) -> None:
        self.fail("temporary CI failure fixture")
