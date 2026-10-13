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


if __name__ == "__main__":
    unittest.main()
