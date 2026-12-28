import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Silent, acceptance_ok, caught_closed, default_params,
                         signer_places, verifier_places)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_return_forgery_test.json")
SEATS = 300

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    p = Params()
    check("params.golden_off", p.caught_return is False and p.forgery_no_burn is False)
    d = default_params(caught_return=True, forgery_no_burn=True)
    check("params.both_accepted_in_intro126", d.caught_close and d.signer_no_proof and d.caught_return and
          d.forgery_no_burn)

def double_fold_req(bo, credit):

    f = bo.claimed(credit)
    fa = bo.approvals(f, bo.bind([], [f, f]))
    return bo.sign_owner(bo.build([], [fa, fa]))

def refusals(lab, good, seats, as_signer):
    why = []
    for s in seats:
        ch = lab.net.checkers[s]
        try:
            ch.sign(good) if as_signer else ch.accept(good)
            why.append("done")
        except (Refused, Silent) as e:
            why.append(getattr(e, "why", str(e)))
    return why

def t_return(ret):
    tag = "return." if ret else "off."
    P = default_params(caught_return=ret, call_timeout=60.0, epoch_seconds=60.0)
    lab = Lab(P, seats=SEATS, seed=11)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    req = double_fold_req(bo, lab.credit(c, 0))
    old = req.body["old_head"]
    sp, vp = signer_places(P, R, old), verifier_places(P, R, old)
    silent = [sp[0], vp[0]]
    lab.set_behavior(silent, "silent")
    rec = lab.report_caught(req, "x-outsider")
    check(tag + "broadcast_taken_while_two_seats_silent", rec is not None and
          not any(caught_closed(P, lab.net.checkers[s], old) for s in silent), f"reached {rec and rec['reached']}")
    R.convicted.pop(bo.account, None)
    lab.set_behavior(silent, "honest")
    good = bo.sign_owner(bo.build([{"payee": al.account, "amount": 1}], []))
    rechecks = [0]
    real = core.bad_proof_payer

    def counted(*a, **k):
        rechecks[0] += 1
        return real(*a, **k)
    core.bad_proof_payer = counted
    try:
        why_s = refusals(lab, good, sp, True)
        why_v = refusals(lab, good, vp, False)
    finally:
        core.bad_proof_payer = real
    closed_s = [s for s, w in zip(sp, why_s) if "slot is closed" in w]
    closed_v = [s for s in vp if caught_closed(P, lab.net.checkers[s], old)]
    if ret:
        check("return.every_signer_refuses_the_closed_slot_the_returned_one_too",
              set(closed_s) == set(sp) and sp[0] in closed_s, f"{len(closed_s)} of {len(sp)}")
        check("return.every_checker_holds_the_slot_closed_the_returned_one_too",
              set(closed_v) == set(vp) and vp[0] in closed_v, f"{len(closed_v)} of {len(vp)}")
        check("return.each_returned_seat_rechecked_the_proof_itself", rechecks[0] == 2, f"{rechecks[0]} rechecks")
    else:
        check("off.seats_silent_at_the_broadcast_stay_open", sp[0] not in closed_s and vp[0] not in closed_v,
              f"signers closed {len(closed_s)} of {len(sp)}, checkers {len(closed_v)} of {len(vp)}")

def forgery_arm(on):
    P = default_params(forgery_no_burn=on, audit_rate=1.0, call_timeout=60.0, epoch_seconds=60.0)
    lab = Lab(P, seats=SEATS, seed=21)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    if "round" in alice.head:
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
    return found, before, after, R, signers

def t_forgery():
    found, before, after, R, signers = forgery_arm(True)
    check("forgery.on_finding_recorded", len(found) == 1 and found[0] in R.audit_found, f"{len(found)} findings")
    check("forgery.on_no_stake_burned", found and found[0]["burn"]["burned"] == 0 and before == after and
          not (set(signers) & R.tombstoned), f"stake {sum(before.values())} -> {sum(after.values())}")
    found0, before0, after0, R0, signers0 = forgery_arm(False)
    check("forgery.off_signers_burned_as_the_default_build_stands", found0 and sum(before0.values()) > 0 and
          all(after0[s] == 0 and s in R0.tombstoned for s in signers0),
          f"stake {sum(before0.values())} -> {sum(after0.values())}")

def t_latency(n):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = default_params(caught_return=on, forgery_no_burn=on, call_timeout=60.0, epoch_seconds=60.0)
        lab = Lab(P, seats=SEATS, seed=45)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = ({"off": [], "on": []} for _ in range(2))
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": round(statistics.median(tp[arm]), 4),
                 "fold_median_s": round(statistics.median(tf[arm]), 4)} for arm in tp}
    out["ratio_pay"] = round(out["on"]["pay_median_s"] / out["off"]["pay_median_s"], 3)
    out["ratio_fold"] = round(out["on"]["fold_median_s"] / out["off"]["fold_median_s"], 3)
    out["n_an_arm"] = n
    check("latency.inside_10_percent", out["ratio_pay"] <= 1.10 and out["ratio_fold"] <= 1.10, out)
    return out

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    for f in (t_params, lambda: t_return(True), lambda: t_return(False), t_forgery):
        try:
            f()
        except Exception as x:
            check(getattr(f, "__name__", "step") + ".ran", False, repr(x))
    lat = t_latency(n)
    ok = sum(r["pass"] for r in RES)
    out = {"pass": ok, "of": len(RES), "seconds": round(time.time() - T0, 1), "latency": lat, "seats": SEATS,
           "basis": "MEASURED, one process on the 2-core lab", "checks": RES}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"{ok} of {len(RES)} passed", flush=True)
    sys.exit(0 if ok == len(RES) else 1)
