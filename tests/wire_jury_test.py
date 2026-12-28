import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, Silent, seed_preset, consortium_check, wire_msg, acceptance_ok
from ecash2 import wirejury as WJ

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "wire_jury_test.json")
CAP = 10_000_000_000

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PW(**more):
    kw = dict(wire_jury=256, wire_cap=CAP, wire_stake_count=True)
    kw.update(more)
    return Params(**seed_preset("j128", **kw))

def raw_wire(lab, payee, amount, n=[0]):
    n[0] += 1
    return {"rail": "ACH", "ext_id": f"T-{n[0]:06d}", "amount": amount, "payee": payee, "epoch": lab.roster.current()}

def sigs(lab, w, seats):
    return {s: lab.net.checkers[s].sk.sign(wire_msg(w)).signature.hex() for s in seats}

def t_params():
    P = Params()
    check("params.off_by_default", P.wire_jury == 0 and P.wire_cap == 0 and P.wire_stake_count is False)
    for bad in (dict(wire_cap=5), dict(wire_stake_count=True), dict(wire_jury=3), dict(wire_jury=256, wire_cap=-1)):
        try:
            Params(**bad)
            check(f"params.refuses {bad}", False, "accepted")
        except ValueError as e:
            check(f"params.refuses {bad}", True, e)
    check("numbers.need_overlap", WJ.need(256) == 171 and WJ.overlap(256) == 86 and WJ.need(128) == 86,
          f"{WJ.need(256)}, {WJ.overlap(256)}, {WJ.need(128)}")

def t_jury_bar_third():
    P = PW()
    lab = Lab(P, seats=400, seed=3)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    c2 = b.pay([{"payee": a.account, "amount": 400_000}], [lab.credit(c, 0)])
    check("jury.accounts_open_and_pay", acceptance_ok(P, lab.roster, c2) is None)
    w = lab.wire(a.account, 1_000)
    js = WJ.jury(lab.roster, w["wire"])
    check("jury.256_seats_quorum_from_jury", len(js) == 256 and set(w["quorum"]) <= set(js) and
          len(w["quorum"]) >= 171 and consortium_check(lab.roster, w["wire"], w["quorum"]) is None,
          f"{len(w['quorum'])} signatures")
    w2 = raw_wire(lab, a.account, 1_000)
    j2 = WJ.jury(lab.roster, w2)
    check("bar.170_refused", consortium_check(lab.roster, w2, sigs(lab, w2, j2[:170])) is not None)
    check("bar.171_admitted", consortium_check(lab.roster, w2, sigs(lab, w2, j2[:171])) is None)
    outside = [s for s in lab.roster.epochs[w2["epoch"]] if s not in j2]
    check("bar.outside_count_nothing", consortium_check(lab.roster, w2, {**sigs(lab, w2, j2[:170]),
                                                                          **sigs(lab, w2, outside)}) is not None,
          f"{len(outside)} seats outside the jury")

    lab3 = Lab(PW(), seats=400, seed=5, rotten=1 / 3)
    rot = [c.seat for c in lab3.checkers if c.behavior == "rotten"]
    worst = 0
    for i in range(20):
        w3 = raw_wire(lab3, "x", 1_000)
        j3 = set(WJ.jury(lab3.roster, w3))
        worst = max(worst, len(j3 & set(rot)))
        if consortium_check(lab3.roster, w3, sigs(lab3, w3, rot)) is None:
            check("third.forged_wire_refused", False, f"admitted at draw {i}")
            break
    else:
        check("third.forged_wire_refused", True, f"20 draws; most rotten seats on one jury {worst} of 256")

def t_cap():
    P = PW(wire_cap=2_000_000)
    lab = Lab(P, seats=400, seed=7)
    a = lab.open_account("a", 900_000)
    w = lab.wire(a.account, 2_000_001)
    check("cap.honest_seats_refuse_above_cap", len(w["quorum"]) == 0 and
          consortium_check(lab.roster, w["wire"], w["quorum"]) is not None)
    w2 = raw_wire(lab, a.account, 2_000_001)
    check("cap.check_refuses_fully_signed", "cap" in (consortium_check(lab.roster, w2,
                                                       sigs(lab, w2, WJ.jury(lab.roster, w2))) or ""))
    ws = lab.wires(a.account, 5_000_000)
    juries = [frozenset(WJ.jury(lab.roster, x["wire"])) for x in ws]
    check("cap.split_into_capped_wires_each_its_jury",
          [x["wire"]["amount"] for x in ws] == [2_000_000, 2_000_000, 1_000_000] and len(set(juries)) == 3 and
          all(consortium_check(lab.roster, x["wire"], x["quorum"]) is None for x in ws))

def t_count():
    P = PW(wire_stake_whole=True)

    lab = Lab(P, seats=400, seed=9, stake=3_000_000)
    w = raw_wire(lab, "p", 2_000_000)
    js = WJ.jury(lab.roster, w)
    ch = lab.net.checkers[js[0]]
    s1 = WJ.sign_record(ch, w)
    again = WJ.sign_record(ch, w)
    check("count.same_wire_counts_once", s1 == again and lab.roster.wire_signed[(lab.roster.current(), ch.seat)][0]
          == 2_000_000)
    w2 = dict(raw_wire(lab, "p", 1_500_000))
    while ch.seat not in WJ.jury(lab.roster, w2):
        w2 = dict(raw_wire(lab, "p", 1_500_000))
    try:
        WJ.sign_record(ch, w2)
        check("count.refuses_past_stake", False, "signed")
    except Refused as e:
        check("count.refuses_past_stake", True, e)
    lab.tick()
    w3 = dict(raw_wire(lab, "p", 1_500_000))
    while ch.seat not in WJ.jury(lab.roster, w3):
        w3 = dict(raw_wire(lab, "p", 1_500_000))
    try:
        WJ.sign_record(ch, w3)
        check("count.signs_again_next_epoch", True)
    except Refused as e:
        check("count.signs_again_next_epoch", False, e)
    rc = lab.net.checkers[js[1]]
    rc.behavior = "rotten"
    e = lab.roster.current()
    for amt in (2_000_000, 2_000_000):
        WJ.sign_record(rc, raw_wire(lab, "p", amt))
    named = WJ.over_stake(lab.roster, e)
    check("count.rotten_past_stake_named", rc.seat in named and ch.seat not in named, named.get(rc.seat))

def t_capfig():
    lab = Lab(PW(), seats=400, seed=3)
    e = lab.roster.current()
    f = WJ.cap_from_stakes(lab.roster, e, 256)
    check("capfig.need_smallest_stakes", f == 171 * lab.roster.stake[lab.checkers[0].seat], f)

def main():
    t_params()
    t_jury_bar_third()
    t_cap()
    t_count()
    t_capfig()
    fails = [r for r in RES if not r["pass"]]
    print(f"\n{len(RES) - len(fails)} of {len(RES)} passed, {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "seconds": round(time.time() - T0, 1),
               "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}}, open(OUT, "w"), indent=1)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
