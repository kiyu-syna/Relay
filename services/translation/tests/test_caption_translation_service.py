import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import core.config as config
from services.translation import caption_translation_service as service


class CaptionTranslationServiceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        patcher = patch.object(config, "BASE_DIR", self._tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        secrets = patch.multiple(
            service,
            protect_secret=lambda value: "enc:" + value[::-1],
            unprotect_secret=lambda value: value.removeprefix("enc:")[::-1],
        )
        secrets.start()
        self.addCleanup(secrets.stop)

    def _save(self, key="sk-secret"):
        return service.save_config(
            provider="openai",
            model="gpt-test",
            endpoint="https://api.example.com/v1/chat/completions",
            api_key=key,
        )

    def test_public_config_never_exposes_the_key(self):
        public = self._save()

        self.assertTrue(public["has_key"])
        self.assertNotIn("sk-secret", json.dumps(public))
        stored = Path(self._tmp.name, "config", "ai_translation.json").read_text(encoding="utf-8")
        self.assertNotIn("sk-secret", stored)

    def test_empty_key_keeps_existing_key(self):
        self._save()
        public = self._save(key="")

        self.assertTrue(public["has_key"])

    def test_translate_requires_configuration(self):
        with self.assertRaises(service.TranslationError):
            service.translate_caption("你好")

    def test_translate_sends_prompt_and_returns_text(self):
        self._save()
        response = MagicMock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": " Xin chào "}}]}

        with patch.object(service.requests, "post", return_value=response) as post:
            result = service.translate_caption("你好", "Dịch sang tiếng Việt")

        self.assertEqual(result, "Xin chào")
        sent = post.call_args.kwargs
        self.assertEqual(sent["headers"]["Authorization"], "Bearer sk-secret")
        self.assertEqual(sent["json"]["messages"][0]["content"], "Dịch sang tiếng Việt")
        self.assertEqual(sent["json"]["messages"][1]["content"], "你好")

    def test_api_error_is_reported(self):
        self._save()
        response = MagicMock(status_code=401)
        response.json.return_value = {"error": {"message": "bad key"}}

        with patch.object(service.requests, "post", return_value=response):
            with self.assertRaises(service.TranslationError) as raised:
                service.translate_caption("你好")

        self.assertIn("401", str(raised.exception))

    def test_translate_to_names_the_language(self):
        self._save()
        response = MagicMock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "Hello"}}]}

        with patch.object(service.requests, "post", return_value=response) as post:
            result = service.translate_to("你好", "en")

        self.assertEqual(result, "Hello")
        self.assertIn("English", post.call_args.kwargs["json"]["messages"][0]["content"])

    def test_translate_to_refuses_unknown_language(self):
        self._save()
        with patch.object(service.requests, "post") as post:
            with self.assertRaises(service.TranslationError):
                service.translate_to("你好", "xx")
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
