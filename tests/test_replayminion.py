import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from replayminion.brains import RuleBrain
from replayminion.engine import ReplaySession, synthetic_candles
from replayminion.ledger import Ledger
from replayminion.mcp_server import ReplayMCP


class TestLookaheadProof(unittest.TestCase):
    def test_visible_never_contains_future(self):
        candles = synthetic_candles()
        session = ReplaySession(candles)
        seen_ts = {c.ts for c in session.visible()}
        future_ts = {c.ts for c in candles[session.index + 1:]}
        self.assertTrue(seen_ts.isdisjoint(future_ts))
        self.assertEqual(len(session.visible()), session.warmup)
        state = session.market_state()
        self.assertNotIn(candles[-1].close, state["recent_closes"][-1:])

    def test_decision_logged_before_reveal_and_hash_chained(self):
        session = ReplaySession(synthetic_candles())
        first_index = session.index
        out = session.decide("BUY", 50, "test")
        self.assertEqual(out["decision"]["index"], first_index)
        # Receipt only: no post-reveal state leaks into the deciding turn.
        self.assertTrue(out["committed"])
        self.assertNotIn("state", out)
        self.assertGreater(session.index, first_index)
        session.decide("HOLD", 0, "test")
        d1, d2 = session.decisions
        self.assertEqual(d2.prev_hash, d1.hash)
        self.assertNotEqual(d1.hash, d2.hash)

    def test_deterministic_fixture(self):
        self.assertEqual(synthetic_candles(seed=7), synthetic_candles(seed=7))
        self.assertNotEqual(synthetic_candles(seed=7), synthetic_candles(seed=8))


class TestRuleBrainAndLedger(unittest.TestCase):
    def test_full_replay_report(self):
        session = ReplaySession(synthetic_candles())
        report = RuleBrain().run(session)
        self.assertTrue(session.finished)
        self.assertGreater(report["decisions"], 5)
        self.assertIn("buy_and_hold_return_pct", report)
        json.dumps(report)  # must be serialisable for MCP/CLI output

    def test_ledger_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(os.path.join(tmp, "ledger.json"))
            report = RuleBrain().run(ReplaySession(synthetic_candles()))
            ledger.record(report, "test")
            self.assertEqual(ledger.summary()["sessions_recorded"], 1)
            self.assertIsInstance(ledger.lessons(), list)


class TestMCP(unittest.TestCase):
    def test_tool_flow(self):
        mcp = ReplayMCP()
        init = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init["result"]["serverInfo"]["name"], "replayminion")
        tools = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(len(tools["result"]["tools"]), 4)
        start = mcp.call_tool("replay_start", {"seed": 42})
        sid = start["session_id"]
        out = mcp.call_tool("replay_decide", {
            "session_id": sid, "action": "BUY", "size_pct": 40,
            "reason": "mcp test"})
        self.assertEqual(out["decision"]["action"], "BUY")
        report = mcp.call_tool("replay_report", {"session_id": sid})
        self.assertEqual(report["decisions"], 1)

    def test_unknown_session_is_error_not_crash(self):
        mcp = ReplayMCP()
        resp = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "replay_state",
                                      "arguments": {"session_id": "nope"}}})
        self.assertTrue(resp["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
