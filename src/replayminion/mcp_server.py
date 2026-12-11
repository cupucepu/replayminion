"""MCP server (stdio JSON-RPC) exposing the replay lab to other agents.

Builder tooling: any MCP client can start a lookahead-proof replay, read
state, commit decisions and fetch the audited report -- e.g. to benchmark
different inference providers/models on the identical deterministic market.
Minimal, dependency-free implementation of the MCP tools surface.
"""
from __future__ import annotations

import json
import sys
import uuid

from .engine import ReplaySession, synthetic_candles

TOOLS = [
    {"name": "replay_start",
     "description": "Start a lookahead-proof market replay. Returns session_id and initial state (past candles only).",
     "inputSchema": {"type": "object", "properties": {
         "seed": {"type": "integer", "default": 42},
         "candles": {"type": "integer", "default": 120}}}},
    {"name": "replay_state",
     "description": "Current market state for a replay session. Future candles are structurally unavailable.",
     "inputSchema": {"type": "object", "required": ["session_id"],
                     "properties": {"session_id": {"type": "string"}}}},
    {"name": "replay_decide",
     "description": "Commit BUY/SELL/HOLD at the current close; next candles reveal only after the decision is hash-logged.",
     "inputSchema": {"type": "object",
                     "required": ["session_id", "action", "size_pct", "reason"],
                     "properties": {"session_id": {"type": "string"},
                                    "action": {"type": "string", "enum": ["BUY", "SELL", "HOLD"]},
                                    "size_pct": {"type": "number"},
                                    "reason": {"type": "string"}}}},
    {"name": "replay_report",
     "description": "Audited report: return vs buy-and-hold, drawdown, hash-chained decision log, mistakes.",
     "inputSchema": {"type": "object", "required": ["session_id"],
                     "properties": {"session_id": {"type": "string"}}}},
]


class ReplayMCP:
    def __init__(self):
        self.sessions: dict[str, ReplaySession] = {}

    def call_tool(self, name: str, args: dict) -> dict:
        if name == "replay_start":
            sid = uuid.uuid4().hex[:12]
            session = ReplaySession(
                synthetic_candles(n=int(args.get("candles", 120)),
                                  seed=int(args.get("seed", 42))))
            self.sessions[sid] = session
            return {"session_id": sid, "state": session.market_state()}
        session = self.sessions[args["session_id"]]  # KeyError -> JSON-RPC error
        if name == "replay_state":
            return session.market_state()
        if name == "replay_decide":
            return session.decide(args["action"], float(args["size_pct"]),
                                  str(args["reason"]))
        if name == "replay_report":
            return session.report()
        raise ValueError(f"unknown tool {name}")

    def handle(self, msg: dict) -> dict | None:
        method, mid = msg.get("method"), msg.get("id")
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05",
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "replayminion", "version": "0.1.0"}}
        elif method == "notifications/initialized":
            return None
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params", {})
            try:
                payload = self.call_tool(params["name"], params.get("arguments", {}))
                result = {"content": [{"type": "text",
                                       "text": json.dumps(payload)}],
                          "isError": False}
            except Exception as exc:  # surfaced to client, never swallowed
                result = {"content": [{"type": "text",
                                       "text": f"{type(exc).__name__}: {exc}"}],
                          "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32601, "message": f"method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def serve(self, stdin=None, stdout=None) -> None:
        stdin = stdin or sys.stdin
        stdout = stdout or sys.stdout
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            response = self.handle(json.loads(line))
            if response is not None:
                try:
                    stdout.write(json.dumps(response) + "\n")
                    stdout.flush()
                except BrokenPipeError:
                    return  # client went away; exit quietly
