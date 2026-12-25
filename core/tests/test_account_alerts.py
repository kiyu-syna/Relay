import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import account_alerts
from core.account_alerts import AccountAlerts, classify_issue


class ClassifyTest(unittest.TestCase):
    def test_real_messages_of_the_platforms(self):
        cases = {
            "X đang yêu cầu xác minh bạn là người (quét mã QR bằng điện thoại). Mở trình duyệt": "qr",
            "X yêu cầu xác minh bảo mật (CAPTCHA). Mở đăng nhập X của hồ sơ": "captcha",
            "Đang có CAPTCHA; hãy mở Profile và xử lý.": "captcha",
            "Instagram yêu cầu xác minh hoặc tài khoản bị hạn chế (/challenge).": "restricted",
            "Facebook đang khoá hoặc đòi xác minh tài khoản này.": "restricted",
            "YouTube yêu cầu xác minh danh tính. Mở trình duyệt của hồ sơ": "verification",
            "Instagram chưa đăng nhập hoặc phiên đã hết hạn.": "login",
            "TikTok đã hết phiên đăng nhập; hãy mở hồ sơ và đăng nhập lại.": "login",
            "Tài khoản X đang bị đình chỉ.": "restricted",
            "X nghi ngờ hành vi tự động và từ chối đăng (code 226).": "restricted",
            "Tài khoản X đang bị khóa hoặc tạm ngưng.": "restricted",
            "X báo đã đạt giới hạn đăng trong ngày: limit": "limit",
            "YouTube báo kênh đã đạt giới hạn đăng video hằng ngày": "limit",
            # Not account problems: the person cannot fix these by signing in or verifying.
            "Video dài 200 giây, vượt giới hạn 180 giây của Reels.": "",
            "Hôm nay đã đăng 3/3 video lên TikTok; tiếp tục từ 00:00 ngày mai (hoặc tăng giới hạn trong cài đặt hồ sơ).": "",
            "Uploader trả về thất bại.": "",
            "Không tải được video YouTube: HTTP Error 404": "",
        }
        for message, kind in cases.items():
            with self.subTest(message=message):
                self.assertEqual(classify_issue(message), kind)


class AccountAlertsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "alerts.json"
        self.notices = []
        self.clock = [1000.0]
        self.alerts = self.make()

    def tearDown(self):
        self.folder.cleanup()

    def make(self):
        alerts = AccountAlerts(self.path, notify=lambda title, text: self.notices.append((title, text)), clock=lambda: self.clock[0])
        alerts.set_profile_names(lambda profile_id: {"5": "Jett"}.get(profile_id, ""))
        return alerts

    def test_a_new_problem_tells_the_person_once(self):
        alert = self.alerts.report("5", "x", "publish", "X đang yêu cầu xác minh bạn là người (quét mã QR bằng điện thoại).")
        self.assertEqual(alert["kind"], "qr")
        self.assertEqual(len(self.notices), 1)
        self.assertEqual(self.notices[0][0], "Jett · X: cần quét mã QR để xác minh")
        self.assertIn("(Đăng bài)", self.notices[0][1])

        self.clock[0] = 1300.0
        again = self.alerts.report("5", "x", "publish", "X đang yêu cầu xác minh bạn là người (quét mã QR bằng điện thoại).")
        self.assertEqual(len(self.notices), 1)
        self.assertEqual(again["id"], alert["id"])
        self.assertEqual(again["count"], 2)
        self.assertEqual(again["last_at"], 1300.0)

    def test_a_different_problem_on_the_same_account_is_new(self):
        first = self.alerts.report("5", "instagram", "tracking", "Instagram yêu cầu đăng nhập.")
        second = self.alerts.report("5", "instagram", "tracking", "Đang có CAPTCHA; hãy mở Profile và xử lý.")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(self.notices), 2)
        self.assertEqual([alert["kind"] for alert in self.alerts.list()], ["captcha"])

    def test_ordinary_failures_are_not_alerts(self):
        self.assertIsNone(self.alerts.report("5", "tiktok", "publish", "Uploader trả về thất bại."))
        self.assertEqual(self.alerts.list(), [])
        self.assertEqual(self.notices, [])

    def test_alerts_survive_a_restart_and_clear_when_fixed(self):
        self.alerts.report("5", "facebook", "tracking", "Facebook yêu cầu đăng nhập.")
        self.alerts.report("5", "facebook", "publish", "Facebook đã hết phiên đăng nhập.")
        reopened = self.make()
        self.assertEqual(len(reopened.list()), 2)
        self.assertEqual(reopened.list()[0]["profile_name"], "Jett")

        reopened.clear("5", "facebook", areas=("tracking",))
        self.assertEqual([alert["area"] for alert in reopened.list()], ["publish"])
        reopened.clear("5", "facebook")
        self.assertEqual(reopened.list(), [])

    def test_clearing_by_kind_keeps_other_problems(self):
        self.alerts.report("5", "youtube", "publish", "YouTube đã hết phiên đăng nhập.")
        self.alerts.report("5", "x", "publish", "X báo đã đạt giới hạn đăng trong ngày")
        self.alerts.clear("5", "youtube", kinds=account_alerts.SIGN_IN_KINDS)
        self.alerts.clear("5", "x", kinds=account_alerts.SIGN_IN_KINDS)
        self.assertEqual([alert["kind"] for alert in self.alerts.list()], ["limit"])

    def test_a_hidden_alert_stays_hidden_until_fixed(self):
        alert = self.alerts.report("5", "tiktok", "comments", "TikTok đã hết phiên đăng nhập.")
        self.assertTrue(self.alerts.dismiss(alert["id"]))
        self.alerts.report("5", "tiktok", "comments", "TikTok đã hết phiên đăng nhập.")
        self.assertTrue(self.alerts.list()[0]["muted"])
        self.alerts.clear("5", "tiktok")
        self.alerts.report("5", "tiktok", "comments", "TikTok đã hết phiên đăng nhập.")
        self.assertFalse(self.alerts.list()[0]["muted"])
        self.assertFalse(self.alerts.dismiss("missing"))

    def test_a_failing_notice_does_not_break_the_caller(self):
        alerts = AccountAlerts(self.path, notify=mock.Mock(side_effect=OSError("no toast")))
        self.assertIsNotNone(alerts.report("5", "x", "publish", "X chưa đăng nhập hoặc phiên đã hết hạn."))

    def test_hold_survives_dismissal_success_elsewhere_and_restart(self):
        alert = self.alerts.report("5", "x", "comments", "CAPTCHA")
        self.alerts.dismiss(alert["id"])
        self.alerts.clear("5", "x", areas=("comments",))
        alerts = self.make()
        hold = alerts.hold("5", "x")
        self.assertEqual(hold["kind"], "captcha")
        self.assertIsNone(alerts.hold("6", "x"))
        self.assertIsNone(alerts.hold("5", "youtube"))
        self.assertTrue(alerts.verify("5", "x", hold))
        self.assertIsNone(self.make().hold("5", "x"))
        self.assertEqual([event["action"] for event in alerts.history("5", "x")], ["verified", "held"])

    def test_older_sign_in_check_cannot_release_newer_warning(self):
        self.alerts.report("5", "x", "comments", "CAPTCHA")
        before = self.alerts.hold("5", "x")
        self.alerts.report("5", "x", "tracking", "X yêu cầu xác minh tài khoản")
        self.assertFalse(self.alerts.verify("5", "x", before))
        self.assertEqual(self.alerts.hold("5", "x")["area"], "tracking")


class WiringTest(unittest.TestCase):
    """The parts of Relay that meet account problems report them; the test conftest gives a throwaway store."""

    def test_tracking_errors_and_recovery(self):
        from services.runtime.tracking_runtime_service import TrackingRuntimeService

        service = TrackingRuntimeService.__new__(TrackingRuntimeService)
        source = {"platform": "instagram", "source_key": "instagram:mrbeast"}
        with mock.patch.object(account_alerts, "ALERTS", AccountAlerts(Path(tempfile.mkdtemp()) / "a.json", notify=lambda *_: None)) as alerts:
            try:
                service._record_source_scan("5", source, 1, succeeded=False, error="Instagram yêu cầu đăng nhập.")
            except Exception:  # noqa: BLE001 - only the alert matters here, not the rest of the health record
                pass
            self.assertEqual([(a["platform"], a["area"], a["kind"]) for a in alerts.list()], [("instagram", "tracking", "login")])
            try:
                service._record_source_scan("5", source, 1, succeeded=True, error="")
            except Exception:  # noqa: BLE001
                pass
            self.assertEqual(alerts.list(), [])

    def test_sign_in_check_reports_and_clears(self):
        from application.publishing.publisher_ready_check_service import PublisherReadyCheckService

        service = PublisherReadyCheckService.__new__(PublisherReadyCheckService)
        service._lock = __import__("threading").RLock()
        service._states = {}
        with mock.patch.object(account_alerts, "ALERTS", AccountAlerts(Path(tempfile.mkdtemp()) / "a.json", notify=lambda *_: None)) as alerts:
            alerts.report("5", "x", "publish", "X chưa đăng nhập hoặc phiên đã hết hạn.")
            service._store_results("5", {"tiktok": {"status": "login_required", "ready": False, "message": "TikTok đã hết phiên đăng nhập."}})
            self.assertEqual({(a["platform"], a["area"]) for a in alerts.list()}, {("x", "publish"), ("tiktok", "login_check")})
            service._store_results("5", {"x": {"status": "ready", "ready": True}, "tiktok": {"status": "ready", "ready": True}})
            self.assertEqual(alerts.list(), [])


if __name__ == "__main__":
    unittest.main()
