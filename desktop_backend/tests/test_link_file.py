import json
import os
import tempfile
import unittest
from pathlib import Path

from desktop_backend import link_file


class LinkFileTests(unittest.TestCase):
    def test_write_then_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Dyna" / "relay-link.json"
            link_file.write_link("127.0.0.1", 8765, "secret", path)
            record = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(record.pop("data_dir"))
            self.assertEqual(record, {"host": "127.0.0.1", "port": 8765, "token": "secret", "pid": os.getpid()})
            link_file.clear_link(path)
            self.assertFalse(path.exists())

    def test_a_newer_relay_is_not_cleared(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "relay-link.json"
            path.write_text(json.dumps({"host": "h", "port": 1, "token": "t", "pid": os.getpid() + 1}), encoding="utf-8")
            link_file.clear_link(path)
            self.assertTrue(path.exists())

    def test_clear_without_a_file_is_quiet(self):
        with tempfile.TemporaryDirectory() as folder:
            link_file.clear_link(Path(folder) / "none.json")

    def test_folder_can_be_chosen(self):
        with tempfile.TemporaryDirectory() as folder:
            os.environ["DYNA_LINK_DIR"] = folder
            try:
                self.assertEqual(link_file.link_path(), Path(folder) / "Dyna" / "relay-link.json")
            finally:
                del os.environ["DYNA_LINK_DIR"]


if __name__ == "__main__":
    unittest.main()
