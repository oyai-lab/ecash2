import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, Stall, seed_preset, accept_msg, verifier_places,
                         key_epoch, body_digest, owner_msg, acceptance_ok)
from seed_sampled_test import corrupt

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_objection_stop_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(stop):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                objection_stop=stop))

def bad_run(stop, seed):
    P = P_of(stop)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    cert = a.collect(x)
    e = key_epoch(P, lab.roster, cert.body)
    vps = verifier_places(P, lab.roster, cert.spent_head())
    honest = vps[0]
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    try:
        a.acceptance(cert)
        refused, why = False, "accepted"
    except (Refused, Stall) as ex:
        refused, why = True, str(ex)[:120]
    full = dict(cert.accept or {})
    for s in vps:
        if s != honest:
            full[s] = lab.net.checkers[s]._sk(e).sign(accept_msg(cert.digest())).signature.hex()
    cert.accept = full
    return lab, refused, why, acceptance_ok(P, lab.roster, cert)

def main():
    check("params.off_by_default", Params().objection_stop is False)
    try:
        Params(objection_stop=True)
        check("params.needs_signer_no_proof", False, "accepted")
    except ValueError as e:
        check("params.needs_signer_no_proof", True, e)
    lab, refused, why, ok = bad_run(True, 41)
    check("stop.signed_then_refused_at_acceptance", refused, why)
    check("stop.objection_recorded", bool(getattr(lab.roster, "objected", {})))
    check("stop.acceptance_ok_refuses_with_rotten_approvals", ok is not None, ok)
    lab, refused, why, ok = bad_run(False, 41)
    check("asbuilt.rotten_approvals_carry_it", ok is None and not getattr(lab.roster, "objected", {}), f"{why}; {ok}")
    P = P_of(True)
    lab = Lab(P, seats=120, seed=43, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("honest.pays_and_folds_nothing_recorded", acceptance_ok(P, lab.roster, c) is None and
          acceptance_ok(P, lab.roster, c2) is None and not getattr(lab.roster, "objected", {}))
    fails = [r for r in RES if not r["pass"]]
    print(f"\n{len(RES) - len(fails)} of {len(RES)} passed, {time.time() - T0:.1f} s")
    json.dump({"checks": RES, "seconds": round(time.time() - T0, 1), "basis": "MEASURED, 2-core lab"},
              open(OUT, "w"), indent=1)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
