import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import (Lab, Params, Refused, seed_preset, signer_places, verifier_places,
                         stake_share)
from ecash2.pools import Level, TierPools

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "tier_nested_test.json")
LOW, HIGH = 180, 180

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PN(nested=True, share=False, **more):
    kw = dict(tier_pools=True, tier_nested=nested, committee_share_small=share, call_timeout=60.0)
    kw.update(more)
    return Params(**seed_preset("intro122", signers="v3933", **kw))

def levels(P):
    k = stake_share(P)
    return [Level("low", 20_000_000, int(20_000_000 / k)), Level("high", 40_000_000, int(40_000_000 / k))]

def make_lab(P, low=LOW, high=HIGH, size=12, seed=11):
    lab = Lab(P, seats=low + high, seed=seed)
    r = lab.roster
    for c in lab.checkers[:low]:
        r.stake[c.seat] = 20_000_000
    for c in lab.checkers[low:]:
        r.stake[c.seat] = 40_000_000
    r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    tp = TierPools(P, levels(P), committee_size=size).attach(r)
    return lab, tp

def table(P, roster, head):
    return list(signer_places(P, roster, head)) + list(verifier_places(P, roster, head))

def slots(head, k):
    out = []
    for i in range(k):
        h = dict(head)
        h["index"] = head["index"] + i
        out.append(h)
    return out

def t_params():
    P0 = Params()
    check("params.off_by_default", P0.tier_nested is False and P0.committee_share_small is False)
    for nm in ("tier_nested", "committee_share_small"):
        try:
            Params(**seed_preset("intro122", signers="v3933", **{nm: True}))
            check(f"params.{nm}_needs_tier_pools", False)
        except ValueError as e:
            check(f"params.{nm}_needs_tier_pools", nm in str(e), e)

def own_tiers(tp, r, e):
    return {s: t for s, (t, _) in tp.layout(r, e)["seat"].items()}

def t_layout():
    lab, tp = make_lab(PN(False))
    r, e = lab.roster, lab.roster.current()
    own = own_tiers(tp, r, e)
    lp = tp.layout(r, e)["pools"]["low"]
    check("off.low_pools_low_only", lp and all(own[s] == "low" for p in lp for s in p), [len(p) for p in lp])

    lab, tp = make_lab(PN())
    r, e = lab.roster, lab.roster.current()
    lay = tp.layout(r, e)
    own = own_tiers(tp, r, e)
    lp, hp = lay["pools"]["low"], lay["pools"]["high"]
    lows = {s for p in lp for s in p}
    check("nested.low_pools_hold_high_seats", sum(own[s] == "high" for s in lows) == HIGH and
          sum(own[s] == "low" for s in lows) == LOW, [len(p) for p in lp])
    check("nested.high_pools_high_only", hp and all(own[s] == "high" for p in hp for s in p), [len(p) for p in hp])
    mem = lay["member"]
    check("nested.one_pool_per_tier_served",
          all(set(mem[s]) == ({"low", "high"} if own[s] == "high" else {"low"}) for s in own) and
          all(sum(s in p for p in lp) == 1 for s in lows), len(mem))
    check("nested.own_tier_unchanged", sum(t == "high" for t in own.values()) == HIGH and
          sum(t == "low" for t in own.values()) == LOW)
    return lab, tp

def t_tables(lab, tp):
    P, r, e = lab.P, lab.roster, lab.roster.current()
    own = own_tiers(tp, r, e)
    lay = tp.layout(r, e)
    a = lab.open_account("a", 50_000_000)
    h = lab.open_account("h", 50_000_000, tier="high")
    bad, highs = 0, 0
    for s in slots(a.head, 30):
        tb = table(P, r, s)
        if len(tb) != P.m + P.v or len(set(tb)) != len(tb) or \
                sum(set(tb) <= p for p in lay["pools"]["low"]) != 1:
            bad += 1
        highs += sum(own[x] == "high" for x in tb)
    check("tables.low_inside_one_low_pool", bad == 0, f"{bad} of 30")
    check("tables.low_tables_hold_high_seats", highs > 0, f"{highs} high places in 30 low tables")
    badh = sum(any(own[x] != "high" for x in table(P, r, s)) for s in slots(h.head, 15))
    check("tables.high_tables_high_only", badh == 0, f"{badh} of 15")
    return a

def t_small():

    for arm, nested in (("off", False), ("on", True)):
        lab, tp = make_lab(PN(nested), low=0, high=180)
        P, r = lab.P, lab.roster
        try:
            a = lab.open_account("a", 50_000_000)
            b = lab.open_account("b", 0)
            tb = table(P, r, a.head)
            got = ("drawn", len(tb), all(tp.seat_tier(r, r.current(), x) == "high" for x in tb))
        except Refused as y:
            got = ("refused", str(y)[:80])
        if arm == "off":
            check("small.off_low_refused", got[0] == "refused" and "no pool" in got[1], got)
        else:
            check("small.on_low_drawn_from_high", got[0] == "drawn" and got[1] == P.m + P.v and got[2], got)
            t = time.time()
            try:
                a.pay([{"payee": b.account, "amount": 1_000_000}])
                ok = a.head["index"] == 2 and getattr(a, "accept_error", None) is None
                det = f"one payment {time.time() - t:.1f} s (MEASURED)"
            except Exception as x:
                ok, det = False, repr(x)[:300]
            check("small.on_low_pays", ok, det)

            try:
                hh = lab.open_account("hh", 50_000_000, tier="high")
                cc = hh.pay([{"payee": b.account, "amount": 2_000_000}])
                ca = a.pay([{"payee": b.account, "amount": 3_000_000}])
                both = set(cc.sigs) & set(ca.sigs)
                by = {c.seat: c for c in lab.checkers}
                one = [x for x in both if len(by[x].open) >= 2 and by[x].exposure() > 0]
                ok2, det2 = bool(both) and len(one) == len(both), f"{len(one)} of {len(both)} seats on both tiers' " \
                    f"payments hold both in one exposure"
            except Exception as x:
                ok2, det2 = False, repr(x)[:300]
            check("small.one_allowance_state_across_tiers", ok2, det2)

def t_toll():
    out = {}
    for arm, nested in (("off", False), ("on", True)):
        lab, tp = make_lab(PN(nested, toll_net=True))
        r, e = lab.roster, lab.roster.current()
        from ecash2.core import node_key
        own = {node_key(r, e, x): t for x, t in own_tiers(tp, r, e).items()}
        body = {"new_head": {"account": "x", "index": 1}, "fee": 1_000_000, "key": "b1"}
        try:
            res = lab.toll_net_epoch(e, [body]) if hasattr(lab, "toll_net_epoch") else None
        except Exception as y:
            res = ("error", repr(y)[:200])
        if isinstance(res, dict):
            low = res.get("by_tier", {}).get("low", {}).get("shares", {})
            out[arm] = {"low_paid_low": sum(own.get(s) == "low" for s in low),
                        "low_paid_high": sum(own.get(s) == "high" for s in low)}
        else:
            out[arm] = res
    ok = isinstance(out.get("off"), dict) and isinstance(out.get("on"), dict) and \
        out["off"]["low_paid_high"] == 0 and out["on"]["low_paid_high"] > 0 and out["on"]["low_paid_low"] > 0
    check("toll.low_tier_shared_with_high_when_nested", ok, out)

def t_committees(tp, r):
    e = r.current()
    own = own_tiers(tp, r, e)
    cs = tp.committees(r, e)
    check("committees.own_tier_as_before",
          all(own[s] == "high" for s in cs["node"]) and
          all(own[s] == t.split(":")[1] for t, c in cs.items() if t.startswith("account:") for s in c),
          {k: len(v) for k, v in cs.items()})
    allm = [s for c in cs.values() for s in c]
    check("committees.no_seat_on_two", len(allm) == len(set(allm)))

def t_share():

    sz = {"node": 100, "high": 100, "low": 20}
    res = {}
    lab, _ = make_lab(PN(False), size=sz)
    r, e = lab.roster, lab.roster.current()
    for arm, share in (("off", False), ("on", True)):
        tp = TierPools(PN(False, share=share), levels(lab.P), committee_size=sz)
        cs = tp.committees(r, e)
        res[arm] = (cs, tp.committee(r, "account:high", e), tp.counts.get("shared", 0))
    cs0, ah0, _ = res["off"]
    cs1, ah1, nsh = res["on"]
    check("share.off_short_decides_nothing", ah0 is None and len(cs0["account:high"]) == 80,
          {k: len(v) for k, v in cs0.items()})
    both = set(cs1["node"]) & set(cs1["account:high"])
    check("share.on_filled_from_seats_on_another", ah1 is not None and len(ah1) == 100 and len(both) == 20 and nsh == 20,
          (len(ah1 or []), len(both), nsh))
    check("share.on_free_seats_first", set(cs0["account:high"]) <= set(cs1["account:high"]))
    check("share.node_and_low_unchanged", cs0["node"] == cs1["node"] and cs0["account:low"] == cs1["account:low"])
    tpa = TierPools(PN(False, share=True), levels(lab.P), committee_size=12)
    tpb = TierPools(PN(False, share=False), levels(lab.P), committee_size=12)
    check("share.enough_seats_same_draw", tpa.committees(r, e) == tpb.committees(r, e) and
          tpa.counts.get("shared", 0) == 0)

def t_bench(lab, a):
    P, r = lab.P, lab.roster
    Poff = PN(False)
    ts = {"on": [], "off": []}
    for s in slots(a.head, 90)[30:]:
        for arm, PX in (("on", P), ("off", Poff)):
            r._ranked.clear()
            t = time.perf_counter()
            try:
                table(PX, r, s)
            except Refused:
                pass
            ts[arm].append((time.perf_counter() - t) * 1000)
    med = {k: round(statistics.median(v), 3) for k, v in ts.items()}
    p95 = {k: round(sorted(v)[int(0.95 * len(v))], 3) for k, v in ts.items()}
    check("bench.draw_ms", True, f"median {med}, p95 {p95} ms a table, first draw (MEASURED, 2-core)")
    return med, p95

def run():
    t_params()
    lab, tp = t_layout()
    a = t_tables(lab, tp)
    t_committees(tp, lab.roster)
    t_small()
    t_toll()
    t_share()
    return t_bench(lab, a)

if __name__ == "__main__":
    med, p95 = run()
    npass = sum(x["pass"] for x in RES)
    print(f"{npass} of {len(RES)} pass in {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": npass, "of": len(RES), "seconds": round(time.time() - T0, 1),
               "draw_ms_median": med, "draw_ms_p95": p95,
               "basis": "MEASURED, one process, 2-core cloud container; lab sizes ASSUMED"}, open(OUT, "w"), indent=1)
    sys.exit(0 if npass == len(RES) else 1)
