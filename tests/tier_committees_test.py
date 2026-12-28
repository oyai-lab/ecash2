import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2 import cells as cl
from ecash2.pools import TierPools
import tier_pools_test as tpt

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "tier_committees_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def sign_by(L, seats, msg):
    return {s: L.net.checkers[s].sk.sign(msg).signature.hex() for s in seats}

def run():
    P = tpt.PP()
    L, tp = tpt.make_lab(P)
    r = L.roster
    C = cl.Cells(r, cl.CellParams(rotten=0.05, fail_odds=1e-3, min_cells=2)).attach()
    tp.attach(r)
    a, b = L.open_account("a", 50_000_000), L.open_account("b", 0)
    h = L.open_account("h", 50_000_000, tier="high")
    e = r.current()
    lay = tp.layout(r, e)
    seat_tier = {s: t for s, (t, _) in lay["seat"].items()}

    fa, ia = C.cell_of(a.account, e)
    fh, ih = C.cell_of(h.account, e)
    ma, la = C.account_committee(a.account, fa, ia, e)
    mh, lh = C.account_committee(h.account, fh, ih, e)
    node = set(C.node_committee(e))
    check("who.own_tier_committees", ma == tp.committee(r, "account:low", e) and
          mh == tp.committee(r, "account:high", e) and all(seat_tier[s] == "low" for s in ma) and
          all(seat_tier[s] == "high" for s in mh), (len(ma), len(mh)))
    check("who.disjoint_and_off_node_committee", not set(ma) & set(mh) and not (set(ma) | set(mh)) & node,
          (len(node),))

    ring = C.ring_committee(e)
    check("who.ring_committee_off_tier_committees", ring and not set(ring) & (set(ma) | set(mh) | node) and
          len(ring) == C.layout(C.period(e))["k"], (len(ring),))

    while r.current() < 8:
        L.tick()
    cert = a.pay([{"payee": cl.EXIT, "amount": 1_000_000}])
    L.tick(8)
    e = r.current()
    fa, ia = C.cell_of(a.account, e)
    own = C.committee(fa, ia, e)
    ma, la = C.account_committee(a.account, fa, ia, e)
    rec = {"kind": "out", "account": a.account, "cert": cert.digest().hex(), "out": 0, "amount": 1_000_000,
           "rail": "ACH", "dest": "bank-123", "epoch": e}
    only_own = [s for s in own if s not in ma]
    why = C.record_out(P, cert, 0, "ACH", "bank-123", sign_by(L, only_own, cl.out_msg(rec)))
    check("out.cell_committee_without_tier_refused", why and "committee" in why, why)
    why = C.record_out(P, cert, 0, "ACH", "bank-123", sign_by(L, ma, cl.out_msg(rec)))
    check("out.tier_committee_records", why is None, why)

    wire = {"payee": h.account, "epoch": e}
    msg = b"wire-into-h"
    ml = tp.committee(r, "account:low", e)
    mh = tp.committee(r, "account:high", e)
    why = C.wire_check(wire, sign_by(L, ml, msg), msg)
    check("wire.other_tier_refused", why and "committee" in why, why)
    check("wire.own_tier_records", C.wire_check(wire, sign_by(L, mh, msg), msg) is None)

    n_low = sum(1 for t in seat_tier.values() if t == "low")
    ft = cl.safety_floor(n_low, C.cp.rotten, C.cp.fail_odds)
    check("floor.stricter_of_two", la == max(C.layout(C.period(e))["floor"], ft), (la, ft))
    big = TierPools(P, tpt.levels(P), committee_size=150)
    big.account_tier = dict(tp.account_tier)
    big.attach(r)
    mb, _ = C.account_committee(h.account, fh, ih, e)
    why = C.wire_check(wire, sign_by(L, mh, msg), msg)
    check("floor.short_committee_decides_nothing", mb == [] and why is not None, why)
    tp.attach(r)

    tsz = TierPools(P, tpt.levels(P), committee_size={"node": 30, "low": 60, "high": 25})
    tsz.account_tier = dict(tp.account_tier)
    cz = tsz.committees(r, e)
    check("sizes.per_tier", {k: len(v) for k, v in cz.items()} == {"node": 30, "account:high": 25, "account:low": 60}
          and tsz.committee(r, "account:low", e) is not None, {k: len(v) for k, v in cz.items()})
    tnone = TierPools(P, tpt.levels(P), committee_size={"node": 30, "low": 60})
    check("sizes.unnamed_decides_nothing", tnone.committee(r, "account:high", e) is None)
    try:
        TierPools(P, tpt.levels(P), committee_size={"mid": 10})
        check("sizes.unknown_tier_refused", False)
    except ValueError as x:
        check("sizes.unknown_tier_refused", "committee sizes" in str(x), x)

    r.new_epoch({c.seat: c.vk for c in L.checkers}, {c.seat: (c.bpk, c.bpop) for c in L.checkers},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    e2 = r.current()
    mh2 = tp.committee(r, "account:high", e2)
    wire2 = {"payee": h.account, "epoch": e2}
    stale = [s for s in mh if s not in mh2]
    why = C.wire_check(wire2, sign_by(L, stale, msg), msg)
    check("redrawn.new_committee", mh2 != mh and why is not None and
          C.wire_check(wire2, sign_by(L, mh2, msg), msg) is None, (len(stale), why))

    Poff = tpt.PP(on=False)
    toff = TierPools(Poff, tpt.levels(Poff), committee_size=40)
    toff.account_tier = dict(tp.account_tier)
    toff.attach(r)
    fh2, ih2 = C.cell_of(h.account, e2)
    mo, lo = C.account_committee(h.account, fh2, ih2, e2)
    check("off.ring_committee_as_before", C.ring_committee(e2) == C._single_committee("ring", e2, C.cp.ring_size))
    check("off.cell_committee_as_before", mo == C.committee(fh2, ih2, e2) and lo == C.layout(C.period(e2))["floor"]
          and C.node_committee(e2) == C.seats(e2))
    tp.attach(r)

if __name__ == "__main__":
    run()
    npass = sum(x["pass"] for x in RES)
    print(f"{npass} of {len(RES)} pass in {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": npass, "of": len(RES), "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, one process on the 2-core lab while attack a001 ran on the same cores"},
              open(OUT, "w"), indent=1)
    sys.exit(0 if npass == len(RES) else 1)
