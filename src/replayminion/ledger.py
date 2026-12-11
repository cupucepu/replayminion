"""Durable cross-session memory: lessons from past replays.

Plain JSON on disk (inspectable, diffable). The OpenMinion agent receives
these lessons in its instructions at the start of the next session, so it has
to face its own recorded mistakes before deciding again.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone


class Ledger:
    def __init__(self, path: str = ".replayminion/ledger.json"):
        self.path = path

    def _load(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def record(self, report: dict, brain: str) -> dict:
        entry = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "brain": brain,
            "symbol": report["symbol"],
            "return_pct": report["return_pct"],
            "buy_and_hold_return_pct": report["buy_and_hold_return_pct"],
            "max_drawdown_pct": report["max_drawdown_pct"],
            "lessons": [m["lesson"] for m in report["mistakes"]],
        }
        entries = self._load()
        entries.append(entry)
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(entries, fh, indent=2)
        return entry

    def lessons(self, limit: int = 5) -> list[str]:
        out: list[str] = []
        for entry in reversed(self._load()):
            out.extend(entry.get("lessons", []))
            if len(out) >= limit:
                break
        return out[:limit]

    def summary(self) -> dict:
        entries = self._load()
        return {"sessions_recorded": len(entries),
                "recent_lessons": self.lessons()}
