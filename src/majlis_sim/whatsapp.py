"""Meta WhatsApp Business Platform (Cloud API) integration.

Receives webhook events, downloads voice-note media, runs the translation
pipeline and optionally sends the suggested reply back.  Sending is off by
default: a human should approve replies until the agent earns trust.

Environment:
  WHATSAPP_VERIFY_TOKEN     token you choose when registering the webhook
  WHATSAPP_ACCESS_TOKEN     Meta access token (media download / sending)
  WHATSAPP_PHONE_NUMBER_ID  sending number id
  WHATSAPP_APP_SECRET       optional, enables X-Hub-Signature-256 checks
  WHATSAPP_GRAPH_VERSION    optional, defaults to v25.0
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .translate import OpenAICompatibleProvider

# Meta's official WhatsApp Cloud API host. The WHATSAPP_ACCESS_TOKEN is a
# Meta-issued credential and is only ever sent to Meta hosts below:
# graph.facebook.com (Cloud API) and lookaside.fbsbx.com (the media CDN
# host Meta returns for voice-note downloads). It is never sent anywhere else.
META_GRAPH_API_BASE = "https://graph.facebook.com"
META_MEDIA_HOSTS = frozenset({"graph.facebook.com", "lookaside.fbsbx.com"})
_GRAPH_VERSION_RE = re.compile(r"^v\d+\.\d+$")
_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _require_meta_media_url(url: str) -> str:
    """Refuse to send the Meta access token to any non-Meta host."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in META_MEDIA_HOSTS:
        raise ValueError(
            f"Refusing to send WHATSAPP_ACCESS_TOKEN to non-Meta host: "
            f"{parsed.hostname!r}")
    return url


def parse_webhook(payload: dict) -> list[dict]:
    """Extract customer messages from a Cloud API webhook payload."""
    messages = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = {c.get("wa_id"): c for c in value.get("contacts", [])}
            for message in value.get("messages", []):
                kind = message.get("type")
                item = {
                    "id": message.get("id"),
                    "from": message.get("from"),
                    "timestamp": message.get("timestamp"),
                    "type": kind,
                    "contact_name": (contacts.get(message.get("from"), {})
                                     .get("profile", {}).get("name")),
                    "phone_number_id": value.get("metadata", {}).get("phone_number_id"),
                }
                if kind == "text":
                    item["text"] = message.get("text", {}).get("body", "")
                elif kind == "audio":
                    audio = message.get("audio", {})
                    item["media_id"] = audio.get("id")
                    item["mime_type"] = audio.get("mime_type")
                    item["voice"] = bool(audio.get("voice"))
                else:
                    continue
                messages.append(item)
    return messages


def verify_signature(body: bytes, signature_header: str | None, app_secret: str) -> bool:
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))


class WhatsAppClient:
    def __init__(self, access_token=None, phone_number_id=None, graph_version=None, timeout=30):
        self.access_token = access_token or os.environ.get("WHATSAPP_ACCESS_TOKEN")
        self.phone_number_id = phone_number_id or os.environ.get("WHATSAPP_PHONE_NUMBER_ID")
        self.graph_version = graph_version or os.environ.get("WHATSAPP_GRAPH_VERSION", "v25.0")
        if not _GRAPH_VERSION_RE.match(self.graph_version):
            raise ValueError(f"Invalid WHATSAPP_GRAPH_VERSION: {self.graph_version!r}")
        self.timeout = timeout

    def _get_json(self, url: str) -> dict:
        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {self.access_token}"})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def download_media(self, media_id: str) -> Path:
        """Download webhook media. Media ids expire, so fetch immediately."""
        if not self.access_token:
            raise RuntimeError("WHATSAPP_ACCESS_TOKEN is required to download media")
        if not _ID_RE.match(str(media_id)):
            raise ValueError(f"Invalid media id: {media_id!r}")
        meta = self._get_json(
            f"{META_GRAPH_API_BASE}/{self.graph_version}/{media_id}")
        request = urllib.request.Request(
            _require_meta_media_url(meta["url"]),
            headers={"Authorization": f"Bearer {self.access_token}"})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = response.read()
        suffix = ".ogg" if "ogg" in (meta.get("mime_type") or "") else ".audio"
        handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        handle.write(data)
        handle.close()
        return Path(handle.name)

    def send_text(self, to: str, text: str) -> dict:
        if not self.access_token or not self.phone_number_id:
            raise RuntimeError(
                "WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID are required to send")
        payload = json.dumps({
            "messaging_product": "whatsapp",
            "to": to,
            "type": "text",
            "text": {"body": text},
        }).encode("utf-8")
        if not _ID_RE.match(str(self.phone_number_id)):
            raise ValueError(f"Invalid phone number id: {self.phone_number_id!r}")
        request = urllib.request.Request(
            f"{META_GRAPH_API_BASE}/{self.graph_version}/"
            f"{self.phone_number_id}/messages",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.access_token}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))


def process_message(message: dict, provider=None, client=None, send_reply=False) -> dict:
    """Translate one parsed webhook message; optionally send the reply."""
    provider = provider or OpenAICompatibleProvider()
    if message["type"] == "text":
        result = provider.translate_text(message["text"])
    elif message["type"] == "audio":
        client = client or WhatsAppClient()
        audio_path = client.download_media(message["media_id"])
        try:
            result = provider.translate_audio(audio_path)
        finally:
            audio_path.unlink(missing_ok=True)  # do not retain customer audio
    else:
        raise ValueError(f"Unsupported message type: {message['type']}")

    result["message_id"] = message.get("id")
    result["from"] = message.get("from")
    result["contact_name"] = message.get("contact_name")
    if send_reply and result.get("suggested_reply") and not result.get("needs_human"):
        client = client or WhatsAppClient()
        result["send_result"] = client.send_text(message["from"], result["suggested_reply"])
    return result


def make_handler(send_reply=False):
    verify_token = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
    app_secret = os.environ.get("WHATSAPP_APP_SECRET")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep customer data out of logs
            pass

        def do_GET(self):
            query = parse_qs(urlparse(self.path).query)
            if (query.get("hub.mode") == ["subscribe"]
                    and query.get("hub.verify_token") == [verify_token]):
                body = query.get("hub.challenge", [""])[0].encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(403)
                self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            if app_secret and not verify_signature(
                    body, self.headers.get("X-Hub-Signature-256"), app_secret):
                self.send_response(403)
                self.end_headers()
                return
            try:
                payload = json.loads(body.decode("utf-8"))
                results = [process_message(m, send_reply=send_reply)
                           for m in parse_webhook(payload)]
                output = json.dumps({"results": results}, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(output)
            except Exception as exc:
                output = json.dumps({"error": str(exc)}).encode()
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(output)

    return Handler


def serve_webhook(port: int = 8080, send_reply: bool = False) -> int:
    server = HTTPServer(("0.0.0.0", port), make_handler(send_reply=send_reply))
    print(f"MajlisSim WhatsApp webhook listening on :{port} "
          f"(send_reply={'on' if send_reply else 'off'})")
    server.serve_forever()
    return 0
