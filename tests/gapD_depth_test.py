import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params
from ecash2.exchange import Counter, DepthRule, SHADOW_UNIT, default_counter, ref_prices

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "depth_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def eur_usd_book(c, usd_each, n, limit_off=0.005, market=False):

    p = c.posted
    r_eu = p[EUR] / p[USD]
    ops = []
    for k in range(n):
        eur = int(usd_each / 1.08 * D)
        ops.append(c.book.commit(f"e{k}", EUR, USD, eur, None if market else r_eu * (1 - limit_off)))
        ops.append(c.book.commit(f"u{k}", USD, EUR, int(usd_each * D), None if market else (1 / r_eu) * (1 - limit_off)))
    return ops if c.akey is None else ()

def main():
    t0 = time.time()
    check("off_in_Params", Params().counter_depth_limit is False)
    check("off_in_intro126", default_params().counter_depth_limit is False)
    check("needs_funded_counter", refused(counter_depth_limit=True) is not None, refused(counter_depth_limit=True))
    check("bool_only", refused(funded_counter=True, counter_depth_limit=1) is not None)
    from ecash2.desk import Desk
    lab = Lab(default_params(counter_depth_limit=True), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", isinstance(Desk(lab).counter.depth, DepthRule))

    c = Counter(depth_follow=DepthRule())
    c.auction(eur_usd_book(c, 100_000, 20))
    lim = c.depth_limits
    check("rises.pair_with_depth", abs(lim[(USD, EUR)] - 0.1 * 4_000_000) < 50, lim[(USD, EUR)])
    check("rises.pair_without_keeps_floor", lim[(USD, BTC)] == 10_000.0 and lim[(EUR, BTC)] == 10_000.0)
    check("rises.allowance_cap_moved", c.allow.cap[(USD, EUR)] == lim[(USD, EUR)])
    m = Counter(depth_follow=DepthRule())
    m.auction(eur_usd_book(m, 100_000, 20, market=True))
    check("rises.market_bids_add_none", m.depth_limits[(USD, EUR)] == 10_000.0, m.depth_limits[(USD, EUR)])
    o = Counter(depth_follow=DepthRule())
    o.auction(eur_usd_book(o, 100_000, 20, limit_off=0.05))
    check("rises.outside_band_adds_none", o.depth_limits[(USD, EUR)] == 10_000.0, o.depth_limits[(USD, EUR)])
    s = default_counter({f"{x}{k}": [10**7 * D, 10**7 * D, 10**10] for x in "eu" for k in range(20)},
                        depth_follow=DepthRule())
    s.quote(USD, EUR, 600 * D)
    eur_usd_book(s, 1_000, 20, market=True)
    s.auction()
    check("rises.system_bid_adds_none", s.depth_limits[(USD, EUR)] == 10_000.0 and bool(s.last.sized),
          s.depth_limits[(USD, EUR)])

    seq = []
    for k in range(5):
        c.auction()
        seq.append(round(c.depth_limits[(USD, EUR)]))
    check("window.mean_then_back_to_floor", seq[:3] == [round(0.1 * 4_000_000 / 2), round(0.1 * 4_000_000 / 3),
                                                        round(0.1 * 4_000_000 / 4)] and seq[3:] == [10_000, 10_000],
          seq)

    big = Counter(depth_follow=DepthRule())
    big.auction(eur_usd_book(big, 10_000_000, 50))
    check("ceiling.held", big.depth_limits[(USD, EUR)] == 1_000_000.0, big.depth_limits[(USD, EUR)])

    labb = Lab(Params(n=5, m=7, v=5, u=4, funded_counter=True, counter_limits=True, counter_depth_limit=True),
               seats=40, seed=7, stake=200_000_000)
    db = Desk(labb)
    cb = db.counter
    cap0, lim0 = cb.limits.cap, cb.limits.limit_usd
    for k in range(20):
        cb.funds.bal[f"e{k}"] = [0, 10**6 * D, 0]
        cb.funds.bal[f"u{k}"] = [10**6 * D, 0, 0]
    eur_usd_book(cb, 100_000, 20)
    cb.auction()
    check("board.round_cap_follows", abs(cb.limits.cap - 400_000) <= 2 and cb.limits.limit_usd == cb.limits.cap * 5 / 40,
          dict(cap_before=cap0, cap=cb.limits.cap, node_limit_before=lim0, node_limit=cb.limits.limit_usd))
    row = cb.limits.cert.row(next(iter(cb.limits.nodes)), None)
    check("board.certificate_carries_it", row[USD] == int(cb.limits.limit_usd * D), (row, cb.limits.limit_usd))

    sh = Counter(nodes=[f"n{k}" for k in range(4)], depth_follow=DepthRule())
    sh.auction(eur_usd_book(sh, 100_000, 20))
    check("shadow.floor_follows", sh.shadow.floor_pair[(USD, EUR)] == int(sh.depth_limits[(USD, EUR)] * SHADOW_UNIT)
          and sh.shadow.cap[(USD, EUR)] >= sh.shadow.floor_pair[(USD, EUR)], sh.shadow.cap[(USD, EUR)])

    times = {False: [], True: []}
    for r in range(8):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            rng = random.Random(3000 + r)
            who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(60)}
            cc = default_counter({k: list(v) for k, v in who.items()}, depth_follow=DepthRule() if on else None)
            pr = ref_prices()
            for w in who:
                si = rng.randrange(3)
                ti = (si + rng.randrange(1, 3)) % 3
                cc.book.commit(w, si, ti, rng.randrange(1, 2_000) * (D if si != BTC else 1_000),
                               pr[si] / pr[ti] * (1 - rng.uniform(-0.01, 0.01)))
            t1 = time.perf_counter()
            cc.auction()
            times[on].append(time.perf_counter() - t1)
    off, on_ = statistics.median(times[False]), statistics.median(times[True])
    check("timing.measured", True, dict(auction_ms_off=round(off * 1e3, 2), auction_ms_on=round(on_ * 1e3, 2),
                                        ratio=round(on_ / off, 3), rounds=8, bids=60))
    TIMING.update(auction_ms_off=off * 1e3, auction_ms_on=on_ * 1e3, ratio=on_ / off)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_depth_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
