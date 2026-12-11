# Recorded short demo run — Gemini via OpenMinion (8 decisions)

Date: 12 Dec 2026 (WITA). This is the demo-video-sized real model-backed
run: same seeded fixture market as the 15-decision run in
[real-run-gemini.md](real-run-gemini.md), but `--step-size 12
--max-decisions 8` so the whole run fits the 1–5 minute video limit.
Full machine-readable report: [demo-run-gemini.json](demo-run-gemini.json)
(no credentials in either file).

## Setup (reproduce with your own key)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # openminion==0.1.26
export GEMINI_API_KEY=<your-key>         # Google AI Studio free tier
openminion setup --provider gemini --model gemini-3.1-flash-lite --no-chat
PYTHONPATH=src python -m replayminion.cli replay --brain agent \
    --step-size 12 --max-decisions 8 --out examples/demo-run-gemini.json
```

As with the longer run, our recording reached the same Gemini model through
OpenMinion's `custom-openai-compatible` provider pointed at a local proxy,
because our key lives in a credential vault and is never placed in
env/files. Judges should use the native `gemini` preset above.

## Result (seeded fixture market, seed=42, 120 candles, step 12)

- 8 decisions, 5 trades, final equity 10081.05, **return +0.81%** vs
  buy-and-hold +0.28%, max drawdown 2.15%. Simulated replay only; not a
  profit claim.
- **8 of 8 decisions committed by the model through the `place_decision`
  tool** with its own one-sentence reasons; `fallback_decisions = 0`.
  The turn prompt carries no market data, so every decision was based on
  state fetched via `get_market_state` that turn (enforced: the tool
  refuses to commit before the state call), and `place_decision` returned
  a receipt only — no post-reveal state leaked into the deciding turn.
- Hash-chained decision log intact.
- Approval gate exercised: `publish_report` requested on the final turn and
  **denied** (`published: false`); the approval log is exactly 8 allowed
  `place_decision` calls + 1 denied publish.
- 3 mistakes audited into durable memory as lessons for the next session.
- Wall time 2m40s for the full run — inside the 1–5 minute demo-video
  limit even before any labelled timelapse.
- `openminion_session_id` was returned and recorded on this run.

## Honest caveats

- `model_output_validation_failures = 4`, all 4 counted in
  `validation_failures_after_tool_commit`: on those turns the SDK's
  synthesised final text failed typed-output coercion *after* the tool
  decision had committed (F10). No decision was lost and there were no
  fallbacks, but the typed-output contract is still not honoured
  end-to-end by SDK 0.1.26 in this configuration.
- One earlier attempt at this run produced 8/8 fallbacks because the
  lowercase `no_proxy` variable still contained a bracketed IPv6 entry
  that broke httpx transport (F7) — both `NO_PROXY` and `no_proxy` must
  be clean. That attempt was discarded, not presented as a model run.
