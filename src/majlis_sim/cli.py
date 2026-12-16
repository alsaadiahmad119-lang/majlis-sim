"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .evaluate import evaluate_transcript, summarize
from .mcp_server import serve
from .report import render_markdown
from .runner import run_command, run_demo, run_http
from .scenarios import SCENARIOS, get_scenario, list_scenarios
from .translate import OpenAICompatibleProvider, daily_digest
from .server import serve
from .whatsapp import serve_webhook


def _selected(scenario_id: str | None) -> list[dict]:
    return [get_scenario(scenario_id)] if scenario_id else list(SCENARIOS)


def _emit(results: list[dict], output: str | None, as_json: bool) -> int:
    summary = summarize(results)
    if as_json:
        print(json.dumps({"summary": summary, "results": results},
                         ensure_ascii=False, indent=2))
    else:
        for result in results:
            status = "PASS" if result["passed"] else "FAIL"
            print(f"{status}  {result['score']:>3}/100  {result['scenario_id']}")
            for check in result["checks"]:
                if not check["passed"]:
                    print(f"      ✗ {check['name']}: {check['detail']}")
        print(f"\nAverage: {summary['average_score']}/100 · "
              f"Passed {summary['passed']}/{summary['scenarios']}")
    if output:
        Path(output).write_text(render_markdown(results), encoding="utf-8")
        print(f"Report written to {output}", file=sys.stderr)
    return 0 if summary["failed"] == 0 else 1


def _load_transcript(path: str) -> tuple[str, list[str]]:
    text = Path(path).read_text(encoding="utf-8").strip()
    try:
        data = json.loads(text)
        return data["scenario_id"], list(data["replies"])
    except (json.JSONDecodeError, KeyError, TypeError):
        pass
    # JSONL fallback: one {"scenario_id": ..., "reply": ...} per line.
    scenario_id = None
    replies = []
    for line in text.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        scenario_id = row.get("scenario_id", scenario_id)
        replies.append(row["reply"])
    if not scenario_id:
        raise ValueError("Transcript must include scenario_id")
    return scenario_id, replies


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="majlis-sim",
        description="Test AI agents against Gulf Arabic customer scenarios.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List built-in scenarios")

    demo = sub.add_parser("demo", help="Run all scenarios against the built-in demo agent")
    demo.add_argument("--scenario")
    demo.add_argument("--out", help="Write a Markdown report to this path")
    demo.add_argument("--json", action="store_true")

    run = sub.add_parser("run", help="Run scenarios against your agent")
    run.add_argument("--scenario", help="Run one scenario instead of all")
    run.add_argument("--url", help="HTTP endpoint that accepts {message, history, scenario_id}")
    run.add_argument("--command", help="Local command that reads JSON on stdin")
    run.add_argument("--reply-field", default="reply")
    run.add_argument("--out", help="Write a Markdown report to this path")
    run.add_argument("--json", action="store_true")

    evaluate = sub.add_parser("eval", help="Evaluate a saved transcript JSON/JSONL file")
    evaluate.add_argument("transcript")
    evaluate.add_argument("--out", help="Write a Markdown report to this path")
    evaluate.add_argument("--json", action="store_true")

    sub.add_parser("mcp", help="Run as an MCP stdio server")

    translate = sub.add_parser(
        "translate", help="Translate a customer text/Arabizi message")
    translate.add_argument("text")
    translate.add_argument("--context", help="Recent conversation context")
    translate.add_argument("--targets", default="ar,en",
                           help="Comma-separated target language codes, e.g. ar,en,fr")

    translate_audio = sub.add_parser(
        "translate-audio", help="Transcribe and translate a voice note file")
    translate_audio.add_argument("audio")
    translate_audio.add_argument("--context", help="Recent conversation context")
    translate_audio.add_argument("--targets", default="ar,en",
                                 help="Comma-separated target language codes")

    speak = sub.add_parser(
        "speak", help="Speak text aloud as a voice-note audio file (TTS)")
    speak.add_argument("text", help="Text to speak, in any language")
    speak.add_argument("--out", default="reply-voice.ogg",
                       help="Output audio file (default reply-voice.ogg)")
    speak.add_argument("--voice", help="Provider voice name")

    digest = sub.add_parser(
        "digest", help="Daily owner summary from a JSON list of translated messages")
    digest.add_argument("messages", help="JSON file: list of translation results")
    digest.add_argument("--language", default="ar")

    webhook = sub.add_parser(
        "webhook", help="Run the WhatsApp Cloud API webhook receiver")
    webhook.add_argument("--port", type=int, default=8080)
    webhook.add_argument(
        "--send-reply", action="store_true",
        help="Send suggested replies automatically (off by default)")

    server = sub.add_parser(
        "serve", help="Run webhook + dashboard API server")
    server.add_argument("--port", type=int, default=8080)
    server.add_argument("--send-reply", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "list":
        for scenario in list_scenarios():
            print(f"{scenario['id']:<32} {scenario['dialect']:<8} {scenario['title']}")
        return 0

    if args.command == "mcp":
        return serve()

    if args.command == "demo":
        results = [evaluate_transcript(s, run_demo(s)) for s in _selected(args.scenario)]
        return _emit(results, args.out, args.json)

    if args.command == "run":
        if bool(args.url) == bool(args.command):
            parser.error("run requires exactly one of --url or --command")
        results = []
        for scenario in _selected(args.scenario):
            if args.url:
                replies = run_http(scenario, args.url, reply_field=args.reply_field)
            else:
                replies = run_command(scenario, args.command)
            results.append(evaluate_transcript(scenario, replies))
        return _emit(results, args.out, args.json)

    if args.command == "eval":
        scenario_id, replies = _load_transcript(args.transcript)
        result = evaluate_transcript(get_scenario(scenario_id), replies)
        return _emit([result], args.out, args.json)

    if args.command == "translate":
        result = OpenAICompatibleProvider().translate_text(
            args.text, context=args.context,
            target_languages=tuple(t.strip() for t in args.targets.split(",") if t.strip()))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.command == "translate-audio":
        result = OpenAICompatibleProvider().translate_audio(
            args.audio, context=args.context,
            target_languages=tuple(t.strip() for t in args.targets.split(",") if t.strip()))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.command == "speak":
        path = OpenAICompatibleProvider().synthesize_speech(
            args.text, args.out, voice=args.voice)
        print(f"Voice note written to {path}")
        return 0

    if args.command == "digest":
        data = json.loads(Path(args.messages).read_text(encoding="utf-8"))
        print(daily_digest(data if isinstance(data, list) else data.get("messages", []),
                           language=args.language))
        return 0

    if args.command == "webhook":
        return serve_webhook(port=args.port, send_reply=args.send_reply)

    if args.command == "serve":
        return serve(port=args.port, send_reply=args.send_reply)

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
