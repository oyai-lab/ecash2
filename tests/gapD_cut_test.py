import json
import os
import random
import statistics
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import (AuctionRecord, Counter, clear, cut_back, default_counter, ref_prices, settle, units,
                             verify_record)

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "cut_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def book(rng, N, pairs=3, skew=0.0):

    if pairs == 1:
        s = rng.integers(0, 2, N)
        t = 1 - s
    else:
        s = rng.integers(0, 3, N)
        t = (s + rng.integers(1, 3, N)) % 3
    if skew and N:
        s = np.where(rng.random(N) < skew, 0, s)
        t = np.where(s == t, (s + 1) % 3 if pairs > 1 else 1 - s, t)
    p = ref_prices()
    a = (rng.integers(1, 10**6, N) / p[s] * 1e-6 * rng.choice([1, 100, 10_000], N)).astype(np.int64) + 1
    L = p[s] / p[t] * (1 + rng.uniform(-0.03, 0.01, N))
    L[rng.random(N) < 0.2] = np.nan
    b = np.array([f"w{k}" for k in rng.integers(0, max(1, N // 3), N)]) if N else np.array([], str)
    if N:
        b[rng.random(N) < 0.05] = "counter"
        L[b == "counter"] = np.nan
    return b, s, t, a, L

def residual(s, t, a, p, ex, n=3):
    q = units(p)
    r = [0] * n
    for i, j, x, e in zip(s.tolist(), t.tolist(), a.tolist(), ex.tolist()):
        if e:
            r[i] += int(x)
            r[j] -= int(x) * q[i] // q[j]
    return r

def main():
    t0 = time.time()
    check("off_in_Params", Params().auction_cut_back is False)
    check("on_in_intro126", default_params().auction_cut_back is True)
    check("earlier_intro126", Params(**seed_preset("intro126", auction_cut_back=False)).auction_cut_back is False)
    check("needs_funded_counter", refused(auction_cut_back=True) is not None, refused(auction_cut_back=True))
    check("bool_only", refused(funded_counter=True, auction_cut_back=1) is not None)
    from ecash2.desk import Desk
    lab = Lab(default_params(), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.cut is True)
    try:
        Counter(lay_off=True, currency_cap_usd=10_000.0, residual_cap_usd=1000.0, cut_back=True)
        check("not_with_residual_capacity", False)
    except ValueError as e:
        check("not_with_residual_capacity", "cut_back" in str(e), e)

    rng = np.random.default_rng(583)
    st = dict(books=0, untouched_ok=0, within_ok=0, balanced_ok=0, heavy_books=0, cut_books=0, marginal_ok=0,
              one_pair=0)
    for i in range(300):
        N = int(rng.choice([0, 1, 2, 5, 20, 100, 500]))
        one = i % 3 == 0
        b, s, t, a, L = book(rng, N, pairs=1 if one else 3, skew=0.0 if i % 2 else 0.4)
        p, _, ex = clear(s, t, a, L)
        ac = np.array(cut_back(b, s, t, a, L, p, ex), np.int64) if N else a
        st["books"] += 1
        never = (b == "counter") | np.isnan(L) | ~ex if N else np.zeros(0, bool)
        st["untouched_ok"] += bool(np.all(ac[never] == a[never])) if N else 1
        st["within_ok"] += bool(np.all((ac >= 0) & (ac <= a))) if N else 1
        r0, r1 = residual(s, t, a, p, ex), residual(s, t, ac, p, ex)
        q = units(p)
        heavy = any(abs(x) * q[c] > 10**6 * q[0] for c, x in enumerate(r0))
        st["heavy_books"] += heavy
        st["cut_books"] += bool(np.any(ac != a)) if N else 0

        reachable = unreached = 0
        for c in range(3):
            if r1[c] == 0:
                continue
            side = (s == c) if r1[c] > 0 else (t == c)
            if np.any(side & ex & ~never & (ac > 0)):
                reachable += abs(r1[c]) * q[c]
            else:
                unreached += abs(r1[c]) * q[c]
        ok = reachable <= unreached + (N + 1) * max(q)
        st["balanced_ok"] += ok
        if one and N:
            st["one_pair"] += 1
            rate = np.array([q[i] / q[j] for i, j in zip(s.tolist(), t.tolist())])
            m = rate / L
            good = True
            for side in (s == 0, s == 1):
                el = side & ex & ~never
                cutk = np.flatnonzero(el & (ac < a))
                whole = np.flatnonzero(el & (ac == a))
                if len(cutk) and len(whole) and m[cutk].max() > m[whole].min() + 1e-12:
                    good = False
            st["marginal_ok"] += good
    check("books.system_and_market_never_cut", st["untouched_ok"] == st["books"], st)
    check("books.cut_within_bid", st["within_ok"] == st["books"])
    check("books.left_unbalanced_rounding_only", st["balanced_ok"] == st["books"])
    check("books.some_heavy_some_cut", st["heavy_books"] > 20 and st["cut_books"] > 20,
          dict(heavy=st["heavy_books"], cut=st["cut_books"]))
    check("books.one_pair_marginal_cut_first", st["marginal_ok"] == st["one_pair"],
          dict(one_pair=st["one_pair"], ok=st["marginal_ok"]))
    b, s, t, a, L = book(np.random.default_rng(1), 50)
    L[:] = np.nan
    b[:] = "m"
    p, _, ex = clear(s, t, a, L)
    check("books.market_only_nothing_cut", cut_back(b, s, t, a, L, p, ex) == a.tolist())

    def run(on, **kw):
        r = random.Random(5)
        who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(40)}
        c = default_counter({k: list(v) for k, v in who.items()}, cut_back=on, record_check=True, **kw)
        c.quote(USD, EUR, 600 * D)
        p0 = ref_prices()
        com = {}
        for w in who:
            si = r.choice([USD, USD, USD, EUR])
            ti = EUR if si == USD else USD
            amt = r.randrange(1, 2000) * D
            com[w] = (c.book.commit(w, si, ti, amt, p0[si] / p0[ti] * (1 + r.uniform(-0.03, 0.005)))[0], si, ti, amt)
        c.auction()
        return c, who, com

    off, _, _ = run(False)
    on, who, com = run(True, round_atomic=True)
    sz = on.last.sized[0]
    sys_c = sz[0]
    check("counter.band_edge_reached", abs(on.posted[EUR] / ref_prices()[EUR] - 1.02) < 1e-6, list(on.posted))
    check("counter.system_order_fills_in_full", on.last.bought.get(sys_c, 0) > 0 and sz[4] == 600 * D,
          dict(sized=sz[3:], bought=on.last.bought.get(sys_c)))
    check("counter.residual_order_rounding_only", all(abs(x) <= 50 for x in on.last.counter),
          dict(on=on.last.counter, off=off.last.counter))
    check("counter.off_holds_the_imbalance", abs(off.last.counter[USD]) > 100 * D, off.last.counter)
    n_on, n_off = on._net_now(), off._net_now()
    check("counter.long_currency_closed_whole", abs(n_on[USD]) <= 50 and n_off[USD] > 100 * D,
          dict(on=n_on, off=n_off, left_on_EUR_is_the_rate_move_loss=n_on[EUR]))
    check("counter.some_bids_cut", len(on.last.cut) >= 1, len(on.last.cut))

    rec = on.last.record
    check("record.holds_with_cut", on.last.record_ok and rec.cut is not None, on.last.record_why)
    bad = list(rec.cut)
    k = next(i for i, (x, o) in enumerate(zip(bad, rec.bids)) if x and o[1] != "counter" and o[5] is not None)
    bad[k] -= 1
    rec2 = AuctionRecord(rec.ref, rec.bids, rec.prices, rec.bought, rec.nets, rec.counter, rec.clearing, tuple(bad))
    check("record.refused_cut_moved", verify_record(rec2) == "the cut back differs", verify_record(rec2))
    rec3 = AuctionRecord(rec.ref, rec.bids, rec.prices, rec.bought, rec.nets, rec.counter, rec.clearing, None)
    check("record.refused_cut_left_out", verify_record(rec3) is not None, verify_record(rec3))

    cut_by = {c: (amt, got) for c, amt, got in on.last.cut}
    ok, n = True, 0
    for w, (c, si, ti, amt) in com.items():
        if c in cut_by:
            n += 1
            sold = cut_by[c][1]
            ok &= on.funds.bal[w][si] == who[w][si] - sold and on.funds.bal[w][ti] == who[w][ti] + on.last.bought[c]
    check("funds.cut_lock_back_less_cut_sold", ok and n >= 1, n)

    base = run(True, sum_clear=True)[0]
    hel = run(True, sum_clear=True, helper_settle=True)[0]
    check("with.helper_settle_same_nets", hel.last.nets == base.last.nets and hel.last.record_ok
          and not hel.help_reports[-1].wrong, hel.last.record_why)
    hid = run(True, hidden=True, round_atomic=True)[0]
    check("with.hidden_funds", hid.last.record_ok and hid.last.nets == on.last.nets)

    times = {False: [], True: []}
    for r in range(8):
        for o in ((False, True) if r % 2 == 0 else (True, False)):
            rr = random.Random(4000 + r)
            ww = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(60)}
            c = default_counter({k: list(v) for k, v in ww.items()}, sum_clear=True, cut_back=o)
            c.quote(USD, EUR, 600 * D)
            p0 = ref_prices()
            for w in ww:
                si = rr.choice([USD, USD, EUR, BTC])
                ti = (si + rr.randrange(1, 3)) % 3
                c.book.commit(w, si, ti, rr.randrange(1, 2_000) * (D if si != BTC else 1_000),
                              p0[si] / p0[ti] * (1 + rr.uniform(-0.03, 0.005)))
            t1 = time.perf_counter()
            c.auction()
            times[o].append(time.perf_counter() - t1)
    o0, o1 = statistics.median(times[False]), statistics.median(times[True])
    bb = book(np.random.default_rng(9), 2000, skew=0.4)
    pp, _, ee = clear(*bb[1:])
    cs = []
    for _ in range(5):
        t1 = time.perf_counter()
        cut_back(*bb, pp, ee)
        cs.append(time.perf_counter() - t1)
    check("timing.measured", True, dict(auction_ms_off=round(o0 * 1e3, 1), auction_ms_on=round(o1 * 1e3, 1),
                                        ratio=round(o1 / o0, 3), rounds=8, bids=60,
                                        cut_back_2000_bids_ms=round(statistics.median(cs) * 1e3, 1)))
    TIMING.update(auction_ms_off=o0 * 1e3, auction_ms_on=o1 * 1e3, ratio=o1 / o0,
                  cut_back_2000_ms=statistics.median(cs) * 1e3)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_cut_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
