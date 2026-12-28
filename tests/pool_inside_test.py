import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2.core import (H, Params, Roster, head_seed, lot_bound, node_key, seed_distinct,
                         seed_preset)
from ecash2.pools import TierPools
import tier_pools_test as tpt

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "pool_inside_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def merged_seed_distinct(P, r, head, e):

    seed = head_seed(P, head, r)
    t, i, pool = r.tier_pools.pool_for(P, r, head, e, seed)
    reg = r.bls[e] if e < len(r.bls) else {}
    nodes, blss, out = set(), set(), []
    for s in r.draw_iter("signers", seed, e, lot_before=lot_bound(P, r, head)):
        if s not in pool:
            continue
        k, b = node_key(r, e, s), reg.get(s)
        if k is None or k.lower() in nodes or (b is not None and b in blss):
            continue
        nodes.add(k.lower())
        if b is not None:
            blss.add(b)
        out.append(s)
        if len(out) >= P.m + P.v:
            break
    return out

def t_params():
    check("params.default_off", Params().pool_inside is False)
    try:
        Params(**seed_preset("intro122", signers="v3933", pool_inside=True))
        check("params.needs_tier_pools", False)
    except ValueError as x:
        check("params.needs_tier_pools", "pool_inside" in str(x), x)

def scale():

    out = {}
    for n in (10_000, 100_000):
        r = Roster()
        r.epochs = [{f"s{i:06d}": "00" for i in range(n)}]
        pool = frozenset(f"s{i:06d}" for i in range(0, n, n // 160))
        res = {}
        for name, cd, kw in (("ranked_whole", False, {}), ("ranked_within", False, {"within": pool}),
                             ("counter_walk", True, {"within": pool}),
                             ("counter_inside", True, {"within": pool, "inside": True})):
            r.counter_draw = cd
            ts = []
            for j in range(5 if "whole" in name or "walk" in name else 30):
                r._ranked.clear()
                t = time.perf_counter()
                got = []
                for s in r.draw_iter("signers", H("bench", n, j), 0, **kw):
                    got.append(s)
                    if len(got) >= 160:
                        break
                ts.append((time.perf_counter() - t) * 1000)
            res[name] = round(statistics.median(ts), 2)
        out[n] = res
    return out

def run():
    t_params()
    P = tpt.PP()
    Pin = tpt.PP(pool_inside=True)
    lab, tp = tpt.make_lab(P)
    r = lab.roster
    e = r.current()
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    lowp = tp.layout(r, e)["pools"]["low"]

    diff = 0
    for s in tpt.slots(a.head, 60):
        r._ranked.clear()
        old = merged_seed_distinct(P, r, s, e)
        r._ranked.clear()
        if seed_distinct(P, r, s, e) != old:
            diff += 1
    check("same_ranked.tables_as_merged", diff == 0, f"{diff} of 60 differ")

    r.counter_draw = True
    diff = 0
    for s in tpt.slots(a.head, 40):
        r._ranked.clear()
        old = merged_seed_distinct(P, r, s, e)
        r._ranked.clear()
        if seed_distinct(P, r, s, e) != old:
            diff += 1
    check("same_counter.tables_as_merged", diff == 0, f"{diff} of 40 differ")

    used, bad, seen, moved, again = set(), 0, set(), 0, 0
    tp2 = TierPools(Pin, tpt.levels(Pin))
    tp2.account_tier = dict(tp.account_tier)
    for s in tpt.slots(a.head, 60):
        r._ranked.clear()
        tb = tpt.table(Pin, r, s)
        inside = [i for i, p in enumerate(lowp) if set(tb) <= p]
        if len(tb) != Pin.m + Pin.v or len(set(tb)) != len(tb) or len(inside) != 1:
            bad += 1
        else:
            used.add(inside[0])
        seen.update(tb)
        r._ranked.clear()
        again += tpt.table(Pin, r, s) == tb
        r._ranked.clear()
        moved += tpt.table(P, r, s) != tb
    check("inside.tables_in_one_pool", bad == 0, f"{bad} of 60")
    check("inside.both_pools_used", used == {0, 1}, used)
    check("inside.fixed_by_seed", again == 60, f"{again} of 60 the same from a cleared cache")
    tp.attach(r)
    same = 0
    for s in tpt.slots(a.head, 20):
        x = tp.pool_for(Pin, r, s, e, head_seed(Pin, s, r))[:2]
        y = tp2.pool_for(Pin, r, s, e, head_seed(Pin, s, r))[:2]
        same += x == y
    check("inside.fresh_object_same_pool", same == 20, f"{same} of 20")
    check("inside.every_pool_seat_drawn", seen == set().union(*lowp), f"{len(seen)} of {sum(map(len, lowp))}")
    check("inside.another_deal", moved > 50, f"{moved} of 60 tables differ from the whole-order walk (expected: a "
                                             "different deal of the same pool)")

    r.counter_draw = False
    lab2, _ = tpt.make_lab(Pin, seed=5)
    lab2.roster.counter_draw = True
    a2, b2 = lab2.open_account("a", 50_000_000), lab2.open_account("b", 0)
    t = time.time()
    try:
        a2.pay([{"payee": b2.account, "amount": 1_000_000}])
        a2.pay([{"payee": b2.account, "amount": 1_000_000}])
        ok = a2.head["index"] == 3 and getattr(a2, "accept_error", None) is None
        det = f"two payments {time.time() - t:.1f} s (MEASURED, attack a001 running beside it)"
    except Exception as x:
        ok, det = False, repr(x)
    check("pays.two_payments_counter_inside", ok, det)

    sc = scale()
    check("scale.draw_iter_ms", sc[100_000]["ranked_within"] < sc[100_000]["ranked_whole"] / 10 and
          sc[100_000]["counter_inside"] < sc[100_000]["counter_walk"] / 10,
          f"median ms for the first 160 seats (MEASURED): {sc}")
    return sc

if __name__ == "__main__":
    sc = run()
    npass = sum(x["pass"] for x in RES)
    print(f"{npass} of {len(RES)} pass in {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": npass, "of": len(RES), "seconds": round(time.time() - T0, 1), "scale_ms": sc,
               "basis": "MEASURED, one process on the 2-core lab while attack a001 ran on the same cores"},
              open(OUT, "w"), indent=1)
    sys.exit(0 if npass == len(RES) else 1)
