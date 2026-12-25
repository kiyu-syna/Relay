import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.patchright_runtime import (
    _node_compatible_windows_path,
    configure_packaged_patchright_driver,
    patch_driver_bundle,
)


class PatchrightRuntimeTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows path behavior")
    def test_strips_windows_verbatim_prefix_for_node(self):
        self.assertEqual(
            str(_node_compatible_windows_path(Path(r"\\?\C:\Relay\driver"))),
            r"C:\Relay\driver",
        )
        self.assertEqual(
            str(
                _node_compatible_windows_path(
                    Path(r"\\?\UNC\server\share\driver")
                )
            ),
            r"\\server\share\driver",
        )

    def test_packaged_driver_overrides_transport_paths(self):
        from patchright._impl import _driver, _transport

        original_driver = _driver.compute_driver_executable
        original_transport = _transport.compute_driver_executable
        original_node_path = os.environ.get("PLAYWRIGHT_NODEJS_PATH")
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                driver_dir = Path(temp_dir)
                node_path = driver_dir / ("node.exe" if os.name == "nt" else "node")
                cli_path = driver_dir / "package" / "cli.js"
                cli_path.parent.mkdir(parents=True)
                node_path.write_bytes(b"node")
                cli_path.write_text("// driver", encoding="utf-8")

                with patch.dict(
                    os.environ,
                    {"DYNA_PATCHRIGHT_DRIVER_DIR": str(driver_dir)},
                ):
                    resolved = configure_packaged_patchright_driver()

                self.assertEqual(resolved, (node_path.resolve(), cli_path.resolve()))
                self.assertEqual(
                    _transport.compute_driver_executable(),
                    (str(node_path.resolve()), str(cli_path.resolve())),
                )
        finally:
            _driver.compute_driver_executable = original_driver
            _transport.compute_driver_executable = original_transport
            if original_node_path is None:
                os.environ.pop("PLAYWRIGHT_NODEJS_PATH", None)
            else:
                os.environ["PLAYWRIGHT_NODEJS_PATH"] = original_node_path

    def test_missing_packaged_driver_fails_with_clear_message(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(
            os.environ,
            {"DYNA_PATCHRIGHT_DRIVER_DIR": temp_dir},
        ):
            with self.assertRaisesRegex(RuntimeError, "thiếu Patchright driver"):
                configure_packaged_patchright_driver()

    def test_driver_patches_locator_bounds_and_shared_worker_assertion_once(self):
        nth_check = "partNth < -(currentScopingElements.length - 1)"
        browser_context_check = '''        const session2 = this._session.createChildSession(sessionId);
        assert(targetInfo.browserContextId, "targetInfo: " + JSON.stringify(targetInfo, null, 2));'''
        with tempfile.TemporaryDirectory() as temp_dir:
            bundle_path = Path(temp_dir) / "coreBundle.js"
            bundle_path.write_text(f"{nth_check}\n{nth_check}\n{browser_context_check}\n", encoding="utf-8")

            self.assertTrue(patch_driver_bundle(bundle_path))
            source = bundle_path.read_text(encoding="utf-8")
            self.assertEqual(source.count("partNth < -currentScopingElements.length"), 2)
            self.assertLess(
                source.index('targetInfo.type === "shared_worker"'),
                source.index("assert(targetInfo.browserContextId"),
            )
            self.assertFalse(patch_driver_bundle(bundle_path))


if __name__ == "__main__":
    unittest.main()
