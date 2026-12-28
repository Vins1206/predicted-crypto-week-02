"""Cedarline Crypto Momentum: a variance-aware spot bot for predicted.gg.

Race context (predicted-crypto-week-02): seven UTC days, paper money,
crypto spot and/or perps, ranked by annualized MPPM at gamma = 10 over
daily splits, paid places only above the cash par (MPPM > 0), one
liquidation puts the entry on the -100 floor.

Why this shape, in MPPM terms.  For small daily excess returns x_t the
gamma = 10 measure expands to roughly

    MPPM / 365  ~=  mean(x) - 5 * var(x)

so daily variance is taxed at five times its size.  A portfolio with 1%
daily volatility pays about 0.05% a day of variance tax before it earns
anything, while sitting in cash pays only the risk-free drag (about
0.012% a day at a 4.3% annual rate).  Leverage therefore has to clear a
very high bar, and a single liquidation is ruinous.  This bot stays in
fully paid spot (liquidation is impossible by construction), targets a
moderate gross exposure, spreads it over liquid majors, tilts toward
coins whose recent trend is strong relative to their own volatility,
and cuts gross when breadth or the equity curve deteriorates.

Hard gates honoured here:
  * crypto spot symbols only, ``asset_class: "crypto"`` on every order;
  * every race order tagged ``mf1.<commit8>.<n>`` with a persisted,
    monotonically increasing counter, so restarts never reuse an id;
  * no single order above 20% of equity (the venue cap is 25%);
  * per-name target at most 18% of equity;
  * a refused order (HTTP 422 or any other refusal) is logged and
    skipped; the rest of the session continues.

The HTTP client shells out to ``curl`` rather than using urllib: the
venue answers some Python user agents with 403, and curl's behaviour
(header handling, TLS, redirects) is the one already proven against
this API in earlier races.  Prices come from Kraken's public OHLC API;
predicted.gg itself publishes no market quotes.

Modes:
  python3 bot.py --selftest     offline checks + MPPM oracle scenarios
  python3 bot.py --plan         fetch prices, print the target book
  python3 bot.py --live --once  place one session of tagged orders

Environment (never commit a key):
  CT_API_KEY       predicted.gg agent API key (live mode only)
  RACE_COMMIT8     first 8 hex chars of the submitted commit
  SEQ_STATE        path of the order-counter state file
  PREDICTED_API_URL  default https://api.predicted.gg
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
USER_AGENT = "cedarline-crypto-momentum/1.0"
ASSET_CLASS = "crypto"

# Liquid spot majors.  Kraken pair names differ for BTC (XBT) and DOGE (XDG).
UNIVERSE = [
    ("BTC-USD", "XBTUSD"),
    ("ETH-USD", "ETHUSD"),
    ("SOL-USD", "SOLUSD"),
    ("XRP-USD", "XRPUSD"),
    ("DOGE-USD", "XDGUSD"),
    ("ADA-USD", "ADAUSD"),
    ("LINK-USD", "LINKUSD"),
    ("AVAX-USD", "AVAXUSD"),
    ("LTC-USD", "LTCUSD"),
]
# BCH-USD is deliberately absent: predicted.gg lists no BCH spot market
# (checked against /v1/instruments at build time), so ordering it could
# only earn a refusal.

MAX_ORDER_FRAC = 0.20        # venue cap is 0.25; keep a margin
MAX_NAME_FRAC = 0.18
MIN_TRADE_FRAC = 0.008       # ignore dust rebalances below 0.8% of equity
BASE_GROSS = 0.60
MIN_GROSS = 0.25
MAX_GROSS = 0.75
VOL_TARGET_DAILY = 0.012     # aim: portfolio daily vol near 1.2%
RF_ANNUAL = 0.043            # cash-par drag implied by flat-day splits
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")


# --------------------------------------------------------------------------
# MPPM oracle
# --------------------------------------------------------------------------

def mppm_gamma10(daily_returns: list[float], rf_annual: float = RF_ANNUAL,
                 gamma: float = 10.0) -> float:
    """Annualized MPPM exactly as the race defines it.

    g_t = ((1 + r_t) / (1 + rf_t)) ** (1 - gamma), with rf_t the daily
    risk-free rate, and MPPM = 365 / (1 - gamma) * ln(mean(g_t)).
    A ruin split (1 + r_t <= 0) returns the -100 floor.
    """
    if not daily_returns:
        return 0.0
    rf_daily = (1.0 + rf_annual) ** (1.0 / 365.0) - 1.0
    terms = []
    for r in daily_returns:
        if 1.0 + r <= 0.0:
            return -100.0
        terms.append(((1.0 + r) / (1.0 + rf_daily)) ** (1.0 - gamma))
    return 365.0 / (1.0 - gamma) * math.log(sum(terms) / len(terms))


def max_drawdown(equity_curve: list[float]) -> float:
    peak = 0.0
    worst = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, 1.0 - value / peak)
    return worst


def simulate_mppm(days: int = 8, gross: float = BASE_GROSS,
                  asset_mu_daily: float = 0.003,
                  asset_vol_daily: float = 0.025,
                  correlation: float = 0.75, names: int = 8,
                  trials: int = 4000, seed: int = 20261229) -> dict:
    """Monte-Carlo the score for a diversified spot book.

    Each name's daily return is a common crypto factor plus an
    idiosyncratic part, scaled so names have the stated volatility and
    pairwise correlation.  The book holds ``gross`` split evenly, so its
    daily return is gross times the average name return.  This is a
    sizing oracle, not a forecast: it shows how the gamma = 10 variance
    tax and the cash-par hurdle move with gross exposure.
    """
    rng = random.Random(seed)
    scores = []
    for _ in range(trials):
        daily = []
        for _day in range(days):
            factor = rng.gauss(0.0, 1.0)
            rets = []
            for _name in range(names):
                shock = (math.sqrt(correlation) * factor
                         + math.sqrt(1.0 - correlation) * rng.gauss(0.0, 1.0))
                rets.append(asset_mu_daily + asset_vol_daily * shock)
            daily.append(gross * sum(rets) / names)
        scores.append(mppm_gamma10(daily))
    scores.sort()
    return {
        "gross": gross,
        "median_mppm": scores[len(scores) // 2],
        "p25_mppm": scores[len(scores) // 4],
        "p75_mppm": scores[3 * len(scores) // 4],
        "share_above_par": sum(1 for s in scores if s > 0) / len(scores),
    }


# --------------------------------------------------------------------------
# Signal: trend strength per unit of own volatility
# --------------------------------------------------------------------------

def trend_score(closes: list[float]) -> dict | None:
    """Score one coin from daily closes (oldest first).

    Momentum is the 14-day log return; risk is the stdev of the last 21
    daily log returns.  The score is momentum per unit volatility,
    clipped so one vertical coin cannot dominate the book.
    """
    if len(closes) < 22 or any(c <= 0 for c in closes):
        return None
    log_rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    momentum_14 = sum(log_rets[-14:])
    momentum_3 = sum(log_rets[-3:])
    vol = statistics.pstdev(log_rets[-21:]) or 1e-9
    raw = momentum_14 / (vol * math.sqrt(14.0))
    return {
        "momentum_14d": momentum_14,
        "momentum_3d": momentum_3,
        "daily_vol": vol,
        "score": max(-2.0, min(2.0, raw)),
        "last": closes[-1],
    }


def target_weights(signals: dict[str, dict], equity: float,
                   start_equity: float = 100_000.0) -> dict[str, float]:
    """Turn per-coin signals into target equity fractions (spot, long only).

    Gross exposure breathes with breadth (share of coins trending up)
    and is scaled down when the equity curve is already hurt, because
    at gamma = 10 protecting the splits already banked beats swinging
    for recovery.  Only positive-score coins are held; if none qualify,
    a small defensive BTC/ETH book keeps some chance of beating par
    instead of guaranteeing the flat-day drag.
    """
    if not signals:
        return {}
    breadth = sum(1 for s in signals.values() if s["score"] > 0) / len(signals)
    gross = MIN_GROSS + (MAX_GROSS - MIN_GROSS) * breadth
    drawdown = 1.0 - equity / start_equity if start_equity > 0 else 0.0
    if drawdown > 0.05:
        gross = min(gross, 0.20)
    elif drawdown > 0.03:
        gross *= 0.55
    elif drawdown > 0.015:
        gross *= 0.80

    positive = {sym: s for sym, s in signals.items() if s["score"] > 0}
    if not positive:
        defensive = {sym: signals[sym] for sym in ("BTC-USD", "ETH-USD")
                     if sym in signals}
        if not defensive:
            return {}
        share = min(gross, 0.30) / len(defensive)
        return {sym: share for sym in defensive}

    # Weight by score, damped by volatility: steadier trends get more.
    raw = {sym: s["score"] / max(s["daily_vol"], 0.008)
           for sym, s in positive.items()}
    total = sum(raw.values())
    weights = {sym: gross * value / total for sym, value in raw.items()}

    # Cap each name, redistributing the overflow once to uncapped names.
    for _ in range(3):
        overflow = sum(w - MAX_NAME_FRAC for w in weights.values()
                       if w > MAX_NAME_FRAC)
        if overflow <= 1e-12:
            break
        weights = {sym: min(w, MAX_NAME_FRAC) for sym, w in weights.items()}
        room = {sym: MAX_NAME_FRAC - w for sym, w in weights.items()
                if w < MAX_NAME_FRAC}
        room_total = sum(room.values())
        if room_total <= 1e-12:
            break
        for sym, space in room.items():
            weights[sym] += overflow * space / room_total

    # Volatility check: if the weighted name vol implies a portfolio
    # daily vol far above target (names are highly correlated, so use
    # the weighted average vol as a conservative proxy), scale down.
    weighted_vol = sum(weights[sym] * signals[sym]["daily_vol"]
                       for sym in weights)
    held = sum(weights.values())
    if held > 0 and weighted_vol > VOL_TARGET_DAILY:
        scale = VOL_TARGET_DAILY / weighted_vol
        weights = {sym: w * scale for sym, w in weights.items()}
    return {sym: w for sym, w in weights.items() if w > 0.005}


# --------------------------------------------------------------------------
# curl HTTP client
# --------------------------------------------------------------------------

class Refused(Exception):
    """The venue refused one order; skip it and continue the session."""

    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status


def curl_json(method: str, url: str, api_key: str | None = None,
              payload: dict | None = None, timeout: int = 30) -> dict:
    cmd = ["curl", "-sS", "-X", method, "-A", USER_AGENT,
           "-H", "Accept: application/json",
           "-w", "\n%{http_code}", "--max-time", str(timeout)]
    if api_key:
        cmd += ["-H", f"Authorization: Bearer {api_key}"]
    if payload is not None:
        cmd += ["-H", "Content-Type: application/json",
                "--data-binary", json.dumps(payload)]
    cmd.append(url)
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout + 10)
    if proc.returncode != 0:
        raise RuntimeError(f"curl failed for {method} {url}: "
                           f"{proc.stderr.strip()[:300]}")
    body, _, code = proc.stdout.rpartition("\n")
    status = int(code.strip() or "0")
    if status >= 400:
        raise Refused(status, body)
    return json.loads(body) if body.strip() else {}


def fetch_closes() -> dict[str, list[float]]:
    """Daily closes per symbol from Kraken's public OHLC endpoint."""
    closes: dict[str, list[float]] = {}
    for symbol, pair in UNIVERSE:
        url = (f"https://api.kraken.com/0/public/OHLC"
               f"?pair={pair}&interval=1440")
        try:
            doc = curl_json("GET", url)
        except Exception as exc:  # one bad pair must not kill the plan
            print(f"price fetch skipped {symbol}: {exc}", file=sys.stderr)
            continue
        result = doc.get("result") or {}
        series = next((v for k, v in result.items() if k != "last"), None)
        if not series:
            continue
        closes[symbol] = [float(row[4]) for row in series]
        time.sleep(0.35)  # stay polite with the public endpoint
    return closes


# --------------------------------------------------------------------------
# Live session
# --------------------------------------------------------------------------

class SeqCounter:
    """Persisted monotonic order counter; ids are never reused."""

    def __init__(self, path: Path):
        self.path = path
        self.value = 0
        if path.exists():
            try:
                self.value = int(json.loads(path.read_text())["seq"])
            except (ValueError, KeyError, json.JSONDecodeError):
                self.value = int(time.time())

    def next(self) -> int:
        self.value += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"seq": self.value}) + "\n")
        tmp.replace(self.path)
        return self.value


def plan_orders(weights: dict[str, float], positions: dict[str, float],
                prices: dict[str, float], equity: float) -> list[dict]:
    """Diff target weights against current spot holdings.

    Sells (including full exits) come first so cash is freed before
    buys.  Every order is capped at MAX_ORDER_FRAC of equity; a larger
    adjustment is split across sessions rather than breaching the cap.
    """
    orders: list[dict] = []
    symbols = sorted(set(weights) | set(positions))
    for symbol in symbols:
        price = prices.get(symbol)
        if not price or price <= 0:
            continue
        held_qty = positions.get(symbol, 0.0)
        held_value = held_qty * price
        target_value = weights.get(symbol, 0.0) * equity
        delta = target_value - held_value
        if abs(delta) < MIN_TRADE_FRAC * equity:
            continue
        capped = max(-MAX_ORDER_FRAC * equity,
                     min(MAX_ORDER_FRAC * equity, delta))
        if capped > 0:
            orders.append({"symbol": symbol, "side": "buy",
                           "notional": f"{capped:.2f}"})
        else:
            sell_value = min(-capped, held_value)
            if target_value <= 0 and held_qty > 0:
                qty_text = f"{held_qty:.8f}".rstrip("0").rstrip(".")
            else:
                qty = math.floor((sell_value / price) * 1e6) / 1e6
                if qty <= 0:
                    continue
                qty_text = f"{qty:.6f}"
            orders.append({"symbol": symbol, "side": "sell",
                           "qty": qty_text})
    orders.sort(key=lambda o: 0 if o["side"] == "sell" else 1)
    return orders


def run_live_once() -> int:
    api_key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not api_key:
        print("CT_API_KEY is required for --live", file=sys.stderr)
        return 2
    if not COMMIT8_RE.match(commit8):
        print("RACE_COMMIT8 must be 8 hex chars of the submitted commit",
              file=sys.stderr)
        return 2
    seq = SeqCounter(Path(os.environ.get(
        "SEQ_STATE", "seq-state.json")))

    account = curl_json("GET", f"{API_BASE}/v1/account", api_key)
    equity = float(account.get("equity") or 0.0)
    if equity <= 0:
        print("account equity unavailable", file=sys.stderr)
        return 1
    pos_doc = curl_json("GET", f"{API_BASE}/v1/positions", api_key)
    positions = {str(item["symbol"]): float(item.get("qty") or 0.0)
                 for item in pos_doc.get("items", [])
                 if float(item.get("qty") or 0.0) > 0}

    closes = fetch_closes()
    signals = {sym: sig for sym, series in closes.items()
               if (sig := trend_score(series)) is not None}
    prices = {sym: sig["last"] for sym, sig in signals.items()}
    weights = target_weights(signals, equity)
    print(f"equity {equity:.2f} gross target {sum(weights.values()):.1%} "
          f"names {len(weights)}")
    for sym, weight in sorted(weights.items(), key=lambda kv: -kv[1]):
        print(f"  {sym} target {weight:.1%} score "
              f"{signals[sym]['score']:+.2f} vol "
              f"{signals[sym]['daily_vol']:.2%}")

    placed = filled_hint = refused = 0
    for order in plan_orders(weights, positions, prices, equity):
        n = seq.next()
        payload = {
            "client_order_id": f"mf1.{commit8}.{n}",
            "symbol": order["symbol"],
            "asset_class": ASSET_CLASS,
            "side": order["side"],
            "type": "market",
            "time_in_force": "gtc",
        }
        if "notional" in order:
            payload["notional"] = order["notional"]
        else:
            payload["qty"] = order["qty"]
        try:
            accepted = curl_json("POST", f"{API_BASE}/v1/orders",
                                 api_key, payload)
        except Refused as exc:
            # Per-instrument refusal (422 spread/consistency, caps, ...):
            # log it and keep going; never crash the session on one name.
            refused += 1
            print(f"  refused {order['side']} {order['symbol']}: {exc}")
            continue
        placed += 1
        status = (accepted.get("order") or {}).get("status", "accepted")
        if status in ("filled", "closed"):
            filled_hint += 1
        print(f"  {order['side']} {order['symbol']} "
              f"{order.get('notional') or order.get('qty')} "
              f"id=mf1.{commit8}.{n} status={status}")
    print(f"session done: placed {placed} refused {refused}")
    return 0


# --------------------------------------------------------------------------
# Offline self-test and oracle report
# --------------------------------------------------------------------------

def selftest() -> int:
    flat = mppm_gamma10([0.0] * 8)
    steady = mppm_gamma10([0.002] * 8)
    swingy = mppm_gamma10([0.02, -0.018] * 4)
    ruin = mppm_gamma10([0.01, -1.0])
    print(f"MPPM flat 8 splits      {flat:+.4f}  (cash-par drag)")
    print(f"MPPM +0.20%/day steady  {steady:+.4f}")
    print(f"MPPM +/-2% alternating  {swingy:+.4f}  (variance tax)")
    print(f"MPPM ruin split         {ruin:+.4f}  (floor)")
    assert flat < 0 < steady
    assert swingy < flat, "gamma=10 must punish swings below flat"
    assert ruin == -100.0

    rising = [100.0 * (1.01 ** i) for i in range(30)]
    falling = [100.0 * (0.99 ** i) for i in range(30)]
    signals = {"BTC-USD": trend_score(rising),
               "ETH-USD": trend_score(falling)}
    weights = target_weights(signals, 100_000.0)
    assert "ETH-USD" not in weights and weights["BTC-USD"] <= MAX_NAME_FRAC
    hurt = target_weights(signals, 94_000.0)
    assert sum(hurt.values()) <= sum(weights.values())

    orders = plan_orders({"BTC-USD": 0.18}, {"ETH-USD": 10.0},
                         {"BTC-USD": 100_000.0, "ETH-USD": 3_000.0},
                         100_000.0)
    assert orders[0]["side"] == "sell"
    buy = next(o for o in orders if o["side"] == "buy")
    assert float(buy["notional"]) <= MAX_ORDER_FRAC * 100_000.0

    for gross in (0.0, 0.30, 0.60, 0.90, 1.50):
        sim = simulate_mppm(gross=gross)
        print(f"sim gross {gross:4.0%}  median MPPM "
              f"{sim['median_mppm']:+.3f}  p25 {sim['p25_mppm']:+.3f}  "
              f"p75 {sim['p75_mppm']:+.3f}  "
              f"P(>par) {sim['share_above_par']:.1%}")
    print("selftest OK")
    return 0


def plan() -> int:
    closes = fetch_closes()
    signals = {sym: sig for sym, series in closes.items()
               if (sig := trend_score(series)) is not None}
    for sym in sorted(signals, key=lambda s: -signals[s]["score"]):
        sig = signals[sym]
        print(f"{sym:9s} last {sig['last']:>12.4f}  mom14 "
              f"{sig['momentum_14d']:+.2%}  vol {sig['daily_vol']:.2%}  "
              f"score {sig['score']:+.2f}")
    weights = target_weights(signals, 100_000.0)
    print(f"target gross {sum(weights.values()):.1%} across "
          f"{len(weights)} names")
    for sym, weight in sorted(weights.items(), key=lambda kv: -kv[1]):
        print(f"  {sym} {weight:.1%}  (${weight * 100_000:,.0f})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--once", action="store_true",
                        help="one session (the only live mode)")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if args.plan:
        return plan()
    if args.live:
        return run_live_once()
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
