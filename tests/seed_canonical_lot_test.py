import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2.core import (Lab, Params, Checker, seed_preset, signer_places, verifier_places, H)
import seed_canonical_test as sct

RES, T0 = sct.RES, time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "seed_canonical_lot_test.json")
check = sct.check

def PL(**more):
    return Params(**seed_preset("c32", chain_seed=True, canonical_jury=True, seat_lot=True, distinct_nodes=True, **more))

def join(lab, names, behavior="rotten"):

    P, r = lab.P, lab.roster
    for nm in names:
        c = Checker(nm, P, r, lab.net, None, behavior=behavior)
        lab.net.add(c)
        lab.checkers.append(c)
        r.stake[nm] = r.stake[lab.checkers[0].seat]
        if lab.gf is not None:
            lab.gf.install(c, fresh=True)
    return r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                       P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                       P.fixes["sign_key_unique"])

def t_params():
    try:
        Params(**seed_preset("c32", seat_lot=True))
        check("params.seat_lot_refused_with_seed_table_alone", False)
    except ValueError as e:
        check("params.seat_lot_refused_with_seed_table_alone", "seat_lot" in str(e), e)
    try:
        P = PL()
        check("params.seat_lot_with_canonical_jury", P.seat_lot and P.canonical_jury)
    except ValueError as e:
        check("params.seat_lot_with_canonical_jury", False, e)
    check("params.off_by_default", Params().seat_lot is False and Params().canonical_jury is False)

def t_grind():
    P = PL()
    lab = Lab(P, seats=200, seed=7)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    r = lab.roster
    h = a.head["index"] + 1
    cseed = H("canon-seed", a.account, h, a.head["beacon"])
    low = min(H("signers", cseed, s) for s in r.epochs[r.current()])
    names, k = [], 0
    while len(names) < P.m + P.v:
        nm = f"g{k:07d}"
        if H("signers", cseed, nm) < low:
            names.append(nm)
        k += 1
    join(lab, names)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    r._ranked.clear()
    sp, vp = signer_places(P, r, a.head), verifier_places(P, r, a.head)
    gs = set(names)
    ns, nv = sum(s in gs for s in sp), sum(s in gs for s in vp)
    check("grind.no_place_for_ground_names", a.head["index"] == h and ns == 0 and nv == 0 and len(sp) == P.m and
          len(vp) == P.v, f"{len(names)} names ({k} hashes) joined after the opening: {ns} of {P.m} signer, {nv} of "
          f"{P.v} checker places (as merged without seat_lot: {P.m} and {P.v}, ecash2 ee61531); MEASURED")

def t_late_and_leave():
    P = PL()
    lab = Lab(P, seats=200, seed=9)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    r = lab.roster
    late = [f"late{i:03d}" for i in range(80)]
    join(lab, late)
    c = lab.open_account("c", 50_000_000)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    c.pay([{"payee": b.account, "amount": 1_000_000}])
    r._ranked.clear()
    ls = set(late)
    in_a = sum(s in ls for s in signer_places(P, r, a.head) + verifier_places(P, r, a.head))
    in_c = sum(s in ls for s in signer_places(P, r, c.head) + verifier_places(P, r, c.head))
    check("late.not_in_older_accounts_tables", in_a == 0, f"{in_a} of {P.m + P.v} places of a's head")
    check("late.drawn_for_newer_accounts", in_c > 0, f"{in_c} of {P.m + P.v} places of c's head "
          f"(80 of 280 seats joined late; about {round(80 / 280 * (P.m + P.v))} expected, DERIVED)")

    before = signer_places(P, r, a.head)
    gone = set(before[:30])
    keep = [x for x in lab.checkers if x.seat not in gone]
    lab.checkers[:] = keep
    r.new_epoch({x.seat: x.vk for x in keep}, {x.seat: (x.bpk, x.bpop) for x in keep},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    r._ranked.clear()
    sp, vp = signer_places(P, r, a.head), verifier_places(P, r, a.head)
    check("leave.table_full_without_leavers", len(sp) == P.m and len(vp) == P.v and not (set(sp) | set(vp)) & gone
          and not (set(sp) | set(vp)) & ls and getattr(a, "accept_error", None) is None,
          f"after 30 left: {len(sp)} signer, {len(vp)} checker places; pool by a's beacon epoch "
          f"{sum(1 for s in r.epochs[a.head['epoch']] if r.lot_epoch.get(s, 10**9) <= r.beacon_info[a.head['beacon']][0])}")

if __name__ == "__main__":
    t_params()
    t_grind()
    t_late_and_leave()
    sct.PC = lambda **more: PL(**more)
    sct.t_pays()
    lab, a, b = sct.t_known_one_table_spend_time()
    sct.t_distinct(lab, a, b)
    P0 = Params
    sct.Params = lambda **kw: P0(**dict(kw, seat_lot=True, distinct_nodes=True)) if kw.get("canonical_jury") else P0(**kw)
    sct.t_v3933()
    sct.Params = P0
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "seed_canonical_lot_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)
