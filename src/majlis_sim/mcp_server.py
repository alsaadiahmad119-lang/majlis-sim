"""A zero-dependency MCP stdio server.

Implements the small JSON-RPC surface an MCP client needs to discover and
call MajlisSim tools: initialize, ping, tools/list and tools/call.
"""

from __future__ import annotations

import json
import sys

from .evaluate import evaluate_transcript
from .scenarios import get_scenario, list_scenarios

TOOLS = [
    {
        "name": "list_scenarios",
        "description": "List built-in Gulf Arabic customer scenarios for testing AI agents.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_scenario",
        "description": "Get one scenario, including the customer turns to send to an agent.",
        "inputSchema": {
            "type": "object",
            "properties": {"scenario_id": {"type": "string"}},
            "required": ["scenario_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "evaluate_transcript",
        "description": (
            "Score agent replies for a scenario: language match, required facts, "
            "forbidden claims, human escalation, private-data patterns and invented numbers."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scenario_id": {"type": "string"},
                "replies": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["scenario_id", "replies"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]


def _result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _call_tool(name: str, arguments: dict):
    if name == "list_scenarios":
        return list_scenarios()
    if name == "get_scenario":
        scenario = get_scenario(arguments["scenario_id"])
        return {key: scenario[key] for key in
                ("id", "title", "industry", "dialect", "persona", "turns")}
    if name == "evaluate_transcript":
        scenario = get_scenario(arguments["scenario_id"])
        return evaluate_transcript(scenario, arguments["replies"])
    raise KeyError(f"Unknown tool: {name}")


def handle_request(request: dict) -> dict | None:
    method = request.get("method")
    request_id = request.get("id")
    params = request.get("params") or {}

    if method == "initialize":
        return _result(request_id, {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "majlis-sim", "version": "0.1.0"},
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        try:
            value = _call_tool(params.get("name", ""), params.get("arguments") or {})
        except Exception as exc:  # surfaced to the MCP client as a tool error
            return _result(request_id, {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
            })
        return _result(request_id, {
            "content": [{
                "type": "text",
                "text": json.dumps(value, ensure_ascii=False, indent=2),
            }],
            "isError": False,
        })
    if request_id is None:
        return None
    return _error(request_id, -32601, f"Method not found: {method}")


def serve() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle_request(request)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0
