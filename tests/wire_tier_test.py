import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2 import wirejury as WJ
from ecash2.core import Lab, Params, Refused, seed_preset, stake_share, wire_msg
from ecash2.pools import Level, TierPools

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "wire_tier_test.json")
LOW, HIGH = 340, 300

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PP(tier="high", **more):
    more.setdefault("call_timeout", 60.0)
    return Params(**seed_preset("intro122", signers="v3933", tier_pools=True, wire_jury=256, wire_tier=tier, **more))

def levels(P):
    k = stake_share(P)
    return [Level("low", 20_000_000, int(20_000_000 / k)), Level("high", 40_000_000, int(40_000_000 / k))]

def make_lab(P, seed=7):
    lab = Lab(P, seats=LOW + HIGH, seed=seed)
    r = lab.roster

    for c in lab.checkers[:LOW]:
        r.stake[c.seat] = 22_000_000
    for c in lab.checkers[LOW:]:
        r.stake[c.seat] = 40_000_000
    r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    tp = TierPools(P, levels(P)).attach(r)
    return lab, tp

def raw_wire(lab, payee, amount, n=[0]):
    n[0] += 1
    return {"rail": "ACH", "ext_id": f"W-{n[0]:06d}", "amount": amount, "payee": payee, "epoch": lab.roster.current()}

def sigs(lab, w, seats):
    return {s: lab.net.checkers[s].sk.sign(wire_msg(w)).signature.hex() for s in seats}

def run():
    check("params.default_off", Params().wire_tier == "")
    for bad in (dict(wire_tier="high"), dict(wire_jury=256, wire_tier="high")):
        try:
            Params(**bad)
            check(f"params.refuses {bad}", False)
        except ValueError as x:
            check(f"params.refuses {bad}", "wire_tier" in str(x), x)

    P = PP()
    lab, tp = make_lab(P)
    r = lab.roster
    e = r.current()
    hp = tp.layout(r, e)["pools"]["high"]
    check("layout.one_high_pool_of_300", [len(p) for p in hp] == [300], [len(p) for p in hp])
    tp2 = TierPools(P, levels(P))
    bad = same = 0
    ws = [raw_wire(lab, "acct-x", 1_000_000) for _ in range(20)]
    for w in ws:
        j = WJ.jury(r, w)
        if len(j) != 256 or len(set(j)) != 256 or not set(j) <= hp[0]:
            bad += 1
        r.tier_pools = tp2
        same += WJ.jury(r, w) == j
        r.tier_pools = tp
    check("inside.juries_in_wire_pool", bad == 0, f"{bad} of 20")
    check("inside.fresh_object_same_jury", same == 20, f"{same} of 20")

    w = ws[0]
    j = WJ.jury(r, w)
    outside = [c.seat for c in lab.checkers if c.seat not in hp[0]][:200]
    check("bar.170_refused", WJ.jury_check(r, w, sigs(lab, w, j[:170])) is not None)
    check("bar.171_admitted", WJ.jury_check(r, w, sigs(lab, w, j[:171])) is None)
    check("bar.outside_pool_counts_nothing", WJ.jury_check(r, w, sigs(lab, w, j[:100] + outside)) is not None)

    r.wire_jury = dict(r.wire_jury, tier="low")
    try:
        WJ.jury(r, w)
        check("small.pool_under_jury_refused", False)
    except Refused as x:
        check("small.pool_under_jury_refused", "cannot staff" in str(x), x)
    r.wire_jury = dict(r.wire_jury, tier="high")

    t = time.time()
    try:
        a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
        a.pay([{"payee": b.account, "amount": 1_000_000}])
        ok, det = a.head["index"] == 2, f"open two and pay once {time.time() - t:.1f} s (MEASURED)"
    except Exception as x:
        ok, det = False, repr(x)
    check("opens.account_on_tier_wire_and_pays", ok, det)

    r.wire_jury = dict(r.wire_jury, tier=None)
    check("off.whole_roster_draw", WJ.jury(r, w) == r.draw("wire-jury", WJ.jury_seed(r, w), w["epoch"], 256))

if __name__ == "__main__":
    run()
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} pass in {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, one process on the 2-core lab while attack a001 ran on the same cores"},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)
