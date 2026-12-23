import hashlib
import hmac
import json
import unittest

from majlis_sim.translate import parse_translation
from majlis_sim.whatsapp import parse_webhook, process_message, verify_signature

SAMPLE = {
    "entry": [{
        "changes": [{
            "value": {
                "metadata": {"phone_number_id": "123"},
                "contacts": [{"wa_id": "971500000000",
                              "profile": {"name": "Ahmed"}}],
                "messages": [
                    {"id": "wamid.1", "from": "971500000000", "type": "text",
                     "text": {"body": "salam, abgha a7jez bokra"}},
                    {"id": "wamid.2", "from": "971500000000", "type": "audio",
                     "audio": {"id": "media1", "mime_type": "audio/ogg; codecs=opus",
                               "voice": True}},
                    {"id": "wamid.3", "from": "971500000000", "type": "image",
                     "image": {"id": "img1"}},
                ],
            }
        }]
    }]
}


class FakeProvider:
    def translate_text(self, text, context=None):
        return parse_translation(json.dumps({
            "source_language": "arabizi",
            "dialect": "gulf",
            "normalized_text": "سلام، أبغى أحجز بكرا",
            "translation_en": "Hi, I want to book tomorrow",
            "translation_msa": "مرحبًا، أريد الحجز غدًا",
            "summary": "Customer wants a booking tomorrow",
            "intent": "booking",
            "entities": {"date": "tomorrow"},
            "suggested_reply": "هلا فيك، أي وقت يناسبك بكرا؟",
            "needs_human": False,
            "confidence": 0.95,
        }, ensure_ascii=False), original=text)


class WebhookTests(unittest.TestCase):
    def test_parse_text_and_audio_ignores_other_types(self):
        messages = parse_webhook(SAMPLE)
        self.assertEqual([m["type"] for m in messages], ["text", "audio"])
        self.assertEqual(messages[0]["contact_name"], "Ahmed")
        self.assertTrue(messages[1]["voice"])

    def test_signature_verification(self):
        body = b'{"hello":"world"}'
        secret = "test-secret"
        signature = "sha256=" + hmac.new(
            secret.encode(), body, hashlib.sha256).hexdigest()
        self.assertTrue(verify_signature(body, signature, secret))
        self.assertFalse(verify_signature(body, "sha256=bad", secret))

    def test_process_text_message(self):
        message = parse_webhook(SAMPLE)[0]
        result = process_message(message, provider=FakeProvider())
        self.assertEqual(result["intent"], "booking")
        self.assertEqual(result["translation_en"], "Hi, I want to book tomorrow")
        self.assertFalse(result["needs_human"])


class TranslationParseTests(unittest.TestCase):
    def test_any_language_translations(self):
        result = parse_translation(json.dumps({
            "source_language": "fr", "source_language_name": "French",
            "translations": {"ar": "مرحبًا، أريد الحجز غدًا",
                             "en": "Hello, I want to book tomorrow"},
            "intent": "booking"}, ensure_ascii=False),
            original="Bonjour, je veux réserver demain")
        self.assertEqual(result["source_language"], "fr")
        self.assertEqual(result["translations"]["ar"], "مرحبًا، أريد الحجز غدًا")
        self.assertEqual(result["translation_en"], "Hello, I want to book tomorrow")

    def test_code_fence_tolerated(self):
        result = parse_translation(
            '```json\n{"translation_en": "hello", "intent": "other"}\n```',
            original="هلا")
        self.assertEqual(result["translation_en"], "hello")
        self.assertEqual(result["original"], "هلا")


if __name__ == "__main__":
    unittest.main()


class SpeechSynthesisTests(unittest.TestCase):
    def test_synthesize_speech_writes_audio_file(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from majlis_sim.translate import OpenAICompatibleProvider

        provider = OpenAICompatibleProvider(llm_api_key="test-key")
        fake = MagicMock()
        fake.read.return_value = b"fake-opus-audio"
        fake.__enter__ = lambda self: fake
        fake.__exit__ = lambda self, *a: False
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "reply.ogg"
            with patch("majlis_sim.translate.urllib.request.urlopen", return_value=fake) as mocked:
                path = provider.synthesize_speech("Bonjour, votre rendez-vous est confirmé.", out)
            self.assertEqual(path.read_bytes(), b"fake-opus-audio")
            request = mocked.call_args[0][0]
            self.assertTrue(request.full_url.endswith("/audio/speech"))


class GlossaryDigestTests(unittest.TestCase):
    def test_daily_digest_counts_languages_and_urgent(self):
        from majlis_sim.translate import daily_digest
        messages = [
            {"source_language_name": "French", "intent": "booking", "needs_human": False, "summary": "حجز"},
            {"source_language_name": "Urdu", "intent": "complaint", "needs_human": True, "summary": "شكوى"},
        ]
        text = daily_digest(messages)
        self.assertIn("2 رسالة", text)
        self.assertIn("French", text)
        self.assertIn("تحتاج تدخلًا بشريًا: 1", text)

    def test_load_glossary_from_file(self):
        import json, tempfile
        from pathlib import Path
        from majlis_sim.translate import load_glossary
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "glossary.json"
            file.write_text(json.dumps({"root canal": "علاج العصب"}), encoding="utf-8")
            self.assertEqual(load_glossary(file), {"root canal": "علاج العصب"})

class MetaHostAllowlistTests(unittest.TestCase):
    def test_token_only_sent_to_meta_hosts(self):
        from majlis_sim.whatsapp import _require_meta_media_url
        self.assertTrue(_require_meta_media_url(
            "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1"))
        self.assertTrue(_require_meta_media_url(
            "https://graph.facebook.com/v25.0/123"))
        for bad in ("https://evil.example.com/x",
                    "https://graph.facebook.com.evil.com/x",
                    "http://lookaside.fbsbx.com/x"):
            with self.assertRaises(ValueError):
                _require_meta_media_url(bad)

    def test_graph_version_validated(self):
        from majlis_sim.whatsapp import WhatsAppClient
        with self.assertRaises(ValueError):
            WhatsAppClient(access_token="x", graph_version="../../evil")
