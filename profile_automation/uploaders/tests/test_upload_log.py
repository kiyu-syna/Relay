import unittest
from unittest.mock import patch

from profile_automation.uploaders import upload_log


class UploadLogTests(unittest.TestCase):
    def test_section_heading_is_uppercase_and_contains_profile_video_and_rules(self):
        with patch.object(upload_log, "logger") as mocked_logger:
            upload_log.log_upload_section(
                "TikTok",
                "3",
                "7681",
                "Bắt đầu",
            )

        template, *args = mocked_logger.info.call_args.args
        rendered = template % tuple(args)
        self.assertIn("BẮT ĐẦU ĐĂNG TIKTOK", rendered)
        self.assertIn("[Profile 3]", rendered)
        self.assertIn("[Video 7681]", rendered)
        self.assertNotIn("----", rendered)  # one plain line, not a banner

    def test_failed_section_uses_requested_error_level(self):
        with patch.object(upload_log, "logger") as mocked_logger:
            upload_log.log_upload_section(
                "Facebook",
                "2",
                "99",
                "Kết thúc",
                status="Thất bại",
                level="error",
            )

        mocked_logger.error.assert_called_once()
        template, *args = mocked_logger.error.call_args.args
        self.assertIn("KẾT THÚC ĐĂNG FACEBOOK | THẤT BẠI", template % tuple(args))

    def test_video_banner_lists_every_platform_once(self):
        with patch.object(upload_log, "logger") as mocked_logger:
            upload_log.log_video_banner("3", "7681", ["TikTok", "Facebook", "YouTube"])

        template, *args = mocked_logger.info.call_args.args
        rendered = template % tuple(args)
        self.assertIn("ĐĂNG VIDEO 7681", rendered)
        self.assertIn("TikTok + Facebook + YouTube", rendered)

    def test_video_summary_has_one_line_per_platform_with_reason(self):
        with patch.object(upload_log, "logger") as mocked_logger:
            upload_log.log_video_summary(
                "3",
                "7681",
                114.4,
                [
                    ("TikTok", "thành công", 114.0, ""),
                    ("YouTube", "bỏ qua", 108.0, "có bản quyền"),
                ],
            )

        lines = [call.args[0] % call.args[1:] for call in mocked_logger.info.call_args_list]
        self.assertIn("XONG VIDEO 7681", lines[0])
        self.assertIn("tổng 114 giây", lines[0])
        self.assertIn("TikTok", lines[1])
        self.assertIn("thành công", lines[1])
        self.assertIn("YouTube", lines[2])
        self.assertTrue(lines[2].endswith("| có bản quyền"))


if __name__ == "__main__":
    unittest.main()
