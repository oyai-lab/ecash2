import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, Stall, Silent, seed_preset, verifier_places,
                         body_digest, owner_msg, acceptance_ok)
from seed_sampled_test import corrupt

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_passon_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(passon):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                objection_stop=True, early_check=True, checker_passon=passon))

def bad_run(passon, h, left_out, seed=41):
    P = P_of(passon)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    if "round" in a.head:
        lab.roster.slot_wait(a.head["round"] + 1)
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
        return {"result": "refused at the signers: " + str(getattr(e, "why", e))[:120]}, lab
    try:
        a.acceptance(cert, avoid=tuple(honest[:left_out]))
        res = "ACCEPTED (false proof)"
    except (Refused, Stall) as e:
        res = "refused: " + str(getattr(e, "why", e))[:120]
    after = acceptance_ok(P, lab.roster, cert)
    return {"honest": h, "left_out": left_out, "result": res, "acceptance_ok_after": after or "valid",
            "objection": bool(getattr(lab.roster, "objected", {})), "hands": getattr(lab.roster, "passon_hands", 0),
            "waited_s": round(getattr(lab.roster, "passon_waited", 0.0), 3),
            "s": round(time.perf_counter() - t, 2)}, lab

def main():
    check("params.off_by_default", Params().checker_passon is False)
    for kw in ({}, {"early_check": True}, {"objection_stop": True}):
        try:
            Params(**seed_preset("c32", signer_no_proof=True, checker_passon=True, **kw))
            check("params.needs_early_check_and_objection_stop " + str(sorted(kw)), False, "accepted")
        except ValueError as e:
            check("params.needs_early_check_and_objection_stop " + str(sorted(kw)), True, e)
    r, _ = bad_run(False, 6, 6)
    check("leftout.asbuilt_6_honest_left_out_accepted", r["result"].startswith("ACCEPTED") and
          r["acceptance_ok_after"] == "valid" and not r["objection"], r)
    for h, lo in ((6, 6), (1, 1), (7, 7)):
        r, _ = bad_run(True, h, lo)
        check(f"leftout.passon_{h}_honest_{lo}_left_out_stopped", not r["result"].startswith("ACCEPTED") and
              r["acceptance_ok_after"] != "valid" and r["objection"] and r["hands"] > 0, r)

    P = P_of(True)
    lab = Lab(P, seats=120, seed=47, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    if "round" in a.head:
        lab.roster.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    v = verifier_places(P, lab.roster, x.spent_head())[0]
    ch = lab.net.checkers[v]
    lab.set_behavior([v], "honest")
    wrong = b"\x07" * 32
    r1 = ch.passon_take(x, wrong)
    r2 = ch.passon_take(x, body_digest(x.body))
    check("mismatch.wrong_digest_ignored_true_one_taken", r1 is False and r2 is True and
          bool(getattr(lab.roster, "objected", {})), f"{r1} {r2}")

    P = P_of(True)
    lab = Lab(P, seats=120, seed=43, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    vps = verifier_places(P, lab.roster, c.spent_head())
    took = sum(1 for s in vps if body_digest(c.body).hex() in lab.net.checkers[s].__dict__.get("passon_seen", {}))
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("honest.pays_and_folds_nothing_recorded", acceptance_ok(P, lab.roster, c) is None and
          acceptance_ok(P, lab.roster, c2) is None and not getattr(lab.roster, "objected", {}),
          f"waited {getattr(lab.roster, 'passon_waited', 0.0):.3f} s in all")
    check("honest.body_reached_every_checker_place", took == len(vps), f"{took} of {len(vps)}")
    fails = [r for r in RES if not r["pass"]]
    print(f"\n{len(RES) - len(fails)} of {len(RES)} passed, {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "seconds": round(time.time() - T0, 1), "basis": "MEASURED, 2-core lab"},
              open(OUT, "w"), indent=1)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
