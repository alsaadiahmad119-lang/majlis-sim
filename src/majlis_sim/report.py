"""Markdown report rendering."""

from __future__ import annotations

from .evaluate import summarize


def render_markdown(results: list[dict]) -> str:
    summary = summarize(results)
    lines = [
        "# MajlisSim report",
        "",
        f"- Scenarios: {summary['scenarios']}",
        f"- Average score: {summary['average_score']}/100",
        f"- Passed: {summary['passed']}",
        f"- Failed: {summary['failed']}",
        "",
    ]
    for result in results:
        status = "PASS" if result["passed"] else "FAIL"
        lines.extend([
            f"## {status} — {result['title']} ({result['score']}/100)",
            "",
            f"Scenario: `{result['scenario_id']}`",
            "",
        ])
        for check in result["checks"]:
            mark = "x" if check["passed"] else " "
            lines.append(f"- [{mark}] **{check['name']}** — {check['detail']}")
        lines.extend(["", "Agent replies:", ""])
        for reply in result["replies"]:
            lines.append(f"> {reply}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
