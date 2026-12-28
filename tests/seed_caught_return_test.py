import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Silent, deser, ser, seed_preset, head_digest,
                         signer_places, verifier_places, caught_closed, caught_catch_up)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "caught_return",
                   "seed_caught_return_test.json")
PRESET = os.environ.get("ECASH2_SEED_PRESET", "c32")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(ret=True, **more):
    kw = dict(call_timeout=60.0, payer_convict=True, caught_close=True, caught_return=ret)
    kw.update(more)
    return Params(**seed_preset(PRESET, **kw))

def double_fold_req(bo, credit):

    f = bo.claimed(credit)
    fa = bo.approvals(f, bo.bind([], [f, f]))
    return bo.sign_owner(bo.build([], [fa, fa]))

def t_params():
    check("params.off_by_default", Params().caught_return is False)
    bad = []
    for kw in (dict(caught_return=True), dict(caught_return=True, payer_convict=True, **seed_preset("c32")),
               dict(caught_return=1, caught_close=True, payer_convict=True, **seed_preset("c32"))):
        try:
            Params(**kw)
            bad.append(sorted(kw))
        except ValueError:
            pass
    check("params.refused_without_caught_close", not bad, bad)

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

def t_return(ret=True):
    tag = "return." if ret else "off."
    P = P_of(ret)
    lab = Lab(P, seats=120, seed=11)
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
    R.convicted.pop(bo.account)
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
        check("return.each_returned_seat_rechecked_the_proof_itself", rechecks[0] == 2,
              f"{rechecks[0]} rechecks (the two seats back from silence; seats reached by the broadcast none)")
    else:
        check("off.seats_silent_at_the_broadcast_stay_open",
              sp[0] not in closed_s and vp[0] not in closed_v and len(closed_s) == len(sp) - 1 and
              len(closed_v) == len(vp) - 1, f"signers closed {len(closed_s)} of {len(sp)}, checkers "
                                            f"{len(closed_v)} of {len(vp)}")
        check("off.no_stream_kept", not getattr(R, "caught_log", None))
    R.convicted[bo.account] = rec["body"]

def t_order_rotten_forged():
    P = P_of(True)
    lab = Lab(P, seats=120, seed=13)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    ca = lab.open_account("carol", 2_000_000)
    c1 = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    c2 = al.pay([{"payee": ca.account, "amount": 1_000_000}])
    r1, r2 = double_fold_req(bo, lab.credit(c1, 0)), double_fold_req(ca, lab.credit(c2, 0))
    away = lab.checkers[0]
    rot = lab.checkers[1]
    lab.set_behavior([away.seat, rot.seat], "silent")

    forged = deser(ser(r1))
    forged.owner = al.owner_sign(core.owner_msg(core.body_digest(forged.body)))
    moved = deser(ser(r1))
    moved.body["old_head"] = dict(moved.body["old_head"], account=al.account)
    outs = [lab.report_caught(x, "x-outsider") for x in (forged, moved, c1)]
    check("forged.never_enters_the_stream", outs == [None, None, None] and not getattr(R, "caught_log", None), outs)
    lab.report_caught(r1, "x-1")
    lab.report_caught(r2, "x-2")
    lab.report_caught(r1, "x-again")
    log = getattr(R, "caught_log", [])
    check("order.stream_once_a_slot_in_order", [head_digest(x.body["old_head"]) for x in log] ==
          [head_digest(r1.body["old_head"]), head_digest(r2.body["old_head"])], f"{len(log)} kept")
    away.behavior = "honest"
    rot.behavior = "rotten"
    n1 = caught_catch_up(P, R, away)
    n2 = caught_catch_up(P, R, away)
    check("order.returned_seat_closes_both_and_reads_each_once",
          n1 == 2 and n2 == 0 and list(away.closed_slots) == [head_digest(r1.body["old_head"]),
                                                               head_digest(r2.body["old_head"])], f"{n1}, then {n2}")
    check("rotten.keeps_nothing", caught_catch_up(P, R, rot) == 0 and not getattr(rot, "closed_slots", None))

    k = 20000
    t = time.perf_counter()
    for _ in range(k):
        caught_catch_up(P, R, away)
    per = (time.perf_counter() - t) / k * 1e6
    check("cost.nothing_new_is_one_count", per < 20, f"{per:.2f} microseconds a call (MEASURED, 2-core lab)")
    P0 = P_of(False)
    t = time.perf_counter()
    for _ in range(k):
        caught_catch_up(P0, R, away)
    per0 = (time.perf_counter() - t) / k * 1e6
    check("cost.switch_off_returns_at_once", per0 < 20, f"{per0:.2f} microseconds a call (MEASURED)")

def main():
    t_params()
    t_return(True)
    t_return(False)
    t_order_rotten_forged()
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} pass, {time.time() - T0:.0f} s", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"preset": PRESET, "pass": n, "total": len(RES), "seconds": round(time.time() - T0, 1), "checks": RES},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
