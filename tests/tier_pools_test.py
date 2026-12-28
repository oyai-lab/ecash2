import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import (Lab, Params, Refused, seed_preset, signer_places, verifier_places,
                         stake_share)
from ecash2.pools import Level, TierPools, lab_levels

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "tier_pools_test.json")
LOW, HIGH = 340, 180

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PP(on=True, **more):

    more.setdefault("call_timeout", 60.0)
    return Params(**seed_preset("intro122", signers="v3933", tier_pools=on, **more))

def levels(P):
    k = stake_share(P)
    return [Level("low", 20_000_000, int(20_000_000 / k)), Level("high", 40_000_000, int(40_000_000 / k))]

def table(P, roster, head):
    return list(signer_places(P, roster, head)) + list(verifier_places(P, roster, head))

def slots(head, k):
    return [dict(head, index=head["index"] + j) for j in range(k)]

def make_lab(P, seed=3):
    lab = Lab(P, seats=LOW + HIGH, seed=seed)
    r = lab.roster

    for c in lab.checkers[:LOW]:
        r.stake[c.seat] = 22_000_000
    for c in lab.checkers[LOW:]:
        r.stake[c.seat] = 40_000_000
    r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    tp = TierPools(P, levels(P), committee_size=40).attach(r)
    return lab, tp

def t_params():
    check("params.default_off", Params().tier_pools is False)
    try:
        Params(**seed_preset("intro122", signers="v3933", tier_pools=True, distinct_nodes=False))
        check("params.needs_distinct_nodes", False)
    except ValueError as e:
        check("params.needs_distinct_nodes", "tier_pools" in str(e), e)
    P = PP()
    k = stake_share(P)
    try:
        TierPools(P, [Level("low", 20_000_000, int(20_000_000 / k) + 10_000)])
        check("params.stake_must_cover_cap", False)
    except ValueError as e:
        check("params.stake_must_cover_cap", "does not cover" in str(e), e)
    try:
        TierPools(P, levels(P), pool_size=P.m + P.v - 1)
        check("params.pool_at_least_m_plus_v", False)
    except ValueError as e:
        check("params.pool_at_least_m_plus_v", "m + v" in str(e), e)
    lv = lab_levels(P)
    check("params.lab_levels_sized", all(x.min_stake >= k * x.cap for x in lv),
          [(x.name, x.min_stake, x.cap) for x in lv])

def run():
    t_params()
    P = PP()
    t = time.time()
    lab, tp = make_lab(P)
    print(f"lab of {LOW + HIGH} seats made in {time.time() - t:.1f} s", flush=True)
    r = lab.roster
    e = r.current()
    lay = tp.layout(r, e)
    sizes = {t: [len(p) for p in ps] for t, ps in lay["pools"].items()}
    allp = [s for ps in lay["pools"].values() for p in ps for s in p]
    check("layout.sizes", sizes == {"low": [170, 170], "high": [180]}, sizes)
    check("layout.disjoint", len(allp) == len(set(allp)) == LOW + HIGH, len(allp))

    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    h = lab.open_account("h", 50_000_000, tier="high")
    lowp = lay["pools"]["low"]
    used, bad, n = set(), 0, 0
    for s in slots(a.head, 60):
        tb = table(P, r, s)
        n += 1
        inside = [i for i, p in enumerate(lowp) if set(tb) <= p]
        if len(tb) != P.m + P.v or len(set(tb)) != len(tb) or len(inside) != 1:
            bad += 1
        else:
            used.add(inside[0])
    check("tables.low_one_pool", bad == 0, f"{bad} of {n} tables not inside exactly one low pool")
    check("tables.low_both_pools_used", used == {0, 1}, used)
    hp = lay["pools"]["high"][0]
    badh = sum(not set(table(P, r, s)) <= hp for s in slots(h.head, 20))
    check("tables.high_pool", badh == 0, f"{badh} of 20 outside the high pool")

    tp2 = TierPools(P, levels(P))
    tp2.account_tier = dict(tp.account_tier)
    from ecash2.core import head_seed, seed_distinct
    same = sum(tp.pool_for(P, r, s, e, head_seed(P, s, r))[:2] == tp2.pool_for(P, r, s, e, head_seed(P, s, r))[:2]
               for s in slots(a.head, 30))
    check("no_choice.fresh_object_same_pool", same == 30, f"{same} of 30")
    s0 = dict(a.head, index=a.head["index"] + 5)
    s1 = dict(s0, payer_note="anything", amount_hint=12345)
    check("no_choice.payer_fields_move_nothing",
          seed_distinct(P, r, s0, e) == seed_distinct(P, r, s1, e))

    try:
        tp.pool_for(P, r, dict(s0, balance=tp.level("low").cap + 1), e, head_seed(P, s0, r))
        check("cap.over_cap_refused", False)
    except Refused as x:
        check("cap.over_cap_refused", "staked for" in str(x), x)

    tps = TierPools(P, levels(P), pool_size=200)
    tps.account_tier = dict(tp.account_tier)
    got_low = tps.pool_for(P, r, dict(a.head), e, head_seed(P, a.head, r))[:2]
    try:
        tps.pool_for(P, r, dict(h.head), e, head_seed(P, h.head, r))
        check("short.tier_without_pool_refused", False, "high tier drew with 180 seats < 200")
    except Refused as y:
        check("short.tier_without_pool_refused", "no pool" in str(y) and got_low == ("low", 0), (y, got_low))

    t = time.time()
    try:
        a.pay([{"payee": b.account, "amount": 1_000_000}])
        a.pay([{"payee": b.account, "amount": 1_000_000}])
        ok = a.head["index"] == 3 and getattr(a, "accept_error", None) is None
        det = f"two payments {time.time() - t:.1f} s (MEASURED, under the attack pass's load)"
    except Exception as x:
        ok, det = False, repr(x)
    check("pays.two_payments", ok, det)

    cs = tp.committees(r, e)
    seat_tier = {s: t for s, (t, _) in lay["seat"].items()}
    members = [s for c in cs.values() for s in c]
    check("committees.sizes", all(len(c) == 40 for c in cs.values()), {k: len(v) for k, v in cs.items()})
    check("committees.node_from_top_tier", all(seat_tier[s] == "high" for s in cs["node"]))
    check("committees.account_from_own_tier",
          all(seat_tier[s] == t.split(":")[1] for t, c in cs.items() if t != "node" for s in c))
    check("committees.one_per_seat", len(members) == len(set(members)))
    r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    cs2 = tp.committees(r, r.current())
    check("committees.redrawn_each_epoch", cs2["node"] != cs["node"] and cs2["account:low"] != cs["account:low"])
    tbig = TierPools(P, levels(P), committee_size=150).attach(r)
    check("committees.short_decides_nothing", tbig.committee(r, "account:high", e) is None and
          tbig.committee(r, "node", e) is not None)
    from ecash2.cells import Cells, CellParams
    tp.attach(r)
    cells = Cells(r, CellParams())
    check("committees.cells_node_committee", cells.node_committee(e) == tp.committee(r, "node", e))

    Poff = PP(on=False)
    ts = {"on": [], "off": []}
    for j, s in enumerate(slots(a.head, 120)[60:]):
        for arm, PX in (("on", P), ("off", Poff)):
            r._ranked.clear()
            t = time.perf_counter()
            table(PX, r, s)
            ts[arm].append((time.perf_counter() - t) * 1000)
    med = {k: round(statistics.median(v), 2) for k, v in ts.items()}
    p95 = {k: round(sorted(v)[int(0.95 * len(v))], 2) for k, v in ts.items()}
    check("bench.draw_ms", True, f"median {med}, p95 {p95} ms a table, first draw (MEASURED, under load)")
    return med, p95

if __name__ == "__main__":
    med, p95 = run()
    npass = sum(x["pass"] for x in RES)
    print(f"{npass} of {len(RES)} pass in {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": npass, "of": len(RES), "seconds": round(time.time() - T0, 1),
               "draw_ms_median": med, "draw_ms_p95": p95,
               "basis": "MEASURED, one process on the 2-core lab while the attack pass ran on the same cores"},
              open(OUT, "w"), indent=1)
    sys.exit(0 if npass == len(RES) else 1)
