# ReplayMinion

> A lookahead-proof market replay lab for agents — built for Cortensor
> Hackathon #5 on the OpenMinion 0.1 Python SDK.

Every trading agent has the same original sin: **lookahead bias**. It "decides"
while quietly already knowing the future — leaked into the prompt, baked into
indicators computed over the whole series, or smuggled into evaluation. The
backtest becomes theatre: tidy, convincing, false.

ReplayMinion is not a trading bot. It is the training ground that keeps one
honest:

- The agent only ever sees the market through **deterministic tools** that
  structurally return candles `≤ t`. Future candles do not exist in the prompt
  (the turn prompt carries no market data at all) or the tool surface —
  lookahead is prevented by architecture, not by asking the model nicely.
  `place_decision` refuses to commit until `get_market_state` was called that
  turn, and returns a receipt only (decision + hash), never the post-reveal
  state, so the next chunk cannot leak back into the deciding turn.
- Every decision (`BUY`/`SELL`/`HOLD`, size, one-sentence reason) is committed
  and **hash-chained into a log before** the next candles are revealed. The
  record cannot be quietly rewritten afterwards.
- After the replay, decisions the revealed future punished are audited into
  **durable memory**. Next session, the agent reads its own recorded mistakes
  before it is allowed to decide again.
- Publishing a report is a `dangerous=True` tool behind a **human approval
  gate**. The agent may train alone; it may not publish alone.
- The same lab is exposed as an **MCP server**, so other builders can benchmark
  any inference provider/model — including Cortensor Portal — on the identical
  deterministic market, fairly.

Simulated replay only: no real orders, no profit promise.

**Demo video (real model-backed run, 2:08):** https://youtu.be/LuNVmZftL_A

## Quickstart (offline, zero keys)

Requirements: Python 3.11+. The offline demo and tests use only the standard
library.

```bash
git clone <this-repo> && cd replayminion
PYTHONPATH=src python3 -m replayminion.cli demo
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m replayminion.cli lessons   # durable memory so far
```

`demo` runs the deterministic rule baseline (clearly labelled — it is **not** a
model) on the seeded fixture market, so anyone can reproduce the full workflow
with no API key. Bring your own market with `--csv examples/sample_candles.csv`
(columns: `ts,open,high,low,close,volume`).

## Real model-backed run (OpenMinion SDK)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # pins openminion==0.1.26 as tested
cp .env.example .env                     # fill in YOUR key; never commit .env

# Cortensor Portal (encouraged path, if you have access):
openminion setup --provider cortensor-portal --model oss-20b --no-chat
# ...or any other OpenMinion provider with your own key, e.g. Gemini
# (free tier via Google AI Studio; this is the path our recorded
# real-model run used — see examples/real-run-gemini.md):
export GEMINI_API_KEY=<your-key>
openminion setup --provider gemini --model gemini-3.1-flash-lite --no-chat

PYTHONPATH=src python -m replayminion.cli replay --brain agent
# Short demo-video run (8 decisions on the same fixture):
PYTHONPATH=src python -m replayminion.cli replay --brain agent \
    --step-size 12 --max-decisions 8
```

The model decides at each step through OpenMinion tools
(`get_market_state`, `recall_lessons`, `place_decision`, `publish_report`)
with a typed `TypedDecision` output. A decision committed via the
`place_decision` tool stands even if the SDK's synthesized final text then
fails typed-output coercion (findings F10); those failures are counted
separately (`validation_failures_after_tool_commit`). Only a step with no
tool commit at all falls back to `HOLD`, labelled as a fallback in the log
and counted (`fallback_decisions`) — never silently swallowed.

> Honesty note: the credential-free `echo` provider also runs this path
> end-to-end, but echo does not call tools or produce typed decisions, so every
> step lands in the labelled fallback. Echo is a wiring test, **not** a demo
> run. The hackathon demo uses a real model.

## MCP server (builder tooling)

```bash
PYTHONPATH=src python3 -m replayminion.cli mcp   # stdio JSON-RPC
```

Tools: `replay_start`, `replay_state`, `replay_decide`, `replay_report`.
Any MCP client can run an agent through the same lookahead-proof market.

## How OpenMinion is used

| Building block | How ReplayMinion uses it |
|---|---|
| Agent execution | One `Agent.run()` turn per decision point, bounded (`max_decisions`) |
| Tools | `@tool` market/state/decision tools; `READ_ONLY` vs `WRITE_SAFE` scopes; the model never touches raw candle data |
| Typed output | `output_type=TypedDecision` — decisions are machine-scorable, not prose |
| Permissions / approval | `publish_report` is `dangerous=True`, gated by `approval_callback` (default deny) |
| Sessions | OpenMinion session id recorded in the report when the SDK returns one (null on runs where every turn ends in a validation error — see findings F10) |
| Memory | Durable lesson ledger across sessions, injected into instructions + `recall_lessons` tool |
| Providers / models | Pluggable via OpenMinion config; Cortensor Portal preset (`oss-20b`) is first-class, other providers supported |
| Diagnostics | Validation failures counted and surfaced; see findings notes |

Model path: configurable through OpenMinion. A real model-backed run is
recorded in [examples/real-run-gemini.md](examples/real-run-gemini.md)
(Gemini `gemini-3.1-flash-lite` free tier: 15 decisions, 14 committed via
tool, publish denied by the approval gate, +7.68% simulated vs +0.28%
buy-and-hold on the seeded fixture). A shorter 8-decision demo run sized
for the 1–5 minute video is recorded in
[examples/demo-run-gemini.md](examples/demo-run-gemini.md) (8/8 decisions
committed via tool, 0 fallbacks, publish denied, +0.81% vs +0.28%
buy-and-hold, 2m40s wall time). The exact run shown as a labelled
timelapse in the demo video is recorded separately in
[examples/video-run-gemini.md](examples/video-run-gemini.md) (8/8 committed,
0 fallbacks, publish denied, +2.28% vs +0.28% buy-and-hold, 196.4s wall
time; raw log alongside it). Portal access was not available during
development; Portal is a one-command switch (`openminion setup --provider
cortensor-portal --model oss-20b`) and the side-by-side comparison is the
next recorded run we want.

## Architecture

```
fixture/CSV candles ──► ReplaySession (visible ≤ t only)
                              │  ▲
              market_state    │  │ place_decision (hash-logged, then reveal)
                              ▼  │
                        OpenMinion Agent ──► typed TypedDecision
                              │
              publish_report (dangerous, approval-gated)
                              ▼
        report: return vs buy-and-hold · drawdown · decision log · mistakes
                              ▼
              durable lesson ledger ──► next session's instructions
MCP server ──► same ReplaySession for external agents/builders
```

## Building blocks tested & what we learned

- [BUILDING_BLOCKS_TESTED.md](BUILDING_BLOCKS_TESTED.md) — what we used, what
  worked, what broke, with reproduction steps (OpenMinion 0.1.26, Python 3.12).
- [WHAT_WE_LEARNED.md](WHAT_WE_LEARNED.md) — actionable feedback for
  OpenMinion/Cortensor.

## Limitations

- Fixture market is synthetic by design (deterministic, fair across providers);
  real-market CSVs work but data quality is the caller's problem.
- Each decision point is one agent turn, but a turn can mean several model
  calls (tool loop, memory extraction, retries — our recorded 15-decision run
  took ~130 requests). Long replays cost real inference and quota; decision
  points are capped by default.
- Echo provider cannot exercise tool calling or typed output (see findings).
- No live trading, ever. This is a training/audit lab.

## License

MIT
