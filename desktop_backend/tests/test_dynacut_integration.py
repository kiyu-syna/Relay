import unittest
from unittest.mock import patch

from application.processing import dynacut


class DynaCutIntegrationTests(unittest.TestCase):
    def status(self, installed, settings):
        with patch.object(dynacut, "is_installed", return_value=installed):
            return dynacut.status(settings)["enabled"]

    def test_follows_what_is_installed(self):
        self.assertTrue(self.status(True, {}))
        self.assertFalse(self.status(False, {}))

    def test_an_old_off_switch_is_ignored(self):
        self.assertTrue(self.status(True, {"DYNACUT_ENABLED": False}))


if __name__ == "__main__":
    unittest.main()
