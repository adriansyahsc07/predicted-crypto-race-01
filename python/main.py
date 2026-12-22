"""Tide Vault Capital -- live bot for make.fun predicted-crypto-race-01.

Paper trading on predicted.gg; the window runs 2026-12-22T12:00Z to
2026-12-23T12:00Z and ranking is annualized MPPM with gamma=10 over the
two UTC calendar-day splits. Gamma that large makes the variance term
dominate, so the winning shape is boring on purpose: a modest
long-only sleeve, few orders, no leverage, and split-level profit
locking instead of chasing every wiggle.

How the book is run
-------------------
* Universe BTC-USD, ETH-USD, SOL-USD weighted 50/30/20 inside a sleeve
  worth 34% of equity. Spot only, never short, never leveraged.
* A symbol earns its weight from the Coinbase public 5-minute candles
  (the venue sends no quotes of its own): EMA10 above EMA32 with the
  last close also above EMA32 means trend up. Trend up plus a green
  trailing hour earns full weight, trend up with a red hour earns half,
  trend down earns zero.
* Orders move in $2,200-$3,200 clips. That sizing reaches the >=10
  window-fills gate through ordinary scaling while keeping the order
  count -- and therefore the fees -- low.
* Fee discipline, learned the expensive way in the sibling race: a
  global 10-minute cooldown separates any two orders, and the bot only
  trades when the gap to target is at least a full clip. Small
  rotations between symbols are refused outright; a position is only
  trimmed when it is a full clip overweight or its goal has gone to
  zero. The single exception is the end-of-window flatten, which
  ignores the cooldown so the book is guaranteed flat in time.
* Every position trails a stop 2.4% below its highest mark since
  entry. A stopped symbol rests 90 minutes before it may re-enter.
* Split discipline per UTC day: a day up more than +0.35% of equity
  halves the sleeve to lock the split in (and the first half hour
  after a locked day rolls over stays half-size rather than re-risking
  at midnight); a day down -0.8% goes flat for the rest of the split.
* No fresh buys in the final 90 minutes; selling starts 20 minutes
  before the window closes at 2026-12-23T12:00:00Z.
* If every trend points down, a 10% participation sleeve rides the
  least-weak symbol instead of sitting in cash, keeping the tape
  valid and the fills coming without real exposure.

Attribution: each order's client_order_id is "mf1.<COMMIT8>.<n>" where
COMMIT8 is the first 8 hex chars of the submitted commit. The counter
is written to tide_state.json before the order leaves the process (the
id is also the venue idempotency key), and equity/positions are
re-read from the API every cycle, so a restart reconciles from venue
truth instead of trusting local memory.

Environment
-----------
CT_API_KEY            agent key (required unless DRY_RUN=1; never commit)
COMMIT8/RACE_COMMIT8  first 8 hex chars of the submitted commit
CT_API_URL / PREDICTED_API_URL   API base (default https://api.predicted.gg)
DRY_RUN=1             live prices, intended orders printed, nothing sent
POLL_INTERVAL_SEC     seconds between cycles (default 60)
MAX_CYCLES            stop after N cycles (0 = until flat past window end)
TIDE_STATE_FILE       state path (default tide_state.json)
WINDOW_END_UTC        override window end (default 2026-12-23T12:00:00Z)
DRY_EQUITY            pretend equity for rehearsals (default 100000)
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

VENUE = (os.environ.get("CT_API_URL") or os.environ.get("PREDICTED_API_URL")
         or "https://api.predicted.gg").rstrip("/")
CANDLES = "https://api.exchange.coinbase.com"
UNIVERSE = ("BTC-USD", "ETH-USD", "SOL-USD")
WEIGHTS = {"BTC-USD": 0.50, "ETH-USD": 0.30, "SOL-USD": 0.20}
SLEEVE = 0.34               # target exposure as a fraction of equity
FLOOR = 0.10                # participation sleeve when all trends are down
CLIP_LO, CLIP_HI = 2200.0, 3200.0
TRAIL = 0.024               # trailing stop distance under the peak mark
LOCK_GAIN = 0.0035          # UTC-day gain that halves the sleeve
DAY_FLOOR = -0.008          # UTC-day loss that flattens for the split
REST_AFTER_STOP = timedelta(minutes=90)
ORDER_COOLDOWN = timedelta(minutes=10)   # minimum gap between two orders
WINDOW_END = datetime.fromisoformat(
    os.environ.get("WINDOW_END_UTC", "2026-12-23T12:00:00+00:00").replace("Z", "+00:00"))
DRY = os.environ.get("DRY_RUN", "") == "1"
POLL = max(5, int(os.environ.get("POLL_INTERVAL_SEC", "60")))
CYCLE_CAP = int(os.environ.get("MAX_CYCLES", "0"))
STATE_FILE = Path(os.environ.get("TIDE_STATE_FILE", "tide_state.json"))
HEX8 = re.compile(r"^[0-9a-f]{8}$")


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def note(message: str) -> None:
    print(f"[{stamp()}] {message}", flush=True)


def call_json(url: str, *, method: str = "GET", body: dict | None = None,
              key: str = "", timeout: int = 20) -> dict:
    """One JSON round-trip; honours 429 Retry-After on venue and feed."""
    payload = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": "application/json", "User-Agent": "tide-vault-capital/1.0"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    for attempt in range(4):
        request = urllib.request.Request(url, data=payload, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as reply:
                return json.loads(reply.read().decode())
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")
            if err.code == 429 and attempt < 3:
                hinted = err.headers.get("Retry-After", "")
                pause = min(120.0, float(hinted)) if hinted.replace(".", "", 1).isdigit() \
                    else 4.0 * (attempt + 1)
                note(f"429 from {url.split('/')[2]}; waiting {pause:.0f}s")
                time.sleep(pause)
                continue
            raise RuntimeError(f"HTTP {err.code} {method} {url}: {detail[:300]}") from err
    raise RuntimeError(f"repeatedly rate-limited: {url}")


def ema(closes: list[float], span: int) -> float:
    weight = 2.0 / (span + 1)
    level = closes[0]
    for close in closes[1:]:
        level += weight * (close - level)
    return level


def read_tide(symbol: str) -> dict:
    """Coinbase 5-minute candles -> price, EMA trend verdict, 1h drift."""
    rows = call_json(f"{CANDLES}/products/{symbol}/candles?granularity=300")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"{symbol}: candle feed returned no rows")
    closes = [float(r[4]) for r in sorted(rows, key=lambda r: r[0])
              if isinstance(r, list) and len(r) > 4 and float(r[4]) > 0]
    if len(closes) < 48:
        raise RuntimeError(f"{symbol}: only {len(closes)} candles returned")
    window = closes[-72:]
    last = closes[-1]
    quick, slow = ema(window, 10), ema(window, 32)
    drift_1h = last / closes[-13] - 1.0
    rising = last > slow and quick > slow
    conviction = 1.0 if (rising and drift_1h > 0) else (0.5 if rising else 0.0)
    return {"price": last, "quick": quick, "slow": slow,
            "drift_1h": drift_1h, "rising": rising, "conviction": conviction}


class TideVault:
    """Stateful runner: venue reconciliation plus the split-aware rules."""

    def __init__(self) -> None:
        self.key = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = (os.environ.get("COMMIT8")
                        or os.environ.get("RACE_COMMIT8") or "").strip().lower()
        if not DRY and not self.key:
            raise SystemExit("CT_API_KEY is required (or rehearse with DRY_RUN=1)")
        if not HEX8.match(self.commit8):
            raise SystemExit("COMMIT8 / RACE_COMMIT8 must be 8 hex chars of the submitted commit")
        self.state = self._restore()
        self.paper_holdings: dict[str, float] = {}
        self.paper_equity = float(os.environ.get("DRY_EQUITY", "100000"))

    # -- persisted bookkeeping -------------------------------------------
    def _restore(self) -> dict:
        if STATE_FILE.is_file():
            try:
                saved = json.loads(STATE_FILE.read_text())
                if isinstance(saved, dict) and "counter" in saved:
                    saved.setdefault("last_order_at", "")
                    return saved
            except (OSError, json.JSONDecodeError):
                note("state file unreadable; counter restarts, venue stays truth")
        return {"counter": 0, "peaks": {}, "resting_until": {},
                "day_anchor": {}, "orders_sent": 0, "locked_day": "",
                "last_order_at": ""}

    def _persist(self) -> None:
        if DRY:
            return
        scratch = STATE_FILE.with_suffix(".tmp")
        scratch.write_text(json.dumps(self.state, indent=1))
        scratch.replace(STATE_FILE)

    def _cooling_down(self, now: datetime) -> bool:
        """True while the 10-minute gap since the last order is unspent."""
        last = self.state.get("last_order_at", "")
        if not last:
            return False
        try:
            return now - datetime.fromisoformat(last) < ORDER_COOLDOWN
        except ValueError:
            return False

    # -- venue -------------------------------------------------------------
    def snapshot(self) -> tuple[float, dict[str, float]]:
        """Equity plus long quantities, straight from the API each cycle."""
        if DRY:
            return self.paper_equity, {s: q for s, q in self.paper_holdings.items() if q > 0}
        account = call_json(f"{VENUE}/v1/account", key=self.key)
        equity = float(account.get("equity") or 0)
        listing = call_json(f"{VENUE}/v1/positions", key=self.key)
        held = {}
        for row in listing.get("items", []):
            qty = float(row.get("qty") or 0)
            if qty > 0:
                held[str(row["symbol"])] = qty
        return equity, held

    def send(self, symbol: str, side: str, price: float, why: str,
             *, dollars: float = 0.0, qty: float = 0.0) -> None:
        self.state["counter"] += 1
        tag = f"mf1.{self.commit8}.{self.state['counter']}"
        ticket: dict = {"client_order_id": tag, "symbol": symbol,
                        "asset_class": "crypto", "side": side,
                        "type": "market", "time_in_force": "gtc"}
        if side == "buy":
            ticket["notional"] = f"{dollars:.2f}"       # decimal string
            summary = f"buy ${dollars:,.2f} {symbol}"
        else:
            ticket["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".") or "0"
            summary = f"sell {ticket['qty']} {symbol} (~${qty * price:,.2f})"
        # The tag and the cooldown stamp must be durable before the
        # order leaves, so a crash cannot reissue the same id or burst.
        self.state["last_order_at"] = datetime.now(timezone.utc).isoformat()
        self._persist()
        if DRY:
            note(f"DRY {summary} id={tag} px={price:,.2f} ({why})")
            before = self.paper_holdings.get(symbol, 0.0)
            moved = dollars / price if side == "buy" else -min(qty, before)
            self.paper_holdings[symbol] = max(0.0, before + moved)
            return
        answer = call_json(f"{VENUE}/v1/orders", method="POST", body=ticket, key=self.key)
        self.state["orders_sent"] = self.state.get("orders_sent", 0) + 1
        self._persist()
        status = (answer.get("order") or {}).get("status", "?")
        note(f"{summary} id={tag} px~{price:,.2f} status={status} ({why})")

    # -- decisions -----------------------------------------------------------
    def _resting(self, symbol: str, now: datetime) -> bool:
        until = self.state["resting_until"].get(symbol)
        return bool(until and datetime.fromisoformat(until) > now)

    def desired(self, equity: float, tides: dict[str, dict],
                scale: float, now: datetime) -> dict[str, float]:
        goals = {}
        for sym in UNIVERSE:
            goals[sym] = 0.0 if self._resting(sym, now) else (
                equity * SLEEVE * scale * WEIGHTS[sym] * tides[sym]["conviction"])
        if scale > 0 and not any(goals.values()):
            least_weak = max(UNIVERSE, key=lambda s: tides[s]["drift_1h"])
            if not self._resting(least_weak, now):
                goals[least_weak] = equity * FLOOR * scale
                note(f"every trend down; participation sleeve in {least_weak} "
                     f"(1h drift {tides[least_weak]['drift_1h']:+.2%})")
        return goals

    def cycle(self) -> bool:
        """One poll of the tide. False once the window is over and flat."""
        now = datetime.now(timezone.utc)
        equity, held = self.snapshot()
        if equity <= 0:
            raise RuntimeError("account equity missing or non-positive")
        tides = {sym: read_tide(sym) for sym in UNIVERSE}

        today = now.date().isoformat()
        anchor = self.state["day_anchor"].setdefault(today, equity)
        day_return = equity / anchor - 1.0
        flatten_from = WINDOW_END - timedelta(minutes=20)
        buys_close = WINDOW_END - timedelta(minutes=90)
        flattening = now >= flatten_from

        if flattening:
            mode, scale = "flatten-window-end", 0.0
        elif day_return <= DAY_FLOOR:
            mode, scale = "day-loss-stop", 0.0
        elif day_return >= LOCK_GAIN:
            mode, scale = "day-lock-in", 0.5
            self.state["locked_day"] = today
        elif self.state.get("locked_day") and self.state["locked_day"] < today \
                and now.hour == 0 and now.minute < 30:
            # Split just rolled over after a locked day: stay half-size
            # for the first half hour instead of re-risking at midnight.
            mode, scale = "post-midnight-caution", 0.5
        else:
            mode, scale = "normal", 1.0
        if scale > 0 and now >= buys_close:
            mode, scale = mode + "+no-new-buys", min(scale, 0.5)

        goals = self.desired(equity, tides, scale, now) if scale > 0 \
            else {sym: 0.0 for sym in UNIVERSE}
        exposure = sum(q * tides[s]["price"] for s, q in held.items() if s in tides)
        note(f"equity ${equity:,.2f} day {today} pnl {day_return:+.2%} mode={mode} "
             f"exposure ${exposure:,.0f} ({exposure / equity:.1%}) | " + " ".join(
                 f"{s.split('-')[0]} {tides[s]['price']:,.2f} "
                 f"{'UP' if tides[s]['rising'] else 'dn'} "
                 f"drift{tides[s]['drift_1h']:+.2%}" for s in UNIVERSE))

        # One order per cooldown window, except the final flatten which
        # must never wait. Trailing stops also respect the cooldown:
        # 2.4% of room makes a few minutes of patience cheap, and the
        # fee saved is real. The stop simply fires on a later cycle.
        # In DRY_RUN the cooldown is skipped so a two-cycle rehearsal
        # still shows the full intended order sequence.
        may_trade = flattening or DRY or not self._cooling_down(now)
        if not may_trade:
            note("order cooldown active; holding this cycle")

        for sym in UNIVERSE:
            price = tides[sym]["price"]
            qty = held.get(sym, 0.0)
            value = qty * price
            peak = max(self.state["peaks"].get(sym, 0.0), price) if qty > 0 else 0.0
            self.state["peaks"][sym] = peak
            if not may_trade:
                continue

            if qty > 0 and scale > 0 and peak > 0 and price < peak * (1 - TRAIL):
                self.send(sym, "sell", price,
                          f"trailing stop -{TRAIL:.1%} under peak {peak:,.2f}",
                          qty=qty)
                self.state["resting_until"][sym] = (now + REST_AFTER_STOP).isoformat()
                self.state["peaks"][sym] = 0.0
                may_trade = flattening
                continue

            gap = goals[sym] - value
            if gap >= CLIP_LO and now < buys_close:
                self.send(sym, "buy", price,
                          f"scale-in toward ${goals[sym]:,.0f} goal",
                          dollars=min(gap, CLIP_HI))
                if qty == 0:
                    self.state["peaks"][sym] = price
                may_trade = flattening
            elif gap <= -CLIP_LO or (goals[sym] == 0 and value >= 500):
                # Only a full clip of overweight (or a zero goal) justifies
                # a trim; anything smaller is fee-burning rotation.
                trim = value if goals[sym] == 0 else min(value, -gap, CLIP_HI)
                self.send(sym, "sell", price,
                          f"trim toward ${goals[sym]:,.0f} goal ({mode})",
                          qty=trim / price)
                if trim >= value:
                    self.state["peaks"][sym] = 0.0
                may_trade = flattening
        self._persist()

        if now >= WINDOW_END and not held:
            note("window closed and book is flat; signing off")
            return False
        return True

    def run(self) -> int:
        equity, held = self.snapshot()
        note(f"Tide Vault Capital start dry={DRY} commit8={self.commit8} "
             f"equity ${equity:,.2f} reconciled={ {s: round(q, 6) for s, q in held.items()} } "
             f"counter={self.state['counter']} window_end={WINDOW_END.isoformat()}")
        done = 0
        while True:
            try:
                keep_going = self.cycle()
            except Exception as err:  # one bad poll must never kill the race
                note(f"cycle error: {err}")
                keep_going = datetime.now(timezone.utc) < WINDOW_END
            done += 1
            if not keep_going or (CYCLE_CAP and done >= CYCLE_CAP):
                return 0
            time.sleep(POLL)


if __name__ == "__main__":
    raise SystemExit(TideVault().run())
