import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, default_params, consortium_check, acceptance_ok,
                         wire_msg)
from ecash2 import wirejury as WJ

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "wire_share_test.json")
STAKE = 22_000_000

def labp(**kw):

    return default_params(**{"tier_pools": False, **kw})

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_numbers():
    check("numbers.overlap_86", WJ.overlap(256) == 86)
    check("numbers.share_rounds_up", WJ.share(86_000_000, 256) == 1_000_000 and WJ.share(86_000_001, 256) == 1_000_001
          and WJ.share(1, 256) == 1)
    check("numbers.counted_whole_or_share", WJ.counted({"m": 256}, 860) == 10 and
          WJ.counted({"m": 256, "whole": True}, 860) == 860)
    try:
        Params(wire_jury=256, wire_stake_whole=True)
        check("numbers.whole_needs_count", False, "accepted")
    except ValueError as e:
        check("numbers.whole_needs_count", True, e)
    check("numbers.params_off", Params().wire_stake_count is False and Params().wire_stake_whole is False)

def t_default():
    D = default_params()
    check("default.count_on_share", D.wire_stake_count is True and D.wire_stake_whole is False, "intro126")

def raw(lab, payee, amount, n=[0]):
    n[0] += 1
    return {"rail": "ACH", "ext_id": f"SH-{n[0]:06d}", "amount": amount, "payee": payee, "epoch": lab.roster.current()}

def sign_all(lab, w):
    q = {}
    for s in WJ.jury(lab.roster, w):
        try:
            q[s] = WJ.sign_record(lab.net.checkers[s], w)
        except Refused:
            pass
    return q

def t_share():
    P = labp()
    lab = Lab(P, seats=400, seed=51)
    r = lab.roster
    fit = 86 * STAKE - 86
    w = raw(lab, "p", fit)
    q = sign_all(lab, w)
    e = r.current()
    tallies = {s: v[0] for (ee, s), v in r.wire_signed.items() if ee == e}
    check("share.fit_signed_tally_is_86th", len(q) == 256 and consortium_check(r, w, q) is None
          and set(tallies.values()) == {STAKE - 1}, f"{len(q)} of 256 signed; each counted {set(tallies.values())}")
    lab.tick()
    big = raw(lab, "p", fit + 172)
    q = sign_all(lab, big)
    check("share.past_stake_refused_by_every_honest_seat", len(q) == 0 and consortium_check(r, big, q) is not None,
          f"{len(q)} of 256 signed")
    lab.tick()
    b = lab.open_account("b", 1_000_000)
    w1 = lab.wire(b.account, 1_000_000_000)
    ok1 = consortium_check(r, w1["wire"], w1["quorum"]) is None
    w2 = lab.wire(b.account, 1_000_000_000)
    ok2 = consortium_check(r, w2["wire"], w2["quorum"]) is None
    same = set(WJ.jury(r, w1["wire"])) == set(WJ.jury(r, w2["wire"]))
    check("share.same_head_adds_up_second_refused", ok1 and not ok2 and same,
          f"first in {ok1}, second in {ok2}, same jury {same}, second got {len(w2['quorum'])} signatures")
    lab.tick()
    s0 = WJ.jury(r, w2["wire"])[0]
    w3 = raw(lab, "p", 1_000_000_000)
    while s0 not in WJ.jury(r, w3):
        w3 = raw(lab, "p", 1_000_000_000)
    try:
        WJ.sign_record(lab.net.checkers[s0], w3)
        check("share.signs_again_next_epoch", True)
    except Refused as x:
        check("share.signs_again_next_epoch", False, x)

def t_rotten():
    P = labp()
    lab = Lab(P, seats=400, seed=53)
    r = lab.roster
    w = raw(lab, "p", 1_500_000_000)
    js = WJ.jury(r, w)
    hon, rot = lab.net.checkers[js[0]], lab.net.checkers[js[1]]
    rot.behavior = "rotten"
    e = r.current()
    WJ.sign_record(hon, w)
    WJ.sign_record(rot, w)
    w2 = raw(lab, "p", 1_500_000_000)
    WJ.sign_record(rot, w2)
    try:
        WJ.sign_record(hon, w2)
        hon_signed = True
    except Refused:
        hon_signed = False
    named = WJ.over_stake(r, e)
    check("rotten.named_honest_not", rot.seat in named and hon.seat not in named and not hon_signed,
          named.get(rot.seat))

def t_whole():
    P = labp(wire_stake_whole=True)
    lab = Lab(P, seats=400, seed=37)
    try:
        lab.open_account("a", 30_000_000)
        check("whole.first_build_reproduced", False, "opened")
    except Refused as x:
        check("whole.first_build_reproduced", True, x)
    lab2 = Lab(labp(), seats=400, seed=37)
    a = lab2.open_account("a", 30_000_000)
    check("whole.share_opens_same_wire", a.head is not None, "$30 opens under the share (86th $0.35)")

def t_cover(trials=30):
    P = labp()
    lab = Lab(P, seats=400, seed=57)
    r = lab.roster
    import random
    rnd = random.Random(5)
    worst = 256
    for k in range(trials):
        w = raw(lab, "p", 1_000_000)
        js = WJ.jury(r, w)
        s1, s2 = set(rnd.sample(js, 171)), set(rnd.sample(js, 171))
        worst = min(worst, len(s1 & s2))
    amt = 1_892_000_000
    check("cover.two_approvals_share_86_and_cover", worst >= 86 and 86 * WJ.share(amt, 256) >= amt,
          f"fewest shared over {trials} pairs {worst}; 86 x share {86 * WJ.share(amt, 256)} >= {amt}")

def t_cap86():

    D = labp()
    check("cap86.on_in_intro126", D.wire_cap_86 and D.wire_cap_stakes)
    lab = Lab(labp(), seats=400, seed=61)
    r = lab.roster
    w = raw(lab, "p", 1)
    js = WJ.jury(r, w)
    want = sum(sorted(r.stake.get(s, 0) for s in js)[:86])
    c = WJ.s86(r, w)
    check("cap86.s86_is_86_smallest_on_its_jury", c == want == 86 * STAKE, f"{c} micro-dollars")
    at = raw(lab, "p", c)
    q = sign_all(lab, at)
    full = {s: lab.net.checkers[s].sk.sign(wire_msg(at)).signature.hex() for s in WJ.jury(r, at)}
    why = consortium_check(r, at, full)
    check("cap86.at_s86_refused_strict", len(q) == 0 and why is not None and "S_86" in why, why)
    lab.tick()
    under = raw(lab, "p", WJ.s86(r, raw(lab, "p", 1)) - 1)
    q = sign_all(lab, under)
    check("cap86.one_below_signed_and_admitted", len(q) == 256 and consortium_check(r, under, q) is None,
          f"{len(q)} of 256")
    low = min(js, key=lambda s: r.stake.get(s, 0))
    w2 = dict(w)
    before = WJ.s86(r, w2)
    r.stake[low] = r.stake[low] // 2
    check("cap86.burn_lowers_at_once", WJ.s86(r, w2) < before, f"{before} then {WJ.s86(r, w2)}")
    P = labp(wire_stake_count=False,
             wire_head_once=False)
    lab2 = Lab(P, seats=400, seed=63)
    a = lab2.open_account("a", 1_000_000)
    floor = WJ.s86_floor(lab2.roster, lab2.roster.current(), 256)
    ws = lab2.wires(a.account, 3 * floor)
    ok = all(x["wire"]["amount"] < WJ.s86(lab2.roster, x["wire"]) and
             consortium_check(lab2.roster, x["wire"], x["quorum"]) is None for x in ws)
    check("cap86.wires_split_each_under_its_s86", len(ws) == 4 and ok, [x["wire"]["amount"] for x in ws])
    try:
        Params(wire_jury=256, wire_cap_86=True)
        check("cap86.needs_cap_stakes", False, "accepted")
    except ValueError as e:
        check("cap86.needs_cap_stakes", True, e)

def t_latency(n=8):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = labp() if on else labp(wire_stake_count=False)
        lab = Lab(P, seats=400, seed=41)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf, tw = ({"off": [], "on": []} for _ in range(3))
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            w = lab.wire(a.account, 1_000)
            assert consortium_check(lab.roster, w["wire"], w["quorum"]) is None
            dw = time.perf_counter() - t
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}], [w])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tw[arm].append(dw)
                tp[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"wire_median_s": statistics.median(tw[arm]), "pay_median_s": statistics.median(tp[arm]),
                 "fold_median_s": statistics.median(tf[arm]), "pay_max_s": max(tp[arm]),
                 "fold_max_s": max(tf[arm])} for arm in tp}
    rw = out["on"]["wire_median_s"] / out["off"]["wire_median_s"]
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_wire=rw, ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.measured", True, f"wire record {rw:.3f}, pay (wire folded in) {rp:.3f}, fold {rf:.3f} of count "
          f"off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = sys.argv[1:]
for f in [g for g in (t_numbers, t_default, t_share, t_rotten, t_whole, t_cover, t_cap86, t_latency)
          if not ONLY or g.__name__ in ONLY]:
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "wire_share_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
           "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
