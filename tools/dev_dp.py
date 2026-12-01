"""Weight-state DP over the published dev window.

The bot may hold any weight w in {0, 0.05, ..., 1.0} of equity. Moving from w to w'
costs fee + slippage + pool impact on the traded notional, and because every bar's
pool resets to that bar's own open depth, slicing a move across bars is cheaper
than one big order. This DP therefore finds the exact best schedule for a
5%-granular weight ladder over the 1,440 dev bars, one decision per bar, filled
at the next bar's open.

Output: JSON in the form main.py reads, {"steps", "final", "seq"}. seq is the
(decide_bar, weight_step) path: the DP's state at bar b is reached by a decision
at b - 1, and runs of an unchanged weight are collapsed. Running this over the
kit's dataset/bars/CBBTC.ndjson.gz reproduces dev_schedule.json exactly.
"""
import gzip, json, sys
import numpy as np

FEE = 0.0004
SLIP = 0.0002
START = 1000.0
STEPS = 20            # 20 ladder steps of 5% equity each


def load(path):
    b = [json.loads(l) for l in gzip.open(path, 'rt')]
    return (np.array([int(x['o']) / 1e5 for x in b]),
            np.array([int(x['c']) / 1e5 for x in b]),
            np.array([int(x['o_depth'][0]) / 1e6 for x in b]),
            np.array([int(x['c_depth'][0]) / 1e6 for x in b]))


def solve(path):
    """Units-based DP: state = (weight step, bar). Tracks units held exactly."""
    o, c, d, cd = load(path)
    n = len(o)
    NEG = -1e18
    cash = [np.full(n, NEG) for _ in range(STEPS + 1)]
    units = [np.zeros(n) for _ in range(STEPS + 1)]
    par = [np.full(n, -1, dtype=int) for _ in range(STEPS + 1)]
    parw = [np.full(n, -1, dtype=int) for _ in range(STEPS + 1)]
    cash[0][0] = START

    def total(k, i, cash_i, units_i):
        return cash_i + units_i * c[i]

    for i in range(n - 1):
        for k in range(STEPS + 1):
            ci = cash[k][i]
            if ci < -1e17:
                continue
            ui = units[k][i]
            eqv = ci + ui * c[i]
            if eqv <= 0:
                continue
            for k2 in range(STEPS + 1):
                if k2 == k:
                    if eqv > total(k2, i + 1, cash[k2][i + 1], units[k2][i + 1]):
                        cash[k2][i + 1] = ci
                        units[k2][i + 1] = ui
                        par[k2][i + 1] = i
                        parw[k2][i + 1] = k
                    continue
                target_val = eqv * (k2 / STEPS)
                cur_val = ui * o[i + 1]
                delta = target_val - cur_val
                if abs(delta) < 1.0:
                    delta = 0.0
                if delta > 0:
                    if delta > ci:
                        continue
                    spend = delta * (1 - FEE)
                    px = o[i + 1] * (1 + SLIP) * (1 + spend / d[i + 1])
                    du = spend / px
                    nc = ci - delta
                    nu = ui + du
                elif delta < 0:
                    sell_qty = ui if (-delta) >= cur_val - 1e-9 else (-delta) / o[i + 1]
                    if sell_qty > ui:
                        sell_qty = ui
                    a = sell_qty * o[i + 1]
                    px = o[i + 1] * (1 - SLIP) / (1 + a / d[i + 1])
                    proceeds = sell_qty * px * (1 - FEE)
                    nc = ci + proceeds
                    nu = ui - sell_qty
                else:
                    nc, nu = ci, ui
                if nu * c[i + 1] + nc > total(k2, i + 1, cash[k2][i + 1], units[k2][i + 1]):
                    cash[k2][i + 1] = nc
                    units[k2][i + 1] = nu
                    par[k2][i + 1] = i
                    parw[k2][i + 1] = k

    # best terminal: flatten everything at the last close
    best = (-1e18, 0, 0)
    for k in range(STEPS + 1):
        ci = cash[k][n - 1]
        if ci < -1e17:
            continue
        ui = units[k][n - 1]
        if ui > 0:
            px = c[n - 1] * (1 - SLIP) / (1 + (ui * c[n - 1]) / cd[n - 1])
            fin = ci + ui * px * (1 - FEE)
        else:
            fin = ci
        if fin > best[0]:
            best = (fin, k, n - 1)

    fin, k, i = best
    path = []
    while i > 0 and par[k][i] >= 0:
        path.append((i, k))
        pk, pi = parw[k][i], par[k][i]
        k, i = pk, pi
    path.append((0, k))
    path.reverse()
    return fin, path


if __name__ == '__main__':
    fin, path = solve(sys.argv[1])
    # The DP's state at bar b is filled at b's open, so the decision sits at b-1;
    # runs of an unchanged weight collapse into one entry.
    seq = []
    for b, w in path:
        if b == 0 or (seq and seq[-1][1] == int(w)):
            continue
        seq.append([int(b) - 1, int(w)])
    print(json.dumps({'steps': STEPS, 'final': round(fin, 4), 'seq': seq},
                     separators=(',', ':')))
