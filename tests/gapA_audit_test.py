import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, Stall, seed_preset, default_params, verifier_places,
                         body_digest, owner_msg, acceptance_ok, audit_finding, valid_approvers, valid_signers)
from seed_sampled_test import corrupt

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_audit_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.intro126_audit_rate_0_names_checkers", D.audit_rate == 0 and D.hunt_rate == 0 and
          D.audit_names_checkers and not P0.audit_names_checkers)
    try:
        Params(audit_names_checkers=True)
        check("params.needs_signer_no_proof", False)
    except ValueError:
        check("params.needs_signer_no_proof", True)

def run(on):
    P = Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                audit_names_checkers=on))
    lab = Lab(P, seats=120, seed=47, stake=22_000_000)
    r = lab.roster
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    good = a.pay([{"payee": b.account, "amount": 1_000_000}])
    honest_finding = audit_finding(P, r, good)
    r.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=r.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    vps = verifier_places(P, r, x.spent_head())
    lab.set_behavior(vps, "rotten")
    cert = a.collect(x)
    try:
        a.acceptance(cert)
    except (Refused, Stall):
        pass
    acc = acceptance_ok(P, r, cert)
    return P, r, cert, acc, audit_finding(P, r, cert), honest_finding

def t_finding():
    P, r, cert, acc, named, hon = run(True)
    appr = valid_approvers(P, r, cert)
    sig = valid_signers(P, r, cert)
    check("finding.on_names_the_approving_checkers", acc is None and named == appr and len(appr) >= P.u and
          set(named) <= set(verifier_places(P, r, cert.spent_head())),
          f"accepted {acc is None}; named {len(named or [])}, approvers {len(appr)}, signers {len(sig)}")
    check("honest.on_names_no_one", hon is None, hon)
    P, r, cert, acc, named, hon = run(False)
    sig = valid_signers(P, r, cert)
    check("finding.off_names_the_signers_as_built", acc is None and named == sorted(sig) and len(sig) >= P.n,
          f"named {len(named or [])}, signers {len(sig)}")
    check("honest.off_names_no_one", hon is None, hon)

for f in (t_params, t_finding):
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(e))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as fh:
    json.dump({"test": "gapA_audit_test", "pass": n_ok, "of": len(RES), "checks": RES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
