import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, default_params, seed_preset, consortium_check,
                         acceptance_ok, wire_msg)
from ecash2 import wirejury as WJ

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "wire_default_test.json")
OFF = dict(wire_jury=0, wire_canon=False, wire_cap_stakes=False, wire_stake_count=False, wire_cap_86=False,
           wire_echo=False, ring_wire_jury=False, wire_redraw=False)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D = default_params()
    check("params.default_wire_jury_256_171", D.wire_jury == 256 and WJ.need(256) == 171 and WJ.overlap(256) == 86)
    check("params.default_canon_and_stake_cap", D.wire_canon and D.wire_cap_stakes and D.wire_cap == 0)
    check("params.default_stake_count_on_as_share", D.wire_stake_count is True and not D.wire_stake_whole)
    P0, I = Params(), Params(**seed_preset("intro122"))
    check("params.off_unchanged", P0.wire_jury == 0 and not P0.wire_cap_stakes and I.wire_jury == 0
          and not I.wire_cap_stakes)
    try:
        Params(wire_cap_stakes=True)
        check("params.cap_stakes_needs_wire_jury", False, "accepted")
    except ValueError as e:
        check("params.cap_stakes_needs_wire_jury", True, e)
    check("params.override_gives_earlier_intro126", default_params(**OFF).wire_jury == 0)

def t_cap():
    P = default_params(wire_cap_86=False, wire_stake_count=False,
                       wire_head_once=False)
    lab = Lab(P, seats=400, seed=23)
    r, e = lab.roster, lab.roster.current()
    st = sorted(r.stake.get(s, 0) for s in r.epochs[e])
    want = sum(st[:171])
    cap = WJ.cap_of(r, {"epoch": e})
    check("cap.sum_of_171_smallest_stakes", cap == want == WJ.cap_from_stakes(r, e, 256), f"{cap} micro-dollars")
    a = lab.open_account("a", 1_000_000)
    big = {"rail": "ACH", "ext_id": "BIG-1", "amount": cap + 1, "payee": a.account, "epoch": e,
           "at": WJ.head_ref(a.head)}
    js = WJ.jury(r, big)
    honest = [s for s in js if lab.net.checkers[s].behavior == "honest"]
    try:
        WJ.sign_record(lab.net.checkers[honest[0]], big)
        check("cap.honest_seat_refuses_above_cap", False, "signed")
    except Refused as x:
        check("cap.honest_seat_refuses_above_cap", True, x)
    q = {s: lab.net.checkers[s].sk.sign(wire_msg(big)).signature.hex() for s in js}
    why = consortium_check(r, big, q)
    check("cap.check_refuses_above_cap_even_fully_signed", why is not None and "cap" in why, why)
    ws = lab.wires(a.account, cap + cap // 2)
    check("cap.wires_split_under_cap", len(ws) == 2 and all(w["wire"]["amount"] <= cap for w in ws) and
          all(consortium_check(r, w["wire"], w["quorum"]) is None for w in ws), [w["wire"]["amount"] for w in ws])
    low = min(r.epochs[e], key=lambda s: r.stake.get(s, 0))
    r.stake[low] = r.stake[low] // 2
    cap2 = WJ.cap_of(r, {"epoch": e})
    check("cap.burn_lowers_cap_at_once", cap2 < cap, f"{cap} then {cap2}")

def t_flow():
    P = default_params()
    lab = Lab(P, seats=400, seed=29)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    w = lab.wire(a.account, 2_000)
    names = w["wire"].get("at", {}).get("index") == a.head["index"]
    ok_w = consortium_check(lab.roster, w["wire"], w["quorum"]) is None and len(w["quorum"]) >= 171
    c = a.pay([{"payee": b.account, "amount": 400_000}], [w])
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("flow.wire_names_head_signed_by_its_jury", names and ok_w, f"{len(w['quorum'])} signatures")
    check("flow.pay_and_fold_accepted", acceptance_ok(P, lab.roster, c) is None and
          acceptance_ok(P, lab.roster, c2) is None)
    js = set(WJ.jury(lab.roster, w["wire"]))
    off = [ch.seat for ch in lab.checkers if ch.seat not in js]
    fw = dict(w["wire"], ext_id="FORGED-1")
    on = sorted(js)[:170]
    q = {s: lab.net.checkers[s].sk.sign(wire_msg(fw)).signature.hex() for s in off + on}
    why = consortium_check(lab.roster, fw, q)
    check("flow.seats_off_the_jury_count_for_nothing", why is not None and "170" in why,
          f"{len(off)} seats off the jury and 170 on it signed: {why}")

def t_third():
    P = default_params()
    lab = Lab(P, seats=400, rotten=1 / 3, seed=31)
    rot = {c.seat for c in lab.checkers if c.behavior == "rotten"}
    a = lab.open_account("a", 5_000_000)
    worst = 0
    for k in range(20):
        w = lab.wire(a.account, 1_000)
        js = WJ.jury(lab.roster, w["wire"])
        worst = max(worst, len(rot & set(js)))
        a.pay([], [w])
    check("third.no_jury_reaches_171_rotten", worst < 171, f"20 heads; most rotten on one jury {worst} of 256")

def t_count():
    P = default_params(wire_stake_count=True)
    lab = Lab(P, seats=400, seed=37, stake=400_000_000)
    a = lab.open_account("a", 50_000_000)
    w = lab.wire(a.account, 1_000_000)
    ok = consortium_check(lab.roster, w["wire"], w["quorum"]) is None
    check("count.intro126_with_stake_count_passes", ok)
    lab2 = Lab(P, seats=400, seed=37)
    try:
        lab2.open_account("a", 1_900_000_000)
        check("count.past_a_seats_stake_refused", False, "opened")
    except Refused as x:
        check("count.past_a_seats_stake_refused", True, x)

def t_latency(n=8):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = default_params() if on else default_params(**OFF)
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
    check("latency.measured", True, f"pay (with the wire folded in) {rp:.3f}, fold {rf:.3f}, wire record {rw:.3f} of "
          f"off ({n} an arm, interleaved, MEASURED)")

import sys as _s
ONLY = _s.argv[1:]
for f in [g for g in (t_params, t_cap, t_flow, t_third, t_count, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "wire_default_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
           "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
