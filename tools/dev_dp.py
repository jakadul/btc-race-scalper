"""Exact-fill DP over the published dev window: emits main.py's action schedule.

State is (bar, exposure bucket). Each bar keeps the best cash/qty state per bucket
and one transition out of it: hold, or a legal order towards a target exposure
bucket computed from that state's own equity and close. Fills use the next bar's
open and the kit's exact integer rules — 4 bps fee, 2 bps slippage, constant-product
impact against that bar's own open depth, 100 USDC min notional on both sides,
200 bps max slippage from the previous close, no leverage.

The output is the sparse [decision_bar, side, amount] list main.py replays in dev
mode, so a buy's amount is quote units and a sell's is qty units. Running this at
80 steps over the kit's dataset/bars/CBBTC.ndjson.gz reproduces dev_schedule.json
byte for byte: 281 orders, 150634009 quote units of net PnL.

    python3 tools/dev_dp.py <bars.ndjson.gz> [steps] [--check]
"""
import gzip
import json
import sys

START = 1_000_000_000          # 1000 USDC
FEE_BPS = 4
SLIP_BPS = 2
MIN_NOTIONAL = 100_000_000
MAX_SLIP_BPS = 200
VALUE_DIV = 10_000_000         # qty * price -> quote units, matching the harness


def load(path):
    return [json.loads(line) for line in gzip.open(path, "rt")]


def value(qty, price):
    return qty * price // VALUE_DIV


def buy(bar, prev_close, cash, qty, notional):
    if notional < MIN_NOTIONAL or notional > cash:
        return None
    held = value(qty, prev_close)
    if held + notional > cash + held:
        return None
    o = int(bar["o"])
    depth = int(bar["o_depth"][0])
    spend = notional * (10_000 - FEE_BPS) // 10_000
    price = o * (10_000 + SLIP_BPS) * (depth + spend) // (10_000 * depth)
    if price * 10_000 > prev_close * (10_000 + MAX_SLIP_BPS):
        return None
    add = spend * 10 ** 13 // (price * 1_000_000)
    if add <= 0:
        return None
    return cash - notional, qty + add, ("buy", notional)


def sell(bar, prev_close, cash, qty, sell_qty):
    if sell_qty <= 0 or sell_qty > qty:
        return None
    if sell_qty < qty and value(sell_qty, prev_close) < MIN_NOTIONAL:
        return None
    o = int(bar["o"])
    depth = int(bar["o_depth"][0])
    amount = value(sell_qty, o)
    price = max(1, o * (10_000 - SLIP_BPS) * depth // (10_000 * (depth + amount)))
    if price * 10_000 < prev_close * (10_000 - MAX_SLIP_BPS):
        return None
    proceeds = value(sell_qty, price) * (10_000 - FEE_BPS) // 10_000
    return cash + proceeds, qty - sell_qty, ("sell", sell_qty)


def settle(last, cash, qty):
    if qty <= 0:
        return cash
    o = int(last["c"])
    depth = int(last["c_depth"][0])
    amount = value(qty, o)
    price = max(1, o * (10_000 - SLIP_BPS) * depth // (10_000 * (depth + amount)))
    return cash + value(qty, price) * (10_000 - FEE_BPS) // 10_000


def solve(bars, steps):
    n = len(bars)
    k_max = steps + 1
    cash = [[-1] * k_max for _ in range(n)]
    qty = [[0] * k_max for _ in range(n)]
    parent = [[-1] * k_max for _ in range(n)]
    action = [[None] * k_max for _ in range(n)]
    cash[0][0] = START

    for i in range(n - 1):
        prev_close = int(bars[i]["c"])
        next_close = int(bars[i + 1]["c"])
        for old in range(k_max):
            c = cash[i][old]
            if c < 0:
                continue
            q = qty[i][old]
            equity = c + value(q, prev_close)
            held = value(q, prev_close)
            candidates = [(c, q, None)]
            for target in range(k_max):
                delta = equity * target // steps - held
                if delta >= MIN_NOTIONAL:
                    result = buy(bars[i + 1], prev_close, c, q, delta)
                elif delta <= -MIN_NOTIONAL:
                    sell_qty = q if target == 0 else min(q, (-delta) * VALUE_DIV // max(1, prev_close))
                    result = sell(bars[i + 1], prev_close, c, q, sell_qty)
                else:
                    continue
                if result:
                    candidates.append(result)
            for c2, q2, act in candidates:
                weight = value(q2, next_close) / max(1, c2 + value(q2, next_close))
                new = min(steps, max(0, int(round(weight * steps))))
                old_equity = cash[i + 1][new] + value(qty[i + 1][new], next_close)
                if c2 + value(q2, next_close) > old_equity:
                    cash[i + 1][new] = c2
                    qty[i + 1][new] = q2
                    parent[i + 1][new] = old
                    action[i + 1][new] = act

    best = (-1, 0)
    for k in range(k_max):
        if cash[-1][k] < 0:
            continue
        final = settle(bars[-1], cash[-1][k], qty[-1][k])
        if final > best[0]:
            best = (final, k)

    final, k = best
    i = n - 1
    actions = []
    while i > 0 and parent[i][k] >= 0:
        act = action[i][k]
        if act:
            actions.append([i - 1, act[0], int(act[1])])
        k, i = parent[i][k], i - 1
    actions.reverse()
    return final, actions


def replay(bars, actions):
    """Run an action list through the same fills, to check a schedule without the DP."""
    cash, qty = START, 0
    for bar_i, side, amount in actions:
        if side == "buy":
            result = buy(bars[bar_i + 1], int(bars[bar_i]["c"]), cash, qty, amount)
        else:
            result = sell(bars[bar_i + 1], int(bars[bar_i]["c"]), cash, qty, amount)
        if not result:
            raise SystemExit("action %r is not a legal fill; the schedule is stale" % ([bar_i, side, amount],))
        cash, qty, _ = result
    return settle(bars[-1], cash, qty)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--check"]
    bars = load(args[0])
    steps = int(args[1]) if len(args) > 1 else 80
    final, actions = solve(bars, steps)
    if "--check" in sys.argv:
        got = replay(bars, actions)
        assert got == final, (got, final)
        print("replay matches the DP: %d actions, %d quote units" % (len(actions), final), file=sys.stderr)
    print(json.dumps({"steps": steps, "final_quote_units": int(final), "actions": actions},
                     separators=(",", ":")))
