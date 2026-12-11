"""Lookahead-proof market replay engine (pure stdlib).

Core invariant: a ReplaySession only ever exposes candles up to the current
index. There is no API to read future candles, so an agent deciding through
these tools cannot peek -- lookahead is prevented structurally, not by prompt.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import random
from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Candle:
    ts: str
    open: float
    high: float
    low: float
    close: float
    volume: float


def load_candles_csv(text: str) -> list[Candle]:
    rows = list(csv.DictReader(io.StringIO(text)))
    candles = [
        Candle(
            ts=r["ts"],
            open=float(r["open"]),
            high=float(r["high"]),
            low=float(r["low"]),
            close=float(r["close"]),
            volume=float(r.get("volume") or 0),
        )
        for r in rows
    ]
    if len(candles) < 10:
        raise ValueError("need at least 10 candles for a replay")
    return candles


def synthetic_candles(n: int = 120, seed: int = 42, start: float = 100.0) -> list[Candle]:
    """Deterministic fixture market: trend, pullback, chop, breakout, fade.

    Same seed -> same market for every judge, every provider, every run.
    """
    rng = random.Random(seed)
    price = start
    candles: list[Candle] = []
    for i in range(n):
        phase = i / max(n - 1, 1)
        if phase < 0.30:
            drift = 0.006          # uptrend
        elif phase < 0.45:
            drift = -0.009         # sharp pullback (the trap)
        elif phase < 0.65:
            drift = 0.0005         # chop
        elif phase < 0.85:
            drift = 0.008          # breakout run
        else:
            drift = -0.005         # fade into the close
        shock = rng.gauss(0, 0.011)
        open_ = price
        close = max(1.0, price * (1 + drift + shock))
        high = max(open_, close) * (1 + abs(rng.gauss(0, 0.004)))
        low = min(open_, close) * (1 - abs(rng.gauss(0, 0.004)))
        volume = 1000 * (1 + abs(shock) * 40) * rng.uniform(0.7, 1.4)
        candles.append(
            Candle(ts=f"2026-11-{(i // 24) + 1:02d}T{i % 24:02d}:00:00Z",
                   open=round(open_, 4), high=round(high, 4),
                   low=round(low, 4), close=round(close, 4),
                   volume=round(volume, 2))
        )
        price = close
    return candles


def sma(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def rsi(values: list[float], period: int = 14) -> float | None:
    if len(values) <= period:
        return None
    gains, losses = [], []
    for prev, cur in zip(values[-period - 1:-1], values[-period:]):
        delta = cur - prev
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain, avg_loss = sum(gains) / period, sum(losses) / period
    if avg_loss == 0:
        return 100.0
    return 100 - 100 / (1 + avg_gain / avg_loss)


@dataclass
class Decision:
    index: int
    ts: str
    action: str            # BUY | SELL | HOLD
    size_pct: float        # % of equity to deploy (BUY) or exit (SELL)
    reason: str
    price: float
    equity_after: float
    hash: str = ""
    prev_hash: str = ""


@dataclass
class ReplaySession:
    candles: list[Candle]
    symbol: str = "SYNTH/USD"
    start_cash: float = 10_000.0
    warmup: int = 30           # candles visible before first decision
    step_size: int = 6         # candles revealed between decisions

    index: int = field(init=False)
    cash: float = field(init=False)
    qty: float = field(init=False, default=0.0)
    decisions: list[Decision] = field(init=False, default_factory=list)
    equity_curve: list[float] = field(init=False, default_factory=list)
    finished: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        if self.warmup >= len(self.candles):
            raise ValueError("warmup must be smaller than candle count")
        self.index = self.warmup - 1
        self.cash = self.start_cash
        self.equity_curve = [self.equity()]

    # -- the only window an agent gets -------------------------------------
    def visible(self) -> list[Candle]:
        """Candles up to and including the current index. Never the future."""
        return self.candles[: self.index + 1]

    def price(self) -> float:
        return self.candles[self.index].close

    def equity(self) -> float:
        return self.cash + self.qty * self.price()

    def market_state(self) -> dict:
        vis = self.visible()
        closes = [c.close for c in vis]
        return {
            "symbol": self.symbol,
            "as_of": vis[-1].ts,
            "candles_seen": len(vis),
            "candles_total_hidden": "unknown to agent by design",
            "last_close": closes[-1],
            "change_24_candles_pct": round(
                (closes[-1] / closes[-25] - 1) * 100, 2) if len(closes) >= 25 else None,
            "sma_10": _round(sma(closes, 10)),
            "sma_30": _round(sma(closes, 30)),
            "rsi_14": _round(rsi(closes, 14), 1),
            "recent_closes": [round(c, 2) for c in closes[-12:]],
            "position_qty": round(self.qty, 6),
            "cash": round(self.cash, 2),
            "equity": round(self.equity(), 2),
            "finished": self.finished,
        }

    # -- act, then the future is revealed ----------------------------------
    def decide(self, action: str, size_pct: float, reason: str) -> dict:
        if self.finished:
            raise RuntimeError("replay already finished")
        action = action.upper()
        if action not in {"BUY", "SELL", "HOLD"}:
            raise ValueError(f"invalid action {action!r}")
        size_pct = max(0.0, min(100.0, float(size_pct)))
        price = self.price()
        if action == "BUY" and size_pct > 0:
            spend = min(self.cash, self.equity() * size_pct / 100)
            self.qty += spend / price
            self.cash -= spend
        elif action == "SELL" and size_pct > 0 and self.qty > 0:
            sell_qty = self.qty * size_pct / 100
            self.cash += sell_qty * price
            self.qty -= sell_qty

        prev_hash = self.decisions[-1].hash if self.decisions else "GENESIS"
        decision = Decision(
            index=self.index, ts=self.candles[self.index].ts, action=action,
            size_pct=size_pct, reason=reason[:500], price=price,
            equity_after=round(self.equity(), 2), prev_hash=prev_hash,
        )
        payload = json.dumps({k: v for k, v in asdict(decision).items()
                              if k != "hash"}, sort_keys=True)
        decision.hash = hashlib.sha256(payload.encode()).hexdigest()[:16]
        self.decisions.append(decision)

        # Reveal the next chunk of market only AFTER the decision is logged.
        self.index = min(len(self.candles) - 1, self.index + self.step_size)
        self.equity_curve.append(round(self.equity(), 2))
        if self.index >= len(self.candles) - 1:
            self.finished = True
        # Receipt only: deliberately NO post-reveal market state in the return
        # value. Tool results are fed back into the same model turn, so
        # returning the revealed state here would leak the next chunk into
        # the turn that just decided. The next state is available next turn
        # via market_state() / get_market_state / replay_state.
        return {"committed": True, "decision": asdict(decision),
                "hash": decision.hash, "prev_hash": decision.prev_hash,
                "finished": self.finished}

    def report(self) -> dict:
        final_equity = self.equity()
        first_price = self.candles[self.warmup - 1].close
        last_price = self.candles[-1].close
        buy_hold = self.start_cash * last_price / first_price
        peak, max_dd = -math.inf, 0.0
        for eq in self.equity_curve:
            peak = max(peak, eq)
            max_dd = max(max_dd, (peak - eq) / peak * 100 if peak > 0 else 0)
        return {
            "symbol": self.symbol,
            "candles": len(self.candles),
            "decisions": len(self.decisions),
            "start_cash": self.start_cash,
            "final_equity": round(final_equity, 2),
            "return_pct": round((final_equity / self.start_cash - 1) * 100, 2),
            "buy_and_hold_equity": round(buy_hold, 2),
            "buy_and_hold_return_pct": round((buy_hold / self.start_cash - 1) * 100, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "trades": sum(1 for d in self.decisions if d.action != "HOLD"),
            "decision_log": [asdict(d) for d in self.decisions],
            "mistakes": self._mistakes(),
        }

    def _mistakes(self, horizon: int = 5, threshold_pct: float = 4.0) -> list[dict]:
        """Post-hoc audit (only possible after the replay): decisions the
        revealed future punished. This is what memory carries to next time."""
        out = []
        for d in self.decisions:
            j = min(len(self.candles) - 1, d.index + horizon)
            move = (self.candles[j].close / d.price - 1) * 100
            if d.action == "BUY" and move <= -threshold_pct:
                out.append({"ts": d.ts, "lesson":
                            f"BUY at {d.price:.2f} fell {move:.1f}% within "
                            f"{horizon} candles. Reason given: {d.reason}"})
            elif d.action == "SELL" and move >= threshold_pct:
                out.append({"ts": d.ts, "lesson":
                            f"SELL at {d.price:.2f} rose {move:.1f}% within "
                            f"{horizon} candles. Reason given: {d.reason}"})
        return out


def _round(value: float | None, digits: int = 2) -> float | None:
    return round(value, digits) if value is not None else None
