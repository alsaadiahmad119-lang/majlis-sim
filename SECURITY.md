# Security & data flow

## Where credentials go

MajlisSim reads three WhatsApp credentials from the environment. Each one
has exactly one destination, and none of them is ever logged or sent to a
third party:

| Credential | Issued by | Sent to | Purpose |
|---|---|---|---|
| `WHATSAPP_ACCESS_TOKEN` | Meta | `https://graph.facebook.com` only (Meta's official WhatsApp Cloud API), plus `lookaside.fbsbx.com` — the Meta media CDN host Meta itself returns for voice-note downloads | Download customer voice notes, send approved replies |
| `WHATSAPP_VERIFY_TOKEN` | You (chosen at webhook registration) | Nowhere — compared locally against Meta's webhook handshake | Prove you own the webhook endpoint |
| `WHATSAPP_APP_SECRET` | Meta | Nowhere — used locally as an HMAC key | Verify `X-Hub-Signature-256` on incoming webhooks |

The access token is a Meta credential, and `graph.facebook.com` is Meta's
own API host — the token goes to the brand that issued it, never to an
unrelated host. This is enforced in code, not just documented:
`_require_meta_media_url()` in `src/majlis_sim/whatsapp.py` refuses to
attach the token to any URL whose host is not `graph.facebook.com` or
`lookaside.fbsbx.com`, and the Graph API version and media/phone IDs are
validated before they enter a URL.

## Customer data

- Webhook message text and voice notes go only to the translation provider
  **you** configure (`MAJLIS_LLM_BASE_URL` / speech-to-text endpoint).
  MajlisSim has no server of its own in the loop and no telemetry.
- Downloaded voice-note audio is deleted immediately after transcription.
- The webhook handler suppresses request logging so customer data stays
  out of logs.
- Replies are not sent automatically unless you explicitly enable
  `--send-reply`, and never when the pipeline flags `needs_human`.

## MCP tools

The three MCP tools (`list_scenarios`, `get_scenario`,
`evaluate_transcript`) are read-only, non-destructive, idempotent and
closed-world (annotated as such). They read no credentials and make no
network calls; the WhatsApp credentials above are used only by the
optional webhook/CLI path, never by the MCP server.

## Reporting a vulnerability

Open a GitHub issue on this repository (without including any real token
or customer data), or email alsaadiahmad119@gmail.com.
