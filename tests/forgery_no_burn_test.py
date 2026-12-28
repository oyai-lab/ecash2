import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ecash2.core as core
from ecash2.core import Lab, Params, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "forgery_no_burn_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def arm(on: bool):
    P = Params(**seed_preset("c32", signer_no_proof=True, audit_rate=1.0, forgery_no_burn=on))
    lab = Lab(P, seats=160, seed=21)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.roster.slot_wait(alice.head["round"] + 1)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    signers = sorted(c.sigs)
    R = lab.roster
    R.new_epoch({x.seat: x.vk for x in lab.checkers}, {x.seat: (x.bpk, x.bpop) for x in lab.checkers})
    before = {s: R.stake.get(s, 0) for s in signers}
    real = core.seat_audit
    core.seat_audit = lambda checker, cert: signers if checker is not None and checker.behavior == "honest" else None
    try:
        found = lab.run_audits(coin=lambda: 0.0)
    finally:
        core.seat_audit = real
    after = {s: R.stake.get(s, 0) for s in signers}
    found = [h for h in found if h["cert"] == c.digest().hex()]
    return P, found, before, after, R, signers

def main():
    check("params.off_by_default", Params().forgery_no_burn is False)
    try:
        Params(**seed_preset("c32", forgery_no_burn=True))
        check("params.needs_signer_no_proof", False, "accepted")
    except ValueError as e:
        check("params.needs_signer_no_proof", True, str(e)[:80])
    _, found, before, after, R, signers = arm(True)
    check("on.finding_recorded", len(found) == 1 and found[0]["named"] == signers and found[0] in R.audit_found,
          f"{len(found)} findings, {len(signers)} named")
    check("on.no_stake_burned", found and found[0]["burn"]["burned"] == 0 and before == after and
          not (set(signers) & R.tombstoned), f"stake {sum(before.values())} -> {sum(after.values())}")
    _, found0, before0, after0, R0, signers0 = arm(False)
    check("off.as_built_signers_burned", found0 and sum(before0.values()) > 0 and
          all(after0[s] == 0 and s in R0.tombstoned for s in signers0),
          f"stake {sum(before0.values())} -> {sum(after0.values())} (with the openings' findings of the same run)")
    ok = all(r["pass"] for r in RES)
    print(f"{sum(r['pass'] for r in RES)} of {len(RES)} pass, {time.time() - T0:.1f} s")
    with open(OUT, "w") as f:
        json.dump({"pass": ok, "checks": RES, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
