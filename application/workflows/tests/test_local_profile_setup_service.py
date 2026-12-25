import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from application.workflows.local_profile_setup_service import (
    LocalProfileSetupError,
    LocalProfileSetupService,
)
from application.tracking.profile_management_service import ProfileManagementService
from services.browser.local_chromium_browser_service import local_chromium_launch_options
from services.browser.local_chromium_config import resolve_local_chromium_config


class _FakePage:
    def __init__(self):
        self.urls = []

    def goto(self, url, **_kwargs):
        self.urls.append(url)


class _FakeContext:
    def __init__(self):
        self.pages = [_FakePage()]
        self._close_handler = None
        self.closed = False

    def new_page(self):
        page = _FakePage()
        self.pages.append(page)
        return page

    def on(self, event, handler):
        if event == "close":
            self._close_handler = handler

    def cookies(self):
        return [
            {"domain": ".facebook.com", "name": "c_user"},
            {"domain": ".tiktok.com", "name": "sessionid"},
        ]

    def close(self):
        self.closed = True
        if self._close_handler:
            self._close_handler(self)


class _FakeChromium:
    def __init__(self, context):
        self.context = context

    def launch_persistent_context(self, **kwargs):
        self.options = kwargs
        root = Path(kwargs["user_data_dir"])
        (root / "Default").mkdir(parents=True, exist_ok=True)
        (root / "Local State").write_text("{}", encoding="utf-8")
        (root / "Default" / "Preferences").write_text("{}", encoding="utf-8")
        return self.context


class _FakePlaywright:
    def __init__(self, context):
        self.chromium = _FakeChromium(context)
        self.stopped = False

    def stop(self):
        self.stopped = True


class _FakeManager:
    def __init__(self, context):
        self.playwright = _FakePlaywright(context)

    def start(self):
        return self.playwright

    def __exit__(self, *_args):
        return None


class _FakeNativeProcess:
    def __init__(self, command, *, delay_preferences=False):
        self.command = list(command)
        self.exit_code = None
        user_data_arg = next(
            argument
            for argument in self.command
            if str(argument).startswith("--user-data-dir=")
        )
        profile_arg = next(
            argument
            for argument in self.command
            if str(argument).startswith("--profile-directory=")
        )
        root = Path(str(user_data_arg).split("=", 1)[1])
        profile_directory = str(profile_arg).split("=", 1)[1]
        (root / profile_directory).mkdir(parents=True, exist_ok=True)
        (root / "Local State").write_text("{}", encoding="utf-8")
        self.preferences = root / profile_directory / "Preferences"
        if not delay_preferences:
            self.preferences.write_text("{}", encoding="utf-8")

    def poll(self):
        return self.exit_code

    def close(self, exit_code=0):
        if exit_code == 0 and not self.preferences.exists():
            self.preferences.write_text("{}", encoding="utf-8")
        self.exit_code = exit_code


class LocalProfileSetupServiceTests(unittest.TestCase):
    def setUp(self):
        for module in ("application.workflows.local_profile_setup_service", "services.browser.local_chromium_recovery"):
            processes = patch(f"{module}._browser_processes_using", return_value=[])
            processes.start()
            self.addCleanup(processes.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.profiles = ProfileManagementService(
            self.root / "configs",
            self.root / "state",
        )
        self.profiles.create("9", "Local Test")
        self.executable = self.root / "runtime" / "chrome.exe"
        self.executable.parent.mkdir()
        self.executable.write_bytes(b"fake-browser")

    def tearDown(self):
        self.temp.cleanup()

    def test_switching_runtime_restores_the_existing_directory_for_each_version(self):
        second = self.root / "runtime-b" / "chrome.exe"
        second.parent.mkdir()
        second.write_bytes(b"different browser")
        binaries = {"runtime-a": self.executable, "runtime-b": second}
        launched = []

        def launch(command, **_kwargs):
            process = _FakeNativeProcess(command)
            launched.append(process)
            return process

        service = LocalProfileSetupService(self.profiles, profile_root=self.root / "profiles", native_login=True,
                                           native_launcher=launch)
        with patch("application.workflows.local_profile_setup_service.resolve_catalog_runtime",
                   side_effect=lambda runtime, *_: (binaries[runtime], "fingerprint_chromium")):
            directories = []
            for runtime_id in ("runtime-a", "runtime-b", "runtime-a"):
                service.start("9", fingerprint_runtime_id=runtime_id)
                self._wait_status(service, "running")
                launched[-1].close()
                self._wait_status(service, "completed")
                saved = self.profiles.load("9")
                self.assertEqual(saved["browser"]["fingerprint_runtime_id"], runtime_id)
                config = resolve_local_chromium_config(saved)
                self.assertEqual(config.executable_path, binaries[runtime_id].resolve())
                directories.append(config.user_data_dir)

        self.assertEqual(directories[0], directories[2])
        self.assertNotEqual(directories[0], directories[1])
        self.assertTrue(all((folder / "Local State").is_file() for folder in directories))

    def _wait_status(self, service, expected: str, profile_id="9") -> dict:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            state = service.get(profile_id) or {}
            if state.get("status") == expected:
                return state
            time.sleep(0.01)
        self.fail(f"Setup không đạt trạng thái {expected}: {service.get(profile_id)}")

    def test_visible_login_setup_persists_local_browser_config(self):
        context = _FakeContext()
        manager = _FakeManager(context)
        profile = self.profiles.load("9")
        profile["browser"]["proxy"] = {"enabled": True, "server": "http://127.0.0.1:8000"}
        self.profiles.save("9", profile)
        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            runtime_root=self.root / "runtimes",
            playwright_factory=lambda: manager,
        )

        started = service.start("9", executable_path=str(self.executable), language="zh")
        self.assertEqual(started["status"], "starting")
        self._wait_status(service, "running")
        service.finish("9")
        completed = self._wait_status(service, "completed")

        profile = self.profiles.load("9")
        self.assertEqual(profile["browser"]["provider"], "local_chromium")
        self.assertEqual(profile["browser"]["executable_path"], str(self.executable.resolve()))
        self.assertTrue(Path(profile["browser"]["user_data_dir"]).is_dir())
        self.assertTrue(completed["sessions"]["facebook"])
        self.assertTrue(completed["sessions"]["tiktok"])
        self.assertTrue(context.closed)
        self.assertTrue(manager.playwright.stopped)
        self.assertEqual(context.pages[-1].urls, ["https://www.browserscan.net/zh"])
        self.assertEqual(manager.playwright.chromium.options["proxy"]["server"], "http://127.0.0.1:8000")

    def test_login_tabs_still_open_when_browser_scan_is_unavailable(self):
        context = _FakeContext()
        original_goto = _FakePage.goto
        browser_scan = "https://www.browserscan.net/vi"

        def goto(page, url, **kwargs):
            if url == browser_scan:
                raise TimeoutError()
            original_goto(page, url, **kwargs)

        with patch.object(_FakePage, "goto", goto):
            LocalProfileSetupService._open_login_pages(context, browser_scan)

        self.assertEqual(context.pages[0].urls, ["https://www.facebook.com/"])
        self.assertEqual(context.pages[-2].urls, ["https://www.threads.com/login"])

    def test_existing_local_profile_is_not_overwritten(self):
        profile = self.profiles.load("9")
        existing = self.root / "existing-profile"
        existing.mkdir()
        profile["browser"] = {
            "provider": "local_chromium",
            "user_data_dir": str(existing),
            "executable_path": str(self.executable),
        }
        self.profiles.save("9", profile)
        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
        )

        with self.assertRaisesRegex(LocalProfileSetupError, "đã có Local Chromium"):
            service.start("9", executable_path=str(self.executable))

    def test_existing_local_profile_can_be_opened_for_login_again(self):
        user_data = self.root / "existing-profile"
        (user_data / "Default").mkdir(parents=True)
        (user_data / "Local State").write_text(
            '{"autofill":{"states_data_dir":'
            '"C:\\\\Users\\\\Tester\\\\.gemlogin\\\\profile\\\\profiles\\\\existing-profile\\\\AutofillStates"}}',
            encoding="utf-8",
        )
        (user_data / "Default" / "Preferences").write_text("{}", encoding="utf-8")
        profile = self.profiles.load("9")
        profile["browser"] = {
            "provider": "local_chromium",
            "user_data_dir": str(user_data),
            "executable_path": str(self.executable),
            "profile_directory": "Default",
            "headless": True,
            "background": True,
        }
        self.profiles.save("9", profile)
        manager = _FakeManager(_FakeContext())
        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            playwright_factory=lambda: manager,
        )

        started = service.open_existing("9")
        self.assertEqual(started["mode"], "existing")
        self._wait_status(service, "running")
        manager.playwright.chromium.context.close()
        self._wait_status(service, "completed")

        saved = self.profiles.load("9")
        self.assertTrue(saved["browser"]["headless"])
        self.assertEqual(saved["browser"]["user_data_dir"], str(user_data.resolve()))
        self.assertEqual(len(list(user_data.glob("Local State.dyna-backup-*.json"))), 1)

    def test_native_login_falls_back_to_installed_stock_browser(self):
        launched = []
        missing_chrome = self.root / "Google" / "Chrome" / "Application" / "chrome.exe"
        edge = self.root / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        edge.parent.mkdir(parents=True)
        edge.write_bytes(b"fake-edge")

        def launch(command, **_kwargs):
            process = _FakeNativeProcess(command)
            launched.append(process)
            return process

        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            runtime_root=self.root / "runtimes",
            native_login=True,
            native_launcher=launch,
        )
        with patch(
            "application.workflows.local_profile_setup_service.installed_supported_browser_candidates",
            return_value=[edge],
        ):
            started = service.start("9", executable_path=str(missing_chrome))

        self.assertEqual(
            os.path.normcase(os.path.abspath(started["executable_path"])),
            os.path.normcase(os.path.abspath(str(edge))),
        )
        self.assertEqual(started["browser_name"], "Microsoft Edge")
        self._wait_status(service, "running")
        launched[0].close()
        self._wait_status(service, "completed")
        self.assertTrue(launched)

    def test_native_login_window_uses_the_profile_proxy(self):
        command = LocalProfileSetupService._native_launch_command
        args = (self.executable, self.root / "data", "Default")
        enabled = command(*args, {"enabled": True, "server": "http://10.0.0.1:8080", "bypass": "localhost,*.local"})
        self.assertIn("--proxy-server=http://10.0.0.1:8080", enabled)
        self.assertIn("--proxy-bypass-list=localhost;*.local", enabled)
        disabled = command(*args, {"enabled": False, "server": "http://10.0.0.1:8080"})
        self.assertFalse([item for item in disabled if item.startswith("--proxy")])

    def test_native_login_uses_stock_browser_without_playwright_flags(self):
        launched = []

        def launch(command, **_kwargs):
            process = _FakeNativeProcess(command)
            launched.append(process)
            return process

        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            runtime_root=self.root / "runtimes",
            native_login=True,
            native_launcher=launch,
        )

        with patch(
            "application.workflows.local_profile_setup_service.installed_supported_browser_candidates",
            return_value=[],
        ):
            started = service.start("9", executable_path=str(self.executable))
        self.assertEqual(started["login_mode"], "native")
        running = self._wait_status(service, "running")
        self.assertEqual(running["fingerprint_mode"], "system")
        command = launched[0].command
        self.assertIn("https://studio.youtube.com/", command)
        self.assertIn("https://www.browserscan.net/vi", command)
        self.assertFalse(
            any("--remote-debugging" in str(argument) for argument in command)
        )
        launched[0].close()
        completed = self._wait_status(service, "completed")

        saved = self.profiles.load("9")
        self.assertEqual(saved["browser"]["login_mode"], "native")
        self.assertEqual(saved["browser"]["fingerprint_mode"], "system")
        self.assertEqual(completed["browser_name"], "Google Chrome")
        self.assertEqual(launched[0].poll(), 0)

    def test_finish_requests_a_normal_close_before_preferences_exist(self):
        launched = []

        def launch(command, **_kwargs):
            process = _FakeNativeProcess(command, delay_preferences=True)
            launched.append(process)
            return process

        def close_window(user_data_dir, **_kwargs):
            self.assertEqual(launched[0].preferences.parents[1], user_data_dir)
            if launched[0].preferences.exists():
                raise AssertionError("Expected Chromium to write preferences on close")
            launched[0].close()
            return True

        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            native_login=True,
            native_launcher=launch,
        )
        service.start("9", executable_path=str(self.executable), fingerprint_mode="fingerprint_chromium")
        self._wait_status(service, "running")
        with patch("application.workflows.local_profile_setup_service.close_manual_chromium_window", side_effect=close_window) as request:
            service.finish("9")
            self._wait_status(service, "completed")
        request.assert_called_once()
        self.assertEqual(self.profiles.load("9")["browser"]["fingerprint_mode"], "fingerprint_chromium")

    def test_fingerprint_profiles_keep_distinct_seeds_across_login_and_automation(self):
        launched = []

        def launch(command, **_kwargs):
            process = _FakeNativeProcess(command, delay_preferences=True)
            launched.append(process)
            return process

        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            native_login=True,
            native_launcher=launch,
        )
        self.profiles.create("10", "Another profile")
        with patch("application.workflows.local_profile_setup_service.secrets.randbelow", side_effect=[20, 21]):
            for profile_id in ("9", "10"):
                service.start(
                    profile_id,
                    executable_path=str(self.executable),
                    fingerprint_mode="fingerprint_chromium",
                    language="en",
                )
                self._wait_status(service, "running", profile_id)
                self.assertEqual(self.profiles.load(profile_id)["browser"]["fingerprint_mode"], "system")
                launched[-1].close()
                self._wait_status(service, "completed", profile_id)

        configs = [resolve_local_chromium_config(self.profiles.load(profile_id)) for profile_id in ("9", "10")]
        self.assertNotEqual(configs[0].user_data_dir, configs[1].user_data_dir)
        self.assertEqual([config.fingerprint_seed for config in configs], [21, 22])
        for config, process in zip(configs, launched):
            flag = f"--fingerprint={config.fingerprint_seed}"
            self.assertIn(flag, process.command)
            self.assertIn("https://www.browserscan.net/en", process.command)
            for safe_mode in (False, True):
                options = local_chromium_launch_options(config, safe_mode=safe_mode)
                self.assertIn(flag, options["args"])
                self.assertFalse(options["headless"])

        profile = self.profiles.load("9")
        profile["browser"]["proxy"] = {"enabled": True, "server": "http://127.0.0.1:8000"}
        self.profiles.save("9", profile)
        service.open_existing("9", language="vi")
        self._wait_status(service, "running")
        self.assertIn("--fingerprint=21", launched[-1].command)
        self.assertIn("--proxy-server=http://127.0.0.1:8000", launched[-1].command)
        self.assertIn("https://www.browserscan.net/vi", launched[-1].command)
        self.assertEqual(launched[-1].command[0], str(self.executable.resolve()))
        launched[-1].close()
        self._wait_status(service, "completed")

    def test_shutdown_during_fingerprint_setup_leaves_existing_profile_intact(self):
        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            native_login=True,
            native_launcher=lambda command, **_: _FakeNativeProcess(command),
        )
        service.start("9", executable_path=str(self.executable), fingerprint_mode="fingerprint_chromium")
        self._wait_status(service, "running")
        service.shutdown()
        self.assertEqual(service.get("9")["status"], "cancelled")
        self.assertEqual(self.profiles.load("9")["browser"]["fingerprint_mode"], "system")

    def test_native_browser_crash_does_not_commit_a_fresh_fingerprint_profile(self):
        launched = []

        def launch(command, **_kwargs):
            process = _FakeNativeProcess(command)
            launched.append(process)
            return process

        service = LocalProfileSetupService(
            self.profiles,
            profile_root=self.root / "browser-profiles",
            native_login=True,
            native_launcher=launch,
        )
        service.start("9", executable_path=str(self.executable), fingerprint_mode="fingerprint_chromium")
        self._wait_status(service, "running")
        launched[0].close(exit_code=1)
        self._wait_status(service, "error")
        self.assertEqual(self.profiles.load("9")["browser"]["fingerprint_mode"], "system")


if __name__ == "__main__":
    unittest.main()


def test_login_pages_cover_every_publishing_platform():
    from application.workflows.local_profile_setup_service import LOGIN_URLS

    hosts = " ".join(LOGIN_URLS)
    for site in ("facebook.com", "tiktok.com", "youtube.com", "x.com", "instagram.com"):
        assert site in hosts
