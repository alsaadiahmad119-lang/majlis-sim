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
