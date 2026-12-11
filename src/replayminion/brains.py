"""Two brains, honestly labelled.

- RuleBrain: deterministic offline baseline. NOT a model. Exists so anyone can
  reproduce the full workflow with zero keys, and so model runs have a fair
  baseline to beat on the identical market.
- OpenMinionBrain: the real agent. OpenMinion 0.1 SDK is the runtime; the
  model only ever sees market state through the lookahead-proof
  get_market_state tool (the turn prompt carries no market data, and
  place_decision refuses to commit until the state tool was called that
  turn), must answer with a typed Decision, and publishing a report sits
  behind an approval gate.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from .engine import ReplaySession
from .ledger import Ledger


class RuleBrain:
    name = "rule-baseline (deterministic, not a model)"

    def run(self, session: ReplaySession) -> dict:
        while not session.finished:
            s = session.market_state()
            price, sma10, sma30, rsi = (s["last_close"], s["sma_10"],
                                        s["sma_30"], s["rsi_14"])
            holding = s["position_qty"] > 0
            if not holding and sma10 and sma30 and price > sma30 and (rsi or 50) < 72:
                session.decide("BUY", 60,
                               f"price {price} above SMA30 {sma30}, RSI {rsi} not extreme")
            elif holding and sma10 and price < sma10:
                session.decide("SELL", 100,
                               f"price {price} lost SMA10 {sma10}, exit")
            else:
                session.decide("HOLD", 0, "no edge under rule set")
        return session.report()


try:
    from pydantic import BaseModel

    class TypedDecision(BaseModel):
        """Typed model output. Must be a pydantic BaseModel: OpenMinion
        0.1.26 coerces BaseModel subclasses from JSON, but calls any other
        class as output_type(text) with a single positional argument, so a
        plain dataclass can never validate (see BUILDING_BLOCKS_TESTED F9).
        """

        action: str        # BUY | SELL | HOLD
        size_pct: float    # 0-100
        reason: str

except ModuleNotFoundError:  # offline stdlib-only path never uses it
    @dataclass
    class TypedDecision:  # type: ignore[no-redef]
        action: str
        size_pct: float
        reason: str


class OpenMinionBrain:
    """Real model-backed run through the OpenMinion 0.1 Python SDK.

    Provider/model come from the OpenMinion config (.openminion/agents.json,
    created by `openminion setup --provider ...` or `openminion config init`)
    and keys from environment variables only. Cortensor Portal is a first-class
    preset: `openminion setup --provider cortensor-portal --model oss-20b`.
    """

    name = "openminion-agent"

    def __init__(self, ledger: Ledger | None = None, max_decisions: int = 16,
                 approve_publish: bool = False):
        self.ledger = ledger or Ledger()
        self.max_decisions = max_decisions
        self.approve_publish = approve_publish
        self.published_report: dict | None = None

    def run(self, session: ReplaySession) -> dict:
        from openminion import Agent, tool  # imported lazily: offline mode needs no SDK

        lessons = self.ledger.lessons()
        lesson_block = (
            "\nLessons from your own past replays (do not repeat these):\n- "
            + "\n- ".join(lessons)) if lessons else ""

        turn_gate = {"open": True, "state_seen": False}

        @tool(min_scope="READ_ONLY", idempotent=True)
        def get_market_state() -> dict:
            """Current replay market state. Only past candles exist here;
            future candles are structurally unavailable."""
            turn_gate["state_seen"] = True
            return session.market_state()

        @tool(min_scope="READ_ONLY", idempotent=True)
        def recall_lessons() -> dict:
            """Lessons recorded from previous replay sessions."""
            return self.ledger.summary()

        @tool(min_scope="WRITE_SAFE", idempotent=False)
        def place_decision(action: str, size_pct: float, reason: str) -> dict:
            """Commit a BUY/SELL/HOLD decision at the current close. Call
            get_market_state first in the same turn. Returns a receipt only
            (decision + hash); the next candles are revealed after the
            decision is hash-logged and are visible next turn, never in
            this tool result. Exactly one decision per turn."""
            if not turn_gate["open"]:
                return {"error": "decision already committed this turn; "
                                 "reply with the JSON decision only"}
            if not turn_gate["state_seen"]:
                return {"error": "call get_market_state first this turn; "
                                 "decisions must be based on tool-visible state"}
            turn_gate["open"] = False
            return session.decide(action, size_pct, reason)

        @tool(min_scope="WRITE_SAFE", dangerous=True, idempotent=False)
        def publish_report(headline: str) -> dict:
            """Publish the final replay report. Dangerous: requires human
            approval through the approval callback."""
            self.published_report = {"headline": headline,
                                     "report": session.report()}
            return {"published": True, "headline": headline}

        agent = Agent(
            instructions=(
                "You are ReplayMinion, an agent being trained and audited in a "
                "lookahead-proof market replay. You cannot see future candles; "
                "do not pretend to. At each step: call get_market_state, then "
                "call place_decision exactly once with BUY, SELL or HOLD, a "
                "size_pct between 0 and 100, and an honest one-sentence reason "
                "based only on the state you saw. Protect capital: prefer HOLD "
                "over a low-conviction trade. After the tool call, reply with "
                "ONLY a JSON object like {\"action\": \"HOLD\", \"size_pct\": 0, "
                "\"reason\": \"...\"} repeating the same decision, no prose."
                + lesson_block
            ),
            tools=[get_market_state, recall_lessons, place_decision, publish_report],
            output_type=TypedDecision,
        )

        approval_log: list[dict] = []

        def approval_callback(tool_name: str, args: dict,
                              approval_id: str) -> bool:
            # OpenMinion 0.1.26 contract: (tool_name, args, approval_id) -> bool.
            # Simulated in-lab writes (place_decision) are allowed; the
            # dangerous publish tool stays behind the human gate.
            allowed = (tool_name != "publish_report") or self.approve_publish
            approval_log.append({"tool": tool_name, "allowed": allowed})
            return allowed

        steps = 0
        validation_failures = 0
        validation_failures_after_tool_commit = 0
        fallback_decisions = 0
        result = None
        while not session.finished and steps < self.max_decisions:
            before = len(session.decisions)
            turn_gate["open"] = True
            turn_gate["state_seen"] = False
            try:
                # No market data in the prompt: the model sees state only
                # through the get_market_state tool.
                result = agent.run(
                    "Decide now. First call get_market_state, then call "
                    "place_decision exactly once based only on that state.",
                    approval_callback=approval_callback,
                )
            except Exception as exc:
                # e.g. AgentOutputValidationError when the model reply cannot
                # be coerced to TypedDecision. Counted and surfaced in the
                # report, never silently swallowed. If the decision was
                # already committed via tool, it stands; no double decision.
                validation_failures += 1
                if len(session.decisions) > before:
                    # Decision already committed via tool; the SDK then failed
                    # to coerce its own synthesised final text to TypedDecision
                    # (BUILDING_BLOCKS_TESTED F10). Counted separately so the
                    # headline number is not mistaken for lost decisions.
                    validation_failures_after_tool_commit += 1
                elif not session.finished:
                    fallback_decisions += 1
                    session.decide("HOLD", 0,
                                   f"model output failed validation "
                                   f"({type(exc).__name__}) [fallback]")
                steps += 1
                continue
            steps += 1
            if len(session.decisions) == before:
                # Model answered without committing via the tool: fall back to
                # its typed output if present, else HOLD. Recorded honestly.
                out = result.output
                if isinstance(out, TypedDecision):
                    session.decide(out.action, out.size_pct,
                                   out.reason + " [typed output, no tool call]")
                else:
                    fallback_decisions += 1
                    session.decide("HOLD", 0,
                                   "model produced no committable decision [fallback]")
        # Final turn: the agent may train alone, but publishing stays gated.
        # Ask it to publish so the approval gate is exercised on every run;
        # with approve_publish=False the callback denies and nothing publishes.
        turn_gate["open"] = False
        try:
            agent.run(
                "The replay is finished. Call publish_report with a one-line "
                "headline summarising the result, then reply with ONLY a JSON "
                "object {\"action\": \"HOLD\", \"size_pct\": 0, \"reason\": "
                "\"replay finished\"}.",
                approval_callback=approval_callback,
            )
        except Exception:
            pass  # gate outcome is in approval_log either way
        report = session.report()
        report["model_output_validation_failures"] = validation_failures
        report["validation_failures_after_tool_commit"] = (
            validation_failures_after_tool_commit)
        report["fallback_decisions"] = fallback_decisions
        report["approval_log"] = approval_log
        report["publish_approved"] = self.approve_publish
        report["published"] = self.published_report is not None
        report["openminion_session_id"] = getattr(result, "session_id", None)
        report["provider_config"] = os.environ.get(
            "REPLAYMINION_PROVIDER_NOTE",
            "see .openminion/agents.json (created by openminion setup)")
        return report
