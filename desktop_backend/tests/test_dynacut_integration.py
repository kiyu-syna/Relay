import unittest
from unittest.mock import patch

from application.processing import dynacut


class DynaCutIntegrationTests(unittest.TestCase):
    def status(self, installed, settings):
        with patch.object(dynacut, "is_installed", return_value=installed):
            return dynacut.status(settings)["enabled"]

    def test_follows_what_is_installed_until_the_person_chooses(self):
        self.assertTrue(self.status(True, {}))
        self.assertFalse(self.status(False, {}))

    def test_a_choice_wins(self):
        self.assertFalse(self.status(True, {dynacut.SETTING_KEY: False}))


if __name__ == "__main__":
    unittest.main()
