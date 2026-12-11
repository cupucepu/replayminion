"""ReplayMinion CLI.

  replayminion demo                  offline baseline replay (no keys, labelled)
  replayminion replay --brain agent  real model run via OpenMinion SDK
  replayminion replay --brain agent --step-size 12 --max-decisions 8
                                     short demo-video run (8 decisions)
  replayminion lessons               show durable memory from past sessions
  replayminion mcp                   serve the replay lab over MCP (stdio)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .brains import OpenMinionBrain, RuleBrain
from .engine import ReplaySession, load_candles_csv, synthetic_candles
from .ledger import Ledger
from .mcp_server import ReplayMCP


def _session(args) -> ReplaySession:
    if args.csv:
        with open(args.csv, encoding="utf-8") as fh:
            candles = load_candles_csv(fh.read())
        symbol = os.path.basename(args.csv)
    else:
        candles = synthetic_candles(n=args.candles, seed=args.seed)
        symbol = f"SYNTH/USD seed={args.seed}"
    return ReplaySession(candles, symbol=symbol, step_size=args.step_size)


def _print_report(report: dict, brain: str) -> None:
    print(f"\n=== ReplayMinion report · brain: {brain} ===")
    print(f"market {report['symbol']} · {report['candles']} candles · "
          f"{report['decisions']} decisions · {report['trades']} trades")
    print(f"final equity {report['final_equity']}  return {report['return_pct']}%  "
          f"max drawdown {report['max_drawdown_pct']}%")
    print(f"buy-and-hold {report['buy_and_hold_equity']}  "
          f"return {report['buy_and_hold_return_pct']}%")
    for d in report["decision_log"]:
        print(f"  {d['ts']} {d['action']:4} {d['size_pct']:5.0f}% @ {d['price']:.2f} "
              f"[{d['hash']}] {d['reason']}")
    if report["mistakes"]:
        print("mistakes the future punished (saved to memory):")
        for m in report["mistakes"]:
            print(f"  - {m['lesson']}")
    print("note: simulated replay for agent training/audit. No real orders, "
          "no profit promise.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="replayminion")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for name in ("demo", "replay"):
        p = sub.add_parser(name)
        p.add_argument("--brain", choices=["rule", "agent"],
                       default="rule" if name == "demo" else "agent")
        p.add_argument("--seed", type=int, default=42)
        p.add_argument("--candles", type=int, default=120)
        p.add_argument("--csv", help="OHLCV csv with ts,open,high,low,close,volume")
        p.add_argument("--out", help="write full JSON report to this path")
        p.add_argument("--no-memory", action="store_true",
                       help="do not record lessons to the durable ledger")
        p.add_argument("--step-size", type=int, default=6,
                       help="candles revealed between decisions (default 6; "
                            "12 gives an 8-decision run on the 120-candle "
                            "fixture, sized for the 1-5 min demo video)")
        p.add_argument("--max-decisions", type=int, default=16,
                       help="cap on agent decision turns (default 16)")

    sub.add_parser("lessons")
    sub.add_parser("mcp")
    args = parser.parse_args(argv)
    ledger = Ledger()

    if args.cmd == "lessons":
        print(json.dumps(ledger.summary(), indent=2))
        return 0
    if args.cmd == "mcp":
        ReplayMCP().serve()
        return 0

    session = _session(args)
    if args.brain == "agent":
        brain = OpenMinionBrain(ledger=ledger,
                                max_decisions=args.max_decisions)
    else:
        brain = RuleBrain()
    report = brain.run(session)
    _print_report(report, brain.name)
    if not args.no_memory:
        entry = ledger.record(report, brain.name)
        print(f"memory: session recorded, {len(entry['lessons'])} lesson(s) "
              f"carried to the next session ({ledger.path})")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
