import json
import os
import random
import statistics
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import clear, default_counter, fills, ref_prices, settle
from ecash2.helpsettle import settle_helped

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "helper_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def book(rng, N):
    s = rng.integers(0, 3, N)
    t = (s + rng.integers(1, 3, N)) % 3
    p = ref_prices()
    a = (rng.integers(1, 10**6, N) / p[s] * 1e-6 * rng.choice([1, 100, 10_000], N)).astype(np.int64) + 1
    L = p[s] / p[t] * (1 + rng.uniform(-0.03, 0.03, N))
    L[rng.random(N) < 0.3] = np.nan
    b = np.array([f"w{k}" for k in rng.integers(0, max(1, N // 3), N)]) if N else np.array([], str)
    return b, s, t, a, L

def plain(b, s, t, a, L):
    p, _, ex = clear(s, t, a, L)
    nets, counter = settle(b, s, t, a, p, ex)
    return p, nets, counter, fills(s, t, a, p, ex)[1].tolist()

def same(b, s, t, a, L, **kw):
    p, nets, counter, bought = plain(b, s, t, a, L)
    n2, c2, b2, _, rep = settle_helped(b, s, t, a, L, p, **kw)
    return (n2 == nets and list(c2) == list(counter) and [int(x) for x in b2] == [int(x) for x in bought]), rep

def main():
    t0 = time.time()
    check("off_in_Params", Params().auction_helper_settle is False)
    check("on_in_intro126", default_params().auction_helper_settle is True)
    check("earlier_intro126",
          Params(**seed_preset("intro126", auction_helper_settle=False)).auction_helper_settle is False)
    check("needs_funded_counter", refused(auction_helper_settle=True) is not None, refused(auction_helper_settle=True))
    check("bool_only", refused(funded_counter=True, auction_helper_settle=1) is not None)
    from ecash2.desk import Desk
    lab = Lab(default_params(), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.helper_settle is True)

    rng = np.random.default_rng(584)
    ok, n = 0, 0
    for i in range(200):
        N = int(rng.choice([0, 1, 2, 5, 20, 100, 500, 2000]))
        good, rep = same(*book(rng, N))
        ok += good and not rep.wrong and not rep.redone
        n += 1
    check("same.200_books", ok == n, dict(books=n, same=ok))

    b, s, t, a, L = book(rng, 400)
    p = clear(s, t, a, L)[0]

    def wrong_fill(res):
        so, bo, ne = res
        k = next(i for i, x in enumerate(so) if x)
        bo = list(bo)
        bo[k] += 1
        return so, bo, ne

    def other_rate(res):
        so, bo, ne = res
        return so, [y * 101 // 100 for y in bo], ne

    def past_limit(res):
        so, bo, ne = res
        return [x if x else 1 for x in so], bo, ne

    def bad_nets(res):
        so, bo, ne = res
        ne = {w: list(v) for w, v in ne.items()}
        w = next(iter(ne))
        ne[w][0] += 1
        return so, bo, ne
    cases = dict(wrong_fill=wrong_fill, other_rate=other_rate, past_limit=past_limit, bad_nets=bad_nets,
                 malformed=lambda res: "nothing")
    for name, f in cases.items():
        good, rep = same(b, s, t, a, L, liars={3: f})
        check(f"refused.{name}", good and rep.wrong == [3] and rep.redone == [], dict(wrong=rep.wrong,
                                                                                    redone=rep.redone))
    good, rep = same(b, s, t, a, L, liars={3: wrong_fill, 4: wrong_fill})
    check("all_lie.consensus_settles_share_itself", good and 3 in rep.redone and set(rep.wrong) == {3, 4},
          dict(wrong=rep.wrong, redone=rep.redone))

    res = {}
    for on in (False, True):
        r = random.Random(77)
        who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(30)}
        c = default_counter({k: list(v) for k, v in who.items()}, sum_clear=True, helper_settle=on)
        c.quote(USD, EUR, 600 * D)
        for w in who:
            si = r.randrange(3)
            ti = (si + r.randrange(1, 3)) % 3
            c.book.commit(w, si, ti, r.randrange(1, 2_000) * (D if si != BTC else 1_000))
        c.auction()
        res[on] = ({w: list(v) for w, v in c.funds.bal.items()}, list(c.posted), len(c.help_reports))
    check("counter.same_as_off", res[True][:2] == res[False][:2] and res[True][2] == 1, res[True][2])

    times = {False: [], True: []}
    for r in range(8):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            rr = random.Random(4000 + r)
            who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(60)}
            c = default_counter({k: list(v) for k, v in who.items()}, sum_clear=True, helper_settle=on)
            for w in who:
                si = rr.randrange(3)
                ti = (si + rr.randrange(1, 3)) % 3
                c.book.commit(w, si, ti, rr.randrange(1, 2_000) * (D if si != BTC else 1_000))
            t1 = time.perf_counter()
            c.auction()
            times[on].append(time.perf_counter() - t1)
    off, on_ = statistics.median(times[False]), statistics.median(times[True])

    bb = book(np.random.default_rng(9), 2000)
    pp = clear(*bb[1:])[0]
    st, sh = [], []
    for _ in range(5):
        t1 = time.perf_counter()
        plain(*bb)
        st.append(time.perf_counter() - t1)
        t1 = time.perf_counter()
        settle_helped(*bb, pp)
        sh.append(time.perf_counter() - t1)
    check("timing.measured", True, dict(auction_ms_off=round(off * 1e3, 2), auction_ms_on=round(on_ * 1e3, 2),
                                        ratio=round(on_ / off, 3), rounds=8, bids=60,
                                        clear_and_settle_2000_bids_ms=round(statistics.median(st) * 1e3, 1),
                                        helper_settle_2000_bids_ms=round(statistics.median(sh) * 1e3, 1)))
    TIMING.update(auction_ms_off=off * 1e3, auction_ms_on=on_ * 1e3, ratio=on_ / off,
                  clear_and_settle_2000_ms=statistics.median(st) * 1e3, helper_settle_2000_ms=statistics.median(sh) * 1e3)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_helper_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
