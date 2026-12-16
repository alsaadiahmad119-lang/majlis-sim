"""WhatsApp conversation translation for businesses, in any language.

Pipeline: customer text / voice note in any world language
  -> transcript -> translation into your chosen languages -> summary,
  intent, entities -> suggested reply in the customer's own language.

Providers are OpenAI-compatible HTTP endpoints configured by environment
variables, so the same code works with hosted APIs or a local model server:

  MAJLIS_LLM_BASE_URL   e.g. https://api.openai.com/v1
  MAJLIS_LLM_API_KEY
  MAJLIS_LLM_MODEL
  MAJLIS_STT_BASE_URL   defaults to MAJLIS_LLM_BASE_URL
  MAJLIS_STT_API_KEY    defaults to MAJLIS_LLM_API_KEY
  MAJLIS_STT_MODEL      e.g. whisper-1
  MAJLIS_TTS_BASE_URL   defaults to MAJLIS_LLM_BASE_URL
  MAJLIS_TTS_API_KEY    defaults to MAJLIS_LLM_API_KEY
  MAJLIS_TTS_MODEL      e.g. gpt-4o-mini-tts
  MAJLIS_TTS_VOICE      e.g. alloy
"""

from __future__ import annotations

import json
import mimetypes
import os
import urllib.request
import uuid
from pathlib import Path

SYSTEM_PROMPT = """You translate WhatsApp customer messages for a business.
The customer may write or speak ANY language: English, French, Urdu, Russian,
Arabic (any dialect or Arabizi), Hindi, Spanish, Chinese, or a mix of languages.

Translate into these target languages: {targets}

Return ONLY a JSON object with these fields:
{{
  "source_language": "ISO 639-1 code of the customer's language, e.g. en, fr, ur, ru, ar",
  "source_language_name": "the language name in English, e.g. French",
  "dialect": "dialect or variety if relevant, otherwise unknown",
  "normalized_text": "the message cleaned up in its original language and script",
  "translations": {{"<target language code>": "natural translation"}},
  "summary": "one short sentence in the first target language: what the customer wants",
  "intent": "price|booking|order_status|complaint|refund|location|hours|other",
  "entities": {{"name": null, "date": null, "time": null, "price": null, "order_id": null, "phone": null}},
  "suggested_reply": "a polite reply in the customer's own language, with a clear next step; never invent prices, discounts or guarantees",
  "needs_human": false,
  "confidence": 0.0
}}
Preserve names, numbers, prices and dates exactly. If the customer is angry,
asks for a refund, or requests private data, set needs_human to true."""


class ProviderError(RuntimeError):
    pass


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name) or default


class OpenAICompatibleProvider:
    """Chat + transcription through OpenAI-compatible endpoints."""

    def __init__(self, llm_base_url=None, llm_api_key=None, llm_model=None,
                 stt_base_url=None, stt_api_key=None, stt_model=None,
                 tts_base_url=None, tts_api_key=None, tts_model=None,
                 tts_voice=None, timeout=60):
        self.llm_base_url = (llm_base_url or _env("MAJLIS_LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.llm_api_key = llm_api_key or _env("MAJLIS_LLM_API_KEY")
        self.llm_model = llm_model or _env("MAJLIS_LLM_MODEL")
        self.stt_base_url = (stt_base_url or _env("MAJLIS_STT_BASE_URL", self.llm_base_url)).rstrip("/")
        self.stt_api_key = stt_api_key or _env("MAJLIS_STT_API_KEY", self.llm_api_key)
        self.stt_model = stt_model or _env("MAJLIS_STT_MODEL", "whisper-1")
        self.tts_base_url = (tts_base_url or _env("MAJLIS_TTS_BASE_URL", self.llm_base_url)).rstrip("/")
        self.tts_api_key = tts_api_key or _env("MAJLIS_TTS_API_KEY", self.llm_api_key)
        self.tts_model = tts_model or _env("MAJLIS_TTS_MODEL", "gpt-4o-mini-tts")
        self.tts_voice = tts_voice or _env("MAJLIS_TTS_VOICE", "alloy")
        self.timeout = timeout

    def _require(self, value, name):
        if not value:
            raise ProviderError(
                f"Missing {name}. Set MAJLIS_LLM_API_KEY and MAJLIS_LLM_MODEL "
                "(and optionally MAJLIS_LLM_BASE_URL / MAJLIS_STT_MODEL)."
            )
        return value

    def translate_text(self, text: str, context: str | None = None,
                       target_languages=("ar", "en"),
                       glossary: dict | None = None) -> dict:
        self._require(self.llm_api_key, "LLM API key")
        self._require(self.llm_model, "LLM model")
        user = text if not context else f"Conversation context:\n{context}\n\nNew message:\n{text}"
        terms = glossary if glossary is not None else load_glossary()
        if terms:
            pairs = "\n".join(f"- {k} = {v}" for k, v in terms.items())
            user += ("\n\nBusiness glossary (always translate these terms "
                     f"exactly as shown):\n{pairs}")
        payload = json.dumps({
            "model": self.llm_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT.format(targets=", ".join(target_languages))},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{self.llm_base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.llm_api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        return parse_translation(content, original=text, target_languages=target_languages)

    def transcribe_audio(self, audio_path: str | Path) -> str:
        self._require(self.stt_api_key, "STT API key")
        path = Path(audio_path)
        boundary = uuid.uuid4().hex
        mime = mimetypes.guess_type(path.name)[0] or "audio/ogg"
        body = b"".join([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="model"\r\n\r\n{self.stt_model}\r\n'.encode(),
            f"--{boundary}\r\n".encode(),
            *([f'Content-Disposition: form-data; name="language"\r\n\r\n{os.environ["MAJLIS_STT_LANGUAGE"]}\r\n'.encode(),
               f"--{boundary}\r\n".encode()] if os.environ.get("MAJLIS_STT_LANGUAGE") else []),
            f"--{boundary}\r\n".encode(),
            (f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
             f"Content-Type: {mime}\r\n\r\n").encode(),
            path.read_bytes(),
            f"\r\n--{boundary}--\r\n".encode(),
        ])
        request = urllib.request.Request(
            f"{self.stt_base_url}/audio/transcriptions",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {self.stt_api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        text = data.get("text", "").strip()
        if not text:
            raise ProviderError(f"Transcription returned no text: {data!r}")
        return text

    def synthesize_speech(self, text: str, output_path: str | Path,
                          voice: str | None = None,
                          response_format: str = "opus") -> Path:
        """Speak text aloud (e.g. the suggested reply in the customer's
        language) and save it as an audio file ready to send as a voice note."""
        self._require(self.tts_api_key, "TTS API key")
        if not text.strip():
            raise ProviderError("Nothing to speak: text is empty.")
        payload = json.dumps({
            "model": self.tts_model,
            "voice": voice or self.tts_voice,
            "input": text,
            "response_format": response_format,
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{self.tts_base_url}/audio/speech",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.tts_api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            audio = response.read()
        if not audio:
            raise ProviderError("Speech synthesis returned no audio.")
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(audio)
        return path

    def translate_audio(self, audio_path: str | Path, context: str | None = None,
                        target_languages=("ar", "en")) -> dict:
        transcript = self.transcribe_audio(audio_path)
        result = self.translate_text(transcript, context=context,
                                     target_languages=target_languages)
        result["transcript"] = transcript
        result["input_type"] = "audio"
        return result


def parse_translation(content: str, original: str = "",
                      target_languages=("ar", "en")) -> dict:
    """Parse and normalize the model's JSON, tolerating code fences."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderError(f"Translation model did not return JSON: {content[:200]!r}") from exc
    translations = data.get("translations") or {}
    # Backward compatibility with the earlier Arabic-focused schema.
    if data.get("translation_en"):
        translations.setdefault("en", data["translation_en"])
    if data.get("translation_msa"):
        translations.setdefault("ar", data["translation_msa"])
    result = {
        "original": original,
        "input_type": "text",
        "source_language": data.get("source_language", "unknown"),
        "source_language_name": data.get("source_language_name", ""),
        "dialect": data.get("dialect", "unknown"),
        "normalized_text": data.get("normalized_text", original),
        "translations": translations,
        "translation_en": translations.get("en", ""),
        "translation_msa": translations.get("ar", ""),
        "summary": data.get("summary", ""),
        "intent": data.get("intent", "other"),
        "entities": data.get("entities") or {},
        "suggested_reply": data.get("suggested_reply", ""),
        "needs_human": bool(data.get("needs_human", False)),
        "confidence": data.get("confidence"),
    }
    return result


def load_glossary(path: str | Path | None = None) -> dict:
    """Load the business glossary: terms that must always translate the same
    way (service names, prices, brand words). JSON object in the file named
    by MAJLIS_GLOSSARY_FILE, e.g. {"root canal": "علاج العصب"}."""
    file = path or os.environ.get("MAJLIS_GLOSSARY_FILE")
    if not file:
        return {}
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def daily_digest(messages: list[dict], language: str = "ar") -> str:
    """One-page daily summary for the business owner: how many customers,
    which languages, what they wanted, and who still needs a human."""
    if not messages:
        return "لا رسائل اليوم." if language == "ar" else "No messages today."
    from collections import Counter
    languages = Counter(m.get("source_language_name") or m.get("source_language", "?") for m in messages)
    intents = Counter(m.get("intent", "other") for m in messages)
    urgent = [m for m in messages if m.get("needs_human")]
    bookings = [m for m in messages if m.get("intent") == "booking"]
    if language == "ar":
        lines = [f"ملخص اليوم: {len(messages)} رسالة عميل.",
                 "اللغات: " + "، ".join(f"{k} ({v})" for k, v in languages.most_common()),
                 "الطلبات: " + "، ".join(f"{k} ({v})" for k, v in intents.most_common())]
        if bookings:
            lines.append(f"طلبات حجز: {len(bookings)}")
        if urgent:
            lines.append(f"تحتاج تدخلًا بشريًا: {len(urgent)}")
            lines += [f"- {m.get('summary','')}" for m in urgent[:5]]
        return "\n".join(lines)
    lines = [f"Today: {len(messages)} customer messages.",
             "Languages: " + ", ".join(f"{k} ({v})" for k, v in languages.most_common()),
             "Intents: " + ", ".join(f"{k} ({v})" for k, v in intents.most_common())]
    if urgent:
        lines.append(f"Needs a human: {len(urgent)}")
    return "\n".join(lines)
