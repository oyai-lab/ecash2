import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Stall, Silent, deser, ser, seed_preset, head_digest,
                         signer_places, verifier_places, caught_closed, bad_proof_payer)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "caught", "seed_caught_test.json")
PRESET = os.environ.get("ECASH2_SEED_PRESET", "c32")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(on=True, **more):
    kw = dict(call_timeout=60.0, payer_convict=True, caught_close=bool(on),
              bounty_anon=False, bounty_bound=False)
    kw.update(more)
    return Params(**seed_preset(PRESET, **kw))

def honest_seats(lab):
    return [c for c in lab.checkers if c.behavior == "honest"]

def double_fold_req(bo, credit):

    f = bo.claimed(credit)
    fa = bo.approvals(f, bo.bind([], [f, f]))
    return bo.sign_owner(bo.build([], [fa, fa]))

def t_params():
    check("params.off_by_default", Params().caught_close is False and Params().finder_share == 0.5)
    bad = []
    for kw in (dict(caught_close=True), dict(caught_close=True, **seed_preset("c32")),
               dict(caught_close=True, payer_convict=True), dict(caught_close=1, payer_convict=True,
                                                                  **seed_preset("c32")),
               dict(finder_share=1.5), dict(finder_share=-0.1),
               dict(caught_close=True, payer_convict=True, finder_share=1.0, **seed_preset("c32"))):
        try:
            Params(**kw)
            bad.append(sorted(kw))
        except ValueError:
            pass
    check("params.refused_without_its_needs", not bad, bad)
    try:
        P_of()
        ok = True
    except ValueError as e:
        ok = str(e)
    check("params.on_with_payer_convict_and_seed_table", ok is True, ok)

def t_anyone_again_forged(on=True):
    tag = "" if on else "off."
    P = P_of(on)
    lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=11)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    silent = [lab.checkers[-1].seat, lab.checkers[-2].seat]
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    honest_c = c
    req = double_fold_req(bo, lab.credit(c, 0))
    check(tag + "anyone.body_is_bad_and_signed", bad_proof_payer(P, R, req) == bo.account)

    forged = deser(ser(req))
    forged.owner = al.owner_sign(core.owner_msg(core.body_digest(forged.body)))
    moved = deser(ser(req))
    moved.body["old_head"] = dict(moved.body["old_head"], account=al.account)
    burned0 = R.burned
    outs = [lab.report_caught(x, "x-outsider") for x in (forged, moved, honest_c)]
    check(tag + "forged.convicts_nobody_closes_nothing_pays_nothing",
          outs == [None, None, None] and not R.convicted and not getattr(R, "caught", {}) and
          not getattr(R, "bounty", {}) and R.burned == burned0 and
          not any(getattr(x, "closed_slots", None) for x in lab.checkers), outs)

    lab.set_behavior(silent, "silent")
    bal = req.body["old_head"].get("balance")
    t = time.time()
    rec = lab.report_caught(req, "x-outsider")
    secs = time.time() - t
    if not on:
        check("off.report_does_nothing", rec is None and not R.convicted and not getattr(R, "caught", {})
              and not any(getattr(x, "closed_slots", None) for x in lab.checkers), rec)
        return
    hon = honest_seats(lab)
    hd = head_digest(req.body["old_head"])
    share = int(bal * 0.5) if isinstance(bal, int) else None
    check("anyone.payer_convicted_and_slashed", bo.account in R.convicted and R.account_burned.get(bo.account) == bal,
          f"balance {bal}")
    check("anyone.stake_burned_whole_bounty_paid_apart", rec["share"] == share and
          R.bounty.get("x-outsider") == share and R.burned - burned0 == bal and
          getattr(R, "bounty_paid", 0) == share and share < (bal or 1),
          f"burned {R.burned - burned0} of {bal}; bounty {share} from the bounty fund")
    check("anyone.slot_closed_at_every_honest_seat", all(hd in getattr(x, "closed_slots", {}) for x in hon) and
          rec["reached"] == len(hon), f"{rec['reached']} of {len(hon)} honest seats; broadcast {secs:.2f} s")
    check("anyone.silent_seats_not_reached", all(not getattr(lab.net.checkers[s], "closed_slots", None)
                                                 for s in silent))
    rec2 = lab.report_caught(req, "y-second")
    check("anyone.second_report_pays_no_second_bounty", rec2 is rec and rec["reports"] == 2 and
          "y-second" not in R.bounty and R.bounty["x-outsider"] == share)

    R.convicted.pop(bo.account)
    lab.set_behavior(silent, "honest")
    good = bo.sign_owner(bo.build([{"payee": al.account, "amount": 1}], []))
    sp = signer_places(P, R, good.body["old_head"])
    why_s = []
    for s in sp:
        ch = lab.net.checkers[s]
        try:
            ch.sign(good)
            why_s.append("signed")
        except (Refused, Silent) as e:
            why_s.append(getattr(e, "why", str(e)))
    closed = [w for w in why_s if "slot is closed" in w]
    hon_sp = [s for s in sp if s not in silent]
    check("again.every_honest_signer_refuses_the_closed_slot", len(closed) == len(hon_sp),
          f"{len(closed)} of {len(sp)} places refuse it as closed ({len(sp) - len(hon_sp)} were silent at the broadcast: "
          f"{[w for s, w in zip(sp, why_s) if s in silent]})")
    vp = verifier_places(P, R, good.body["old_head"])
    shut = [s for s in vp if caught_closed(P, lab.net.checkers[s], good.body["old_head"])]
    check("again.every_honest_checker_holds_the_slot_closed", set(shut) == set(vp) - set(silent),
          f"{len(shut)} of {len(vp)}; silent at the broadcast among them {sorted(set(vp) & set(silent))}, "
          f"closed there {[s for s in silent if getattr(lab.net.checkers[s], 'closed_slots', None)]}")
    R.convicted[bo.account] = rec["body"]

def t_signer():
    P = P_of()
    lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=12)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    req = double_fold_req(bo, lab.credit(c, 0))
    try:
        bo.collect(req)
        got = "certified"
    except (Stall, Refused) as e:
        got = type(e).__name__
    rec = getattr(R, "caught", {}).get(head_digest(req.body["old_head"]))
    sp = signer_places(P, R, req.body["old_head"])
    check("signer.refuses_and_broadcasts", got != "certified" and rec is not None and rec["finder"] in sp and
          bo.account in R.convicted, f"{got}; finder {None if rec is None else rec['finder']}")
    check("signer.slot_closed_everywhere", rec is not None and rec["reached"] == len(honest_seats(lab)),
          None if rec is None else f"{rec['reached']} of {len(honest_seats(lab))}")

def main():
    t_params()
    t_anyone_again_forged(True)
    t_anyone_again_forged(False)
    t_signer()
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} pass, {time.time() - T0:.0f} s", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"preset": PRESET, "pass": n, "total": len(RES), "seconds": round(time.time() - T0, 1), "checks": RES},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
