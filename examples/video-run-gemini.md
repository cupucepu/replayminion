# Recorded run shown in the demo video — Gemini via OpenMinion (8 decisions)

Date: 12 Dec 2026 (WITA). This is the exact real model-backed run shown
(as a labelled timelapse) in the Hackathon #5 demo video. The video's
"timelapse — full run in repo" label points here: full machine-readable
report in [video-run-gemini.json](video-run-gemini.json) and the raw
timestamped console log in [video-run-gemini.log](video-run-gemini.log)
(no credentials or personal paths in either file).

This is a third, separate recording — not the earlier 8-decision
[demo-run-gemini.md](demo-run-gemini.md) (+0.81%) and not the 15-decision
[real-run-gemini.md](real-run-gemini.md) (+7.68%). Same seeded fixture
market (seed=42, 120 candles) and same command as the demo run; the model
simply decided differently this time.

## Setup (reproduce with your own key)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # openminion==0.1.26
export GEMINI_API_KEY=<redacted>
openminion setup --provider gemini --model gemini-3.1-flash-lite --no-chat
PYTHONPATH=src python -m replayminion.cli replay --brain agent \
    --step-size 12 --max-decisions 8 --out examples/video-run-gemini.json
```

As with the other recorded runs, our recording reached the same Gemini
`gemini-3.1-flash-lite` model through OpenMinion's
`custom-openai-compatible` provider pointed at a local proxy, because our
key lives in a credential vault and is never placed in env/files. Judges
should use the native `gemini` preset above.

## Result (seeded fixture market, seed=42, 120 candles, step 12)

- 8 decisions, 3 trades, final equity 10228.49, **return +2.28%** vs
  buy-and-hold +0.28%, max drawdown 1.93%. Simulated replay only; not a
  profit claim.
- **8 of 8 decisions committed by the model through the `place_decision`
  tool** with its own one-sentence reasons; `fallback_decisions = 0`.
- Hash-chained decision log intact.
- Approval gate exercised: `publish_report` requested on the final turn and
  **denied** (`published: false`); the approval log is exactly 8 allowed
  `place_decision` calls + 1 denied publish.
- 2 mistakes audited into durable memory as lessons for the next session.
- Wall time 196.4s for the full run (see the timestamped log). The demo
  video shows this run as a **labelled timelapse**, not in real time.
- `openminion_session_id` was returned and recorded on this run.

## Honest caveats

- `model_output_validation_failures = 4`, all 4 counted in
  `validation_failures_after_tool_commit`: on those turns the SDK's
  synthesised final text failed typed-output coercion *after* the tool
  decision had committed (F10). No decision was lost and there were no
  fallbacks, but the typed-output contract is still not honoured
  end-to-end by SDK 0.1.26 in this configuration.
- Two earlier takes of this recording produced 8/8 fallbacks
  (`ProviderError`: the dummy `OPENAI_COMPATIBLE_API_KEY` env var for the
  local vault proxy was missing). Those takes were discarded and are not
  presented as model runs.
