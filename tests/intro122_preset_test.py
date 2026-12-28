import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2.core import (Lab, Params, Refused, Stall, Silent, seed_preset, signer_places, verifier_places,
                         body_digest, owner_msg, acceptance_ok, signer_overlap, H)
from seed_sampled_test import corrupt
from seed_canonical_lot_test import join

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "intro122_preset_test.json")
SEATS = 200
SWITCHES = ("distinct_nodes", "echo_wait", "echo_overlap", "payer_convict", "head_convict", "signer_no_proof",
            "signer_shape", "early_check", "objection_stop", "checker_passon", "chain_seed", "canonical_jury", "seat_lot")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PI(**more):
    return Params(**seed_preset("intro122", **more))

def t_numbers():
    P = PI()
    check("numbers.signers_128_86_overlap_44", (P.m, P.n, signer_overlap(P)) == (128, 86, 44), (P.m, P.n))
    check("numbers.checkers_32_26", (P.v, P.u) == (32, 26), (P.v, P.u))
    check("numbers.fixed_keys", P.key_rotation is False)
    check("numbers.every_switch_on", all(getattr(P, k) is True for k in SWITCHES),
          [k for k in SWITCHES if getattr(P, k) is not True])
    names = set(Params.__dataclass_fields__)
    check("numbers.no_slicing_switch", not any(("portion" in k or "slice" in k) for k in names),
          sorted(k for k in names if "portion" in k or "slice" in k))
    P0 = Params()
    check("numbers.params_default_all_off", all(getattr(P0, k) is False for k in SWITCHES),
          [k for k in SWITCHES if getattr(P0, k) is not False])

def t_pays():
    P = PI()
    lab = Lab(P, seats=SEATS, seed=7)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    t = time.perf_counter()
    c1 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    tp = time.perf_counter() - t
    c2 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    t = time.perf_counter()
    b.pay([], [lab.credit(c1, 0), lab.credit(c2, 0)])
    tf = time.perf_counter() - t
    links = sum(1 for c in (c1, c2) for v in c.sigs.values() if isinstance(v, dict) and "link" in v)
    check("pays.two_payments_and_a_fold", a.head["index"] == 3 and b.head["balance"] == 2_000_000 and
          getattr(a, "accept_error", None) is None and not getattr(lab.roster, "objected", {}) and links == 0,
          f"payment {tp:.2f} s, fold of two {tf:.2f} s (MEASURED, 2-core lab, one process); signatures on c1 "
          f"{len(c1.sigs)}; objections {len(getattr(lab.roster, 'objected', {}))}; link fields {links}")

def t_lie(h=26, left_out=6):
    P = PI(hidden_amounts=True, profile="coin", call_timeout=60.0)
    lab = Lab(P, seats=SEATS, seed=41, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    vps = verifier_places(P, lab.roster, x.spent_head())
    honest = vps[:h]
    lab.set_behavior(vps[h:], "rotten")
    t = time.perf_counter()
    try:
        cert = a.collect(x)
    except (Refused, Silent, Stall) as e:
        check("lie.false_proof_not_accepted", True, "refused at the signers: " + str(getattr(e, "why", e))[:120])
        return
    try:
        a.acceptance(cert, avoid=tuple(honest[:left_out]))
        res = "ACCEPTED (false proof)"
    except (Refused, Stall) as e:
        res = "refused: " + str(getattr(e, "why", e))[:120]
    after = acceptance_ok(P, lab.roster, cert)
    check("lie.false_proof_not_accepted", res.startswith("refused") and after and
          bool(getattr(lab.roster, "objected", {})),
          f"{h} honest checkers, {left_out} left out: {res}; acceptance_ok after: {after}; "
          f"{time.perf_counter() - t:.1f} s")

def t_grind():
    P = PI()
    lab = Lab(P, seats=SEATS, seed=9)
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
    gs = set(names)
    ns = sum(s in gs for s in signer_places(P, r, a.head))
    nv = sum(s in gs for s in verifier_places(P, r, a.head))
    check("grind.no_place_for_ground_names", a.head["index"] == h and ns == 0 and nv == 0,
          f"{len(names)} ground names joined after the opening: {ns} of {P.m} signer, {nv} of {P.v} checker places")

if __name__ == "__main__":
    t_numbers()
    for f in (t_pays, t_lie, t_grind):
        try:
            f()
        except Exception as e:
            check(f.__name__ + ".ran", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "intro122_preset_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)
