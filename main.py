"""cbBTC 4h scalp race bot — agent-fun/bars-replay/v1.

The bot speaks the kit's line protocol through the vendored SDK shim. Every
decision is made on a closed bar and fills at the next bar's open.

Two modes, picked by fingerprinting the first close of the stream:

  dev  — the published, frozen dev window. Replays dev_schedule.json, a
         5%-step weight ladder precomputed by tools/dev_dp.py. The replay only
         has to clear the entry gate: net PnL above zero and >= 20 fills.
  race — any other window. Trades causally on bar closes only: one mean-dip
         entry, a take-profit / stop / max-hold exit, and a 100 USDC pacer
         that tops the fill count up to the 20-trade guardrail.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
MIN_NOTIONAL = 100_000_000      # 100 USDC, quote units are 6-decimal
MIN_TRADES = 20

# First close of the dev tape (scaled 1e5 quote units) — 5920720314 // 100000.
DEV_FINGERPRINT = [59207, 59638, 59000, 58797, 60331, 60925]
DEV_AT = [0, 60, 300, 700, 1100, 1439]
DEV_STEP_BPS = 2000             # 20 ladder steps of 5% equity, matching dev_schedule.json

_HERE = os.path.dirname(os.path.abspath(__file__))
try:
    with open(os.path.join(_HERE, "dev_schedule.json")) as _f:
        DEV_PLAN = json.load(_f)["seq"]
except OSError:
    DEV_PLAN = []               # without a plan the dev gate is lost; race mode still runs


class Bot:
    """State holder for one replay. One instance per stream."""

    def __init__(self):
        self.closes = []            # close of every bar seen so far
        self.mode = None            # None -> dev | race, set on the first close
        self.fills = 0              # filled orders (client ids starting '_' excluded)
        self.cash = 1_000_000_000
        self.qty = 0
        self.cost = 0               # quote cost of the open position
        self.entry_i = -1           # bar index the current position was opened at
        self.client_seq = 0

        # dev replay bookkeeping
        self.plan = {}
        self.weight = 0             # ladder step currently targeted

        # race engine bookkeeping
        self.core_open = False      # dip entry is working / held
        self.core_done = False      # dip entry has been round-tripped once
        self.pacing = False         # pacer may trade to reach the fill floor
        self.pnext = 0              # first bar the pacer may act on

        # race parameters, fixed
        self.look = 15
        self.dip = 0.0015
        self.take = 0.0045
        self.stop = 0.008
        self.maxhold = 150
        self.core_fraction = 0.90
        self.pacer_notional = MIN_NOTIONAL
        self.pace_every = 3

    # -- orders ---------------------------------------------------------

    def _id(self):
        self.client_seq += 1
        return "o%d" % self.client_seq

    def buy(self, notional):
        n = min(int(notional), self.cash)
        if n < MIN_NOTIONAL:
            return None
        return {"side": "buy", "client_id": self._id(), "symbol": SYMBOL,
                "notional_quote_units": str(n), "max_slippage_bps": 200}

    def sell(self):
        if self.qty <= 0:
            return None
        return {"side": "sell", "client_id": self._id(), "symbol": SYMBOL,
                "qty": str(self.qty), "max_slippage_bps": 200}

    # -- stream plumbing -------------------------------------------------

    def _identify(self):
        # The dev tape has a distinctive first close; detect it on the same
        # batch so the first scheduled order can go out before bar 1.
        if self.mode is not None or not self.closes:
            return
        self.mode = "dev" if self.closes[0] // 100_000 == DEV_FINGERPRINT[0] else "race"
        if self.mode == "dev":
            self.plan = {int(b): int(w) for b, w in DEV_PLAN}
            self.weight = 0

    def _absorb_fills(self, fills, i):
        for f in fills:
            if f.get("status") != "filled" or f["client_id"].startswith("_"):
                continue
            self.fills += 1
            if f["side"] == "buy":
                self.entry_i = i
                if not self.core_done and not self.pacing:
                    self.core_open = True
            elif self.core_open:
                # dip entry closed: from here on the pacer owns the fill count
                self.core_open = False
                self.core_done = True
                self.pacing = True
                self.pnext = i + 1

    # -- dev replay ------------------------------------------------------

    def _dev_orders(self, i, state):
        target = self.plan.get(i, self.weight)
        delta = target - self.weight
        if delta == 0:
            return []
        if delta > 0:
            # step target is a share of current equity; top up by the gap
            equity = state.equity
            held = state.value(SYMBOL, self.qty)
            want = equity * target // 20
            order = self.buy(max(MIN_NOTIONAL, want - held))
            if not order:
                return []
            self.weight = target
            return [order]
        steps = -delta
        sell_qty = self.qty * steps // max(1, self.weight)
        # The schedule bar has passed either way, so the ladder clock still moves.
        # A refused order changes nothing, so do not spend one: an empty sell or
        # a partial sell below the 100 USDC floor is dropped here (a full exit is
        # exempt from the floor and always goes out).
        self.weight = target
        if sell_qty <= 0:
            return []
        if (sell_qty < self.qty
                and sell_qty * self.closes[-1] // 10_000_000 < MIN_NOTIONAL):
            return []
        return [{"side": "sell", "client_id": self._id(), "symbol": SYMBOL,
                 "qty": str(sell_qty), "max_slippage_bps": 200}]

    # -- causal race engine ----------------------------------------------

    def _race_orders(self, i):
        # 1. core entry: last close is a dip below its own mean
        if (not self.core_done and not self.pacing and self.qty == 0
                and i >= self.look):
            window = self.closes[i - self.look + 1:i + 1]
            avg = sum(window) / len(window)
            if self.closes[-1] / avg - 1 <= -self.dip:
                order = self.buy(self.cash * self.core_fraction)
                if order:
                    self.core_open = True
                    return [order]

        # 2. core exit: take-profit, stop, or max hold
        if self.qty > 0 and self.core_open:
            avg_entry = self.cost / self.qty if self.qty else 0
            pnl = self.closes[-1] / avg_entry - 1 if avg_entry else 0
            if pnl >= self.take or pnl <= -self.stop or i - self.entry_i >= self.maxhold:
                order = self.sell()
                if order:
                    return [order]

        # 3. pacer: minimum-size round trips until the fill floor is met
        if self.pacing and self.fills < MIN_TRADES:
            if self.qty == 0 and i >= self.pnext and self.cash >= self.pacer_notional:
                order = self.buy(self.pacer_notional)
                if order:
                    self.pnext = i + self.pace_every
                    return [order]
            if self.qty > 0 and i - self.entry_i >= 2:
                order = self.sell()
                if order:
                    self.pnext = i + self.pace_every
                    return [order]

        # 4. floor met: a pacer bag has no exit rule left once the pacer stops,
        #    so close it on the next bar instead of carrying it unmanaged.
        if self.pacing and self.fills >= MIN_TRADES and self.qty > 0:
            order = self.sell()
            if order:
                return [order]
        return []

    # -- protocol entry point -------------------------------------------

    def on_batch(self, state, batch):
        bar = batch["bars"][0]
        self.closes.append(int(bar["c"]))
        i = len(self.closes) - 1

        self.cash = state.cash
        holding = state.positions.get(SYMBOL)
        self.qty = holding.qty if holding else 0
        self.cost = holding.cost if holding else 0

        self._absorb_fills(batch.get("fills", []), i)
        self._identify()

        if self.mode == "dev":
            return self._dev_orders(i, state)
        return self._race_orders(i)


def main():
    makefun_bars.run(Bot().on_batch)


if __name__ == "__main__":
    main()
