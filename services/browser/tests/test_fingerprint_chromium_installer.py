import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from services.browser import fingerprint_chromium_installer as installer


def _fake_zip(path: Path, name: str = "chromium/chrome.exe") -> None:
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr(name, b"exe")


class FingerprintChromiumInstallerTests(unittest.TestCase):
    def test_downloads_once_and_reuses_the_unpacked_build(self):
        calls = []
        with tempfile.TemporaryDirectory() as root:
            def download(url, target):
                calls.append(url)
                _fake_zip(target)

            with mock.patch.object(installer, "ARCHIVE_SHA256", hashlib.sha256(b"").hexdigest()):
                with mock.patch.object(installer, "_sha256", return_value=installer.ARCHIVE_SHA256):
                    first = installer.ensure_fingerprint_chromium(root, download=download)
                    second = installer.ensure_fingerprint_chromium(root, download=download)
            self.assertTrue(first.is_file())
            self.assertEqual(first, second)
            self.assertEqual(len(calls), 1)

    def test_rejects_an_archive_with_the_wrong_hash(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(installer.FingerprintChromiumError):
                installer.ensure_fingerprint_chromium(root, download=lambda url, target: _fake_zip(target))
            self.assertIsNone(installer.installed_executable(root))

    def test_rejects_paths_that_climb_out_of_the_folder(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(installer, "_sha256", return_value=installer.ARCHIVE_SHA256):
                with self.assertRaises(installer.FingerprintChromiumError):
                    installer.ensure_fingerprint_chromium(
                        root, download=lambda url, target: _fake_zip(target, "../evil.exe")
                    )


if __name__ == "__main__":
    unittest.main()
