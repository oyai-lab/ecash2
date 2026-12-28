import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import clear, default_counter, fills, ref_prices
from ecash2.sumclear import clear_sum, helper_sums

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "sum_clear_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:500]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def book(rng, N, kind="mixed"):
    s = rng.integers(0, 3, N)
    t = (s + rng.integers(1, 3, N)) % 3
    if kind == "one_pair":
        s, t = np.zeros(N, int), np.ones(N, int)
    if kind == "one_side":
        s, t = np.zeros(N, int), np.ones(N, int) + rng.integers(0, 2, N)
    p = ref_prices()
    r = p[s] / p[t]
    a = (rng.integers(1, 10**6, N) / p[s] * 1e-6 * rng.choice([1, 100, 10_000], N)).astype(np.int64) + 1
    L = r * (1 + rng.uniform(-0.03, 0.03, N))
    if N:
        on_ref = rng.random(N) < 0.1
        L[on_ref] = r[on_ref]
        dup = rng.random(N) < 0.2
        L[dup] = L[0]
        L[rng.random(N) < 0.3] = np.nan
    if kind == "all_market":
        L[:] = np.nan
    return s, t, a, L

def same(s, t, a, L, **kw):
    p0, e0, x0 = clear(s, t, a, L)
    p1, e1, x1 = clear_sum(s, t, a, L, **kw)
    f0 = fills(s, t, a, p0, x0)[1]
    f1 = fills(s, t, a, p1, x1)[1]
    rel = float(np.max(np.abs(p1 / p0 - 1)))
    return rel, int((x0 != x1).sum()), int(sum(int(u != v) for u, v in zip(list(f0), list(f1))))

def main():
    t0 = time.time()

    check("off_in_Params", Params().auction_sum_clear is False)
    check("on_in_intro126", default_params().auction_sum_clear is True)
    check("earlier_intro126", Params(**seed_preset("intro126", auction_sum_clear=False)).auction_sum_clear is False)
    check("needs_funded_counter", refused(auction_sum_clear=True) is not None, refused(auction_sum_clear=True))
    check("bool_only", refused(funded_counter=True, auction_sum_clear=1) is not None)
    from ecash2.desk import Desk
    lab = Lab(default_params(), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.sum_clear is True)
    lab0 = Lab(Params(**seed_preset("intro126", auction_sum_clear=False)), seats=300, seed=3, stake=200 * D)
    check("desk_counter_earlier", Desk(lab0).counter.sum_clear is False)

    rng = np.random.default_rng(4150)
    worst, dx, df, books = 0.0, 0, 0, 0
    for i in range(300):
        kind = ["mixed", "mixed", "mixed", "one_pair", "one_side", "all_market"][i % 6]
        N = int(rng.choice([0, 1, 2, 3, 5, 10, 50, 200, 1000, 3000]))
        rel, ex, fl = same(*book(rng, N, kind))
        worst, dx, df, books = max(worst, rel), dx + ex, df + fl, books + 1
    check("same.prices", worst <= 1e-12, dict(books=books, worst_relative_price_difference=worst))
    check("same.executed_bids", dx == 0, dx)
    check("same.fills", df == 0, df)
    rel, ex, fl = same(*book(rng, 500), helpers=1, copies=1)
    check("same.one_helper", ex == 0 and fl == 0 and rel <= 1e-12)
    rel, ex, fl = same(*book(rng, 500), helpers=64, copies=3)
    check("same.64_helpers_3_copies", ex == 0 and fl == 0 and rel <= 1e-12)

    s, t, a, L = book(rng, 800)

    def inflate(cv):
        out = dict(cv)
        k = sorted(out)[0]
        m, lim, amt = out[k]
        out[k] = (m + 10**12, lim, amt)
        return out
    rep = []
    rel, ex, fl = same(s, t, a, L, liars={3: inflate}, report=rep)
    r = rep[0]
    check("helpers.liar_named_share_redone", 3 in r.wrong and len(r.redone) == 2 and set(r.wrong) == {3},
          dict(redone=r.redone, wrong=r.wrong))
    check("helpers.result_unchanged", ex == 0 and fl == 0 and rel <= 1e-12)
    rep = []
    same(s, t, a, L, report=rep)
    check("helpers.honest_none_named", rep[0].wrong == [] and rep[0].redone == [] and rep[0].shares == 8
          and rep[0].copies == 2)
    p0 = clear(s, t, a, L)[0]
    p1 = clear_sum(s, t, a, L, copies=1, liars={3: inflate})[0]
    check("helpers.control_one_copy_takes_the_false_curve", float(np.max(np.abs(p1 / p0 - 1))) > 1e-6,
          "with no second copy nothing outvotes it: copies (ASSUMED 2) is what checks")

    N = 10_000
    s = rng.integers(0, 3, N)
    t = (s + rng.integers(1, 3, N)) % 3
    p = ref_prices()
    grid = np.linspace(0.98, 1.02, 20)
    L = (p[s] / p[t]) * grid[rng.integers(0, 20, N)]
    a = (rng.integers(1, 10**6, N) / p[s] * 1e-6).astype(np.int64) + 1
    cv, rp = helper_sums(s, t, a, L)
    check("work.steps_not_bidders", rp.steps <= 6 * 20, dict(bids=N, steps=rp.steps))
    rel, ex, fl = same(s, t, a, L)
    check("work.same_on_a_price_grid", ex == 0 and fl == 0 and rel <= 1e-12)

    out = {}
    for sc in (False, True):
        bal = {"eu": [0, 20_000 * D, 0], "us": [10_000 * D, 0, 0], "bt": [0, 0, 10**8], "payer": [20_000 * D, 0, 0]}
        c = default_counter({k: list(v) for k, v in bal.items()}, sum_clear=sc)
        c.quote(USD, EUR, 600 * D)
        c.convert("payer", USD, EUR, 12_000 * D)
        c.book.commit("eu", EUR, USD, 11_800 * D)
        c.book.commit("us", USD, EUR, 100 * D)
        c.book.commit("bt", BTC, USD, 5_000_000)
        p, nets, _ = c.auction()
        out[sc] = (list(p), nets, list(c.ccap.pos["counter"]), len(c.sum_reports))
    check("counter.same_prices", np.allclose(out[False][0], out[True][0], rtol=1e-12, atol=0),
          dict(off=out[False][0], on=out[True][0]))
    check("counter.same_nets", out[False][1] == out[True][1])
    check("counter.same_system_fill", out[False][2] == out[True][2])
    check("counter.reports_each_clearing", out[True][3] >= 1 and out[False][3] == 0, out[True][3])

    tm = {}
    for N in (10, 100, 1000, 10_000, 100_000):
        s, t, a, L = book(rng, N)
        x, y = [], []
        for i in range(5):
            for arm in ((0, 1) if i % 2 == 0 else (1, 0)):
                q0 = time.perf_counter()
                (clear if arm == 0 else clear_sum)(s, t, a, L)
                (x if arm == 0 else y).append(time.perf_counter() - q0)
        tm[N] = dict(every_bid_ms=round(float(np.median(x)) * 1e3, 2), sum_ms=round(float(np.median(y)) * 1e3, 2))
    check("timing.recorded", True, tm)

    n_ok = sum(r["pass"] for r in RES)
    secs = round(time.time() - t0, 1)
    print(f"{n_ok}/{len(RES)} pass, {secs} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": n_ok, "of": len(RES), "seconds": secs, "timing_ms_by_bids": tm,
               "basis": "MEASURED, 2-core cloud container", "checks": RES}, open(OUT, "w"), indent=1)
    sys.exit(0 if n_ok == len(RES) else 1)

if __name__ == "__main__":
    main()
