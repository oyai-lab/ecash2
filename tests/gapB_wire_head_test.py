import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, default_params, consortium_check, acceptance_ok
from ecash2 import wirejury as WJ

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "wire_head_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def raw(lab, payee, amount, at=None, n=[0]):
    n[0] += 1
    w = {"rail": "ACH", "ext_id": f"HD-{n[0]:06d}", "amount": amount, "payee": payee, "epoch": lab.roster.current()}
    if at is not None:
        w["at"] = at
    return w

def ok_wire(lab, w):
    return consortium_check(lab.roster, w["wire"], w["quorum"]) is None

def t_params():
    check("params.off_in_Params", Params().wire_head_once is False)
    D = default_params()
    check("params.on_in_intro126", D.wire_head_once is True and D.wire_echo and D.wire_canon)
    try:
        Params(wire_head_once=1)
        check("params.bool_only", False, "accepted")
    except ValueError as e:
        check("params.bool_only", True, e)
    lab = Lab(default_params(wire_canon=False), seats=300, seed=3)
    check("params.acts_only_with_canon", not lab.roster.wire_jury.get("head_once"))

def t_second():
    lab = Lab(default_params(), seats=400, seed=51)
    b = lab.open_account("b", 1_000_000)
    w1 = lab.wire(b.account, 10_000_000)
    w2 = lab.wire(b.account, 10_000_000)
    same = w1["wire"]["at"] == w2["wire"]["at"] and \
        set(WJ.jury(lab.roster, w1["wire"])) == set(WJ.jury(lab.roster, w2["wire"]))
    check("second.first_signed", ok_wire(lab, w1) and len(w1["quorum"]) >= 171, f"{len(w1['quorum'])} of 256")
    check("second.second_at_same_head_not_signed", same and not ok_wire(lab, w2) and len(w2["quorum"]) == 0,
          f"same head and jury {same}; {len(w2['quorum'])} signatures")
    s = next(x for x in WJ.jury(lab.roster, w2["wire"]) if lab.net.checkers[x].behavior == "honest")
    try:
        WJ.sign_record(lab.net.checkers[s], w2["wire"])
        check("second.refusal_is_rule_E", False, "signed")
    except Refused as x:
        check("second.refusal_is_rule_E", "rule E (wire)" in str(x) and "head" in str(x), x)
    try:
        sig = WJ.sign_record(lab.net.checkers[s], w1["wire"])
        check("second.same_wire_again_signed", bool(sig))
    except Refused as x:
        check("second.same_wire_again_signed", False, x)
    return lab, b, w1

def t_neither():
    P = default_params()
    lab = Lab(P, seats=400, seed=52)
    b = lab.open_account("b", 1_000_000)
    at = WJ.head_ref(b.head)
    w1, w2 = raw(lab, b.account, 5_000_000, at), raw(lab, b.account, 6_000_000, at)
    s = next(x for x in WJ.jury(lab.roster, w1) if lab.net.checkers[x].behavior == "honest")
    ch = lab.net.checkers[s]
    WJ.echo_in(ch, w2)
    signed = []
    for w in (w1, w2):
        try:
            WJ.sign_record(ch, w)
            signed.append(w["ext_id"])
        except Refused:
            pass
    check("neither.holding_two_at_one_head_signs_neither", signed == [], signed)

def t_moves(lab, b, w1):
    h0 = dict(b.head)
    c = b.pay([], [w1])
    okc = acceptance_ok(lab.P, lab.roster, c) is None
    check("moves.account_takes_wire_in", okc and b.head["index"] > h0["index"], f"index {h0['index']} -> "
          f"{b.head['index']}")
    w3 = lab.wire(b.account, 10_000_000)
    other = set(WJ.jury(lab.roster, w3["wire"])) != set(WJ.jury(lab.roster, w1["wire"]))
    check("moves.next_wire_names_new_head_own_jury_signed",
          w3["wire"]["at"]["index"] == b.head["index"] and other and ok_wire(lab, w3) and len(w3["quorum"]) >= 171,
          f"{len(w3['quorum'])} signatures; other jury {other}")

def t_redraw():
    lab = Lab(default_params(), seats=400, seed=54)
    b = lab.open_account("b", 1_000_000)
    w = lab.wire(b.account, 10_000_000)["wire"]
    lab.tick()
    wr = dict(w, epoch=lab.roster.current(), redraw=w["epoch"])
    r = lab.roster
    same = WJ.echo_digest(r, w) == WJ.echo_digest(r, wr) and WJ._slots(r, w) == WJ._slots(r, wr)
    s = WJ.jury(r, w)[0]
    held = lab.net.checkers[s].__dict__.get("wire_signed_ids", {})
    check("redraw.same_record_at_head", same and all(held.get(k) in (None, WJ.echo_digest(r, wr))
                                                     for k in WJ._slots(r, wr)))

def t_opening():
    lab = Lab(default_params(), seats=400, seed=55)
    w1, w2 = raw(lab, "p", 1_000_000), raw(lab, "p", 1_000_000)
    check("opening.slots_bank_transfer_only", WJ._slots(lab.roster, w1) == [WJ._slot(w1)])
    s = next(x for x in WJ.jury(lab.roster, w1) if x in WJ.jury(lab.roster, w2)
             and lab.net.checkers[x].behavior == "honest") if set(WJ.jury(lab.roster, w1)) & \
        set(WJ.jury(lab.roster, w2)) else None
    if s is None:
        check("opening.two_transfers_both_signed", True, "no shared seat in this draw")
        return
    try:
        WJ.sign_record(lab.net.checkers[s], w1)
        WJ.sign_record(lab.net.checkers[s], w2)
        check("opening.two_transfers_both_signed", True)
    except Refused as x:
        check("opening.two_transfers_both_signed", False, x)

def t_off():
    lab = Lab(default_params(wire_head_once=False), seats=400, seed=51)
    b = lab.open_account("b", 1_000_000)
    w1, w2 = lab.wire(b.account, 10_000_000), lab.wire(b.account, 10_000_000)
    check("off.second_signed_as_before", ok_wire(lab, w1) and ok_wire(lab, w2), f"{len(w2['quorum'])} signatures")

def t_split():
    P = default_params(wire_stake_count=False, wire_cap_stakes=False, wire_cap_86=False, wire_cap=200_000_000)
    lab = Lab(P, seats=400, seed=63)
    a = lab.open_account("a", 1_000_000)
    ws = lab.wires(a.account, 500_000_000)
    idx = [x["wire"]["at"]["index"] for x in ws]
    juries = {frozenset(WJ.jury(lab.roster, x["wire"])) for x in ws}
    taken = all("taken_in" in x and acceptance_ok(lab.P, lab.roster, x["taken_in"]) is None for x in ws[:-1])
    check("split.one_after_another_each_signed", len(ws) == 3 and all(ok_wire(lab, x) for x in ws) and
          idx == sorted(set(idx)) and len(juries) == 3 and taken and "taken_in" not in ws[-1],
          f"head numbers {idx}; {len(juries)} juries; amounts {[x['wire']['amount'] for x in ws]}")
    lab = Lab(default_params(wire_stake_count=False), seats=400, seed=63)
    a = lab.open_account("a", 1_000_000)
    floor = WJ.s86_floor(lab.roster, lab.roster.current(), 256)
    ws = lab.wires(a.account, 2 * floor)
    check("split.not_taken_in_next_refused", len(ws) == 3 and ok_wire(lab, ws[0]) and "take_in_refused" in ws[0]
          and not ok_wire(lab, ws[1]), f"{ws[0].get('take_in_refused', '')[:80]}; second {len(ws[1]['quorum'])} sigs")

def t_latency(n=8):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = default_params(wire_head_once=on)
        lab = Lab(P, seats=400, seed=41)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tw, tp = {"off": [], "on": []}, {"off": [], "on": []}
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            w = lab.wire(a.account, 1_000)
            t1 = time.perf_counter()
            assert ok_wire(lab, w), arm
            c = a.pay([{"payee": b.account, "amount": 1_000}], [w])
            t2 = time.perf_counter()
            assert acceptance_ok(P, lab.roster, c) is None, arm
            if i:
                tw[arm].append(t1 - t)
                tp[arm].append(t2 - t1)
    med = {k: {arm: statistics.median(v[arm]) for arm in v} for k, v in (("wire", tw), ("pay_fold", tp))}
    ratio = {k: med[k]["on"] / med[k]["off"] for k in med}
    TIMES.update({"median_s": med, "ratio_on_off": ratio, "n": n})
    check("latency.within_10_percent", all(x <= 1.10 for x in ratio.values()),
          {k: round(v, 3) for k, v in ratio.items()})

if __name__ == "__main__":
    t_params()
    lab, b, w1 = t_second()
    t_neither()
    t_moves(lab, b, w1)
    t_redraw()
    t_opening()
    t_off()
    t_split()
    if "--no-latency" not in sys.argv:
        t_latency()
    ok = all(r["pass"] for r in RES)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "gapB_wire_head_test", "pass": ok, "checks": RES, "times": TIMES,
                   "seconds": round(time.time() - T0, 1), "basis": "MEASURED, 2-core cloud container"}, f, indent=1)
    print(f"{sum(r['pass'] for r in RES)} of {len(RES)} pass in {time.time() - T0:.0f} s")
    sys.exit(0 if ok else 1)
