"""HTTP server: WhatsApp webhook + dashboard API in one process.

Endpoints:
  GET  /health          -> {"ok": true}
  GET  /webhook         -> Meta webhook verification
  POST /webhook         -> receive WhatsApp messages, translate, store
  GET  /api/messages    -> translated conversations for the dashboard
  POST /api/messages/<id>/reply  {"text": "..."} -> send reply via WhatsApp

Storage is in-memory for the MVP; swap `STORE` for a database before
serving paying customers. Set MAJLIS_API_TOKEN to protect /api/*.
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from .whatsapp import WhatsAppClient, parse_webhook, process_message, verify_signature

STORE: list[dict] = []
MAX_STORED = 500


def _authorized(handler) -> bool:
    token = os.environ.get("MAJLIS_API_TOKEN")
    if not token:
        return True
    return handler.headers.get("Authorization") == f"Bearer {token}"


def make_handler(send_reply: bool = False):
    verify_token = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
    app_secret = os.environ.get("WHATSAPP_APP_SECRET")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, code: int, payload: dict):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self._json(204, {})

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/health":
                return self._json(200, {"ok": True, "messages": len(STORE)})
            if path == "/webhook":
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
                return
            if path == "/api/messages":
                if not _authorized(self):
                    return self._json(401, {"error": "unauthorized"})
                return self._json(200, {"messages": list(reversed(STORE))})
            return self._json(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            if path == "/webhook":
                if app_secret and not verify_signature(
                        body, self.headers.get("X-Hub-Signature-256"), app_secret):
                    return self._json(403, {"error": "bad signature"})
                try:
                    payload = json.loads(body.decode("utf-8"))
                    results = []
                    for message in parse_webhook(payload):
                        if any(m.get("message_id") == message.get("id") for m in STORE):
                            continue  # webhook retry, already processed
                        result = process_message(message, send_reply=send_reply)
                        result["status"] = "new"
                        STORE.append(result)
                        del STORE[:-MAX_STORED]
                        results.append(result)
                    return self._json(200, {"results": results})
                except Exception as exc:
                    return self._json(500, {"error": str(exc)})
            if path.startswith("/api/messages/") and path.endswith("/reply"):
                if not _authorized(self):
                    return self._json(401, {"error": "unauthorized"})
                message_id = path.split("/")[3]
                item = next((m for m in STORE if m.get("message_id") == message_id), None)
                if item is None:
                    return self._json(404, {"error": "message not found"})
                try:
                    text = json.loads(body.decode("utf-8"))["text"]
                    send_result = WhatsAppClient().send_text(item["from"], text)
                    item["status"] = "done"
                    item["sent_reply"] = text
                    return self._json(200, {"ok": True, "send_result": send_result})
                except Exception as exc:
                    return self._json(500, {"error": str(exc)})
            return self._json(404, {"error": "not found"})

    return Handler


def serve(port: int = 8080, send_reply: bool = False) -> int:
    server = HTTPServer(("0.0.0.0", port), make_handler(send_reply=send_reply))
    print(f"MajlisSim server listening on :{port} "
          f"(webhook /webhook, dashboard API /api/messages)")
    server.serve_forever()
    return 0
