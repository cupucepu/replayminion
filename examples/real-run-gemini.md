# Recorded real-model run — Gemini via OpenMinion

Date: 12 Dec 2026 (WITA). This is a real model-backed run, not the offline
rule baseline and not the echo wiring test. Full machine-readable report:
[real-run-gemini.json](real-run-gemini.json) (no credentials in either file).

## Setup (reproduce with your own key)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # openminion==0.1.26
export GEMINI_API_KEY=<your-key>         # Google AI Studio free tier
openminion setup --provider gemini --model gemini-3.1-flash-lite --no-chat
PYTHONPATH=src python -m replayminion.cli replay --brain agent \
    --out examples/real-run-gemini.json
```

Our recorded run reached the same Gemini model through OpenMinion's
`custom-openai-compatible` provider pointed at a local proxy, because our key
lives in a credential vault and is never placed in env/files. The model,
tools, typed output and approval gate exercised are identical; judges should
use the native `gemini` preset above with their own key.

## Result (seeded fixture market, seed=42, 120 candles)

- 15 decisions, 6 trades, final equity 10768.25, **return +7.68%** vs
  buy-and-hold +0.28%, max drawdown 1.61%. Simulated replay only; this is a
  training/audit lab, not a profit claim.
- 14 of 15 decisions were committed by the model through the
  `place_decision` tool with its own one-sentence reasons (RSI/SMA based,
  see JSON log). 1 decision is a labelled `[fallback]` HOLD.
- Hash-chained decision log intact (each `prev_hash` links to the previous
  `hash`).
- Approval gate exercised: `publish_report` was requested on the final turn
  and **denied** by the approval callback (`published: false` in the JSON).
  The agent trained alone; it did not publish alone.
- 2 mistakes were audited into durable memory as lessons for the next
  session.
- Wall time roughly 11 minutes for 15 decision turns (~130 provider
  requests including OpenMinion's internal loop/memory calls). Free-tier
  quota was not exhausted and no 429 was observed.

## Artefact note (added after an independent review)

This 15-decision artefact predates two report fields the code now emits —
`validation_failures_after_tool_commit` and `fallback_decisions` — so they
are absent from `real-run-gemini.json`. Their values for this run are
derivable from the log above and are not back-filled into the JSON:
`fallback_decisions = 1` (the one labelled `[fallback]` HOLD) and
`validation_failures_after_tool_commit = 14` (typed-output coercion failed
on all 15 turns, `model_output_validation_failures = 15`; on 14 of them the
decision had already committed via tool before the failure, and the
remaining turn is the fallback). A shorter 8-decision demo run recorded with the current code,
including both fields, is in [demo-run-gemini.md](demo-run-gemini.md).

## Honest caveats

- `model_output_validation_failures` is 15: on every turn OpenMinion's brain
  loop synthesised its own final text instead of returning the model's JSON,
  so typed-output coercion failed *after* the tool decision had already
  committed (except the 1 fallback turn). Decisions were not lost, but the
  typed-output contract is not honoured end-to-end by SDK 0.1.26 in this
  configuration. See BUILDING_BLOCKS_TESTED.md F8–F10 for repro and the
  approval-callback / dataclass traps found on the way.
- One earlier run the same day produced 15/15 fallbacks because a bracketed
  IPv6 entry in `NO_PROXY` broke OpenMinion's httpx transport before any
  request left the machine (F7). That run is not presented as a model run.
