import unittest
from unittest.mock import Mock, patch

from services.assistant.ai_assistant_service import AiAssistantError, AiAssistantService
from services.translation import caption_translation_service as configured_api


class AiAssistantServiceTests(unittest.TestCase):
    def test_caption_generation_uses_chat_model_and_cleans_wrapper_text(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "_ask_configured_api",
            return_value={
                "reply": '```text\nMô tả: "Pha xử lý cực cháy #game"\n```',
                "provider": "gemini",
                "model": "dyna-caption-model",
            },
        ) as ask:
            result = service.generate_caption(
                original_description="Pha xử lý Ma Chao",
                instruction="Viết vui và giữ hashtag",
                video_label="76620001",
            )

        self.assertEqual(result["caption"], "Pha xử lý cực cháy #game")
        self.assertEqual(result["model"], "dyna-caption-model")
        prompt = ask.call_args.args[0]
        self.assertIn("Pha xử lý Ma Chao", prompt)
        self.assertIn("Viết vui và giữ hashtag", prompt)
        self.assertIn("76620001", prompt)

    def test_caption_generation_reports_a_missing_api_configuration(self):
        service = AiAssistantService()
        with patch(
            "services.assistant.ai_assistant_service.configured_api.complete",
            side_effect=configured_api.NotConfiguredError("Chưa cấu hình API AI."),
        ):
            with self.assertRaises(AiAssistantError) as raised:
                service.generate_caption(original_description="Mô tả gốc", instruction="Viết lại")

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("Chưa cấu hình API AI", str(raised.exception))

    def test_caption_generation_uses_the_api_saved_in_settings(self):
        service = AiAssistantService()
        with patch(
            "services.assistant.ai_assistant_service.configured_api.complete",
            return_value="Mô tả mới #game",
        ) as complete, patch(
            "services.assistant.ai_assistant_service.configured_api.get_public_config",
            return_value={"provider": "openai", "model": "gpt-test"},
        ):
            result = service.generate_caption(
                original_description="Pha xử lý đẹp",
                instruction="Viết ngắn",
            )

        self.assertEqual(result, {"caption": "Mô tả mới #game", "provider": "openai", "model": "gpt-test"})
        self.assertIn("Pha xử lý đẹp", complete.call_args.args[0])

    def test_caption_generation_unwraps_nested_reply_actions_json(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "_ask_configured_api",
            return_value={
                "reply": (
                    '```json\n{"reply": "Thái độ của bạn ngày hôm đó, tôi đều khắc cốt ghi tâm.", '
                    '"actions": []}\n```'
                ),
                "provider": "gemini",
                "model": "dyna-caption-model",
            },
        ):
            result = service.generate_caption(
                original_description="Mô tả gốc",
                instruction="Viết lại bằng tiếng Việt",
                video_label="76620001",
            )

        self.assertEqual(
            result["caption"],
            "Thái độ của bạn ngày hôm đó, tôi đều khắc cốt ghi tâm.",
        )

    def test_caption_generation_recovers_json_with_one_trailing_brace(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "_ask_configured_api",
            return_value={
                "reply": '{"reply": "Chỉ lấy nội dung này.", "actions": []}\n}',
                "provider": "gemini",
                "model": "dyna-caption-model",
            },
        ):
            result = service.generate_caption(
                original_description="Mô tả gốc",
                instruction="Viết lại",
            )

        self.assertEqual(result["caption"], "Chỉ lấy nội dung này.")

    def test_subtitle_translation_preserves_ids_and_parses_json_fence(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "chat",
            return_value={
                "reply": (
                    '```json\n[{"id":"1","text":"Hello"},'
                    '{"id":"2","text":"See you again"}]\n```'
                )
            },
        ) as chat:
            result = service.translate_subtitles(
                [
                    {"id": "1", "text": "Xin chào"},
                    {"id": "2", "text": "Hẹn gặp lại"},
                ],
                source_language="vi",
                target_language="en",
            )

        self.assertEqual(
            result,
            [
                {"id": "1", "text": "Hello"},
                {"id": "2", "text": "See you again"},
            ],
        )
        _messages, context = chat.call_args.args
        self.assertEqual(context["mode"], "subtitle_translation")
        self.assertEqual(context["line_count"], 2)

    def test_subtitle_translation_rejects_missing_lines(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "chat",
            return_value={"reply": '[{"id":"1","text":"Hello"}]'},
        ):
            with self.assertRaises(AiAssistantError):
                service.translate_subtitles(
                    [
                        {"id": "1", "text": "Xin chào"},
                        {"id": "2", "text": "Hẹn gặp lại"},
                    ],
                    source_language="vi",
                    target_language="en",
                )

    def test_subtitle_translation_unwraps_nested_gateway_reply(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "chat",
            return_value={
                "reply": (
                    '{"reply":"[{\\"id\\":\\"1\\",\\"translation\\":\\"Xin chào\\"},'
                    '{\\"id\\":\\"2\\",\\"translation\\":\\"Tạm biệt\\"}]",'
                    '"actions":[]}'
                )
            },
        ):
            result = service.translate_subtitles(
                [
                    {"id": "1", "text": "你好"},
                    {"id": "2", "text": "再见"},
                ],
                source_language="zh",
                target_language="vi",
            )

        self.assertEqual(
            result,
            [{"id": "1", "text": "Xin chào"}, {"id": "2", "text": "Tạm biệt"}],
        )

    def test_subtitle_translation_repairs_plain_text_response_with_delimiters(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "chat",
            side_effect=[
                {"reply": "Tôi đã dịch phụ đề cho bạn."},
                {"reply": "1|||Xin chào\n2|||Tạm biệt"},
            ],
        ) as chat:
            result = service.translate_subtitles(
                [
                    {"id": "1", "text": "你好"},
                    {"id": "2", "text": "再见"},
                ],
                source_language="zh",
                target_language="vi",
            )

        self.assertEqual(
            result,
            [{"id": "1", "text": "Xin chào"}, {"id": "2", "text": "Tạm biệt"}],
        )
        self.assertEqual(chat.call_count, 2)

    def test_subtitle_translation_only_retries_ids_missing_from_partial_reply(self):
        service = AiAssistantService()
        with patch.object(
            service,
            "chat",
            side_effect=[
                {"reply": "1|||Xin chào\n3|||Hẹn gặp lại"},
                {"reply": "2|||Cảm ơn"},
            ],
        ) as chat:
            result = service.translate_subtitles(
                [
                    {"id": "1", "text": "你好"},
                    {"id": "2", "text": "谢谢"},
                    {"id": "3", "text": "再见"},
                ],
                source_language="zh",
                target_language="vi",
            )

        self.assertEqual(
            result,
            [
                {"id": "1", "text": "Xin chào"},
                {"id": "2", "text": "Cảm ơn"},
                {"id": "3", "text": "Hẹn gặp lại"},
            ],
        )
        retry_messages, retry_context = chat.call_args_list[1].args
        self.assertIn("2|||谢谢", retry_messages[0]["content"])
        self.assertNotIn("1|||你好", retry_messages[0]["content"])
        self.assertEqual(retry_context["line_count"], 1)

    def test_server_chat_is_disabled_without_commercial_account_system(self):
        service = AiAssistantService()

        with self.assertRaises(AiAssistantError) as caught:
            service.chat([{"role": "user", "content": "Chạy hồ sơ 2"}], {"profiles": []})
        self.assertEqual(caught.exception.status_code, 410)


if __name__ == "__main__":
    unittest.main()
