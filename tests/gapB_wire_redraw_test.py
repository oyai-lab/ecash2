import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import wirejury as WJ
from ecash2.core import (Lab, Params, Refused, Wallet, consortium_check, default_params, fee_for,
                         genesis_head, units_up, wire_msg, wire_nullifier, USD_RATE)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "wire_redraw_test.json")
D = 1_000_000

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(name, f, word=""):
    try:
        f()
        check(name, False, "accepted")
    except Refused as e:
        check(name, word in str(e), e)

def next_epoch(lab):
    lab.roster.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers})

def t_default():
    check("default.on_in_intro126", default_params().wire_redraw is True)
    check("default.off_in_Params", Params().wire_redraw is False)
    for name, kw in (("default.needs_wire_jury", {"wire_redraw": True}),
                     ("default.redraws_at_least_1", {"wire_redraw": True, "wire_jury": 256, "wire_redraws": 0})):
        try:
            Params(**kw)
            check(name, False, "accepted")
        except ValueError as e:
            check(name, True, e)

def stalled_lab(seed=61, silent=86):
    L = Lab(default_params(), seats=300, seed=seed, stake=2_000 * D)
    w = {"rail": "ACH", "ext_id": "ACH-00000001", "amount": 5 * D, "payee": "p", "epoch": L.roster.current()}
    js = WJ.jury(L.roster, w)
    for s in js[:silent]:
        L.net.checkers[s].behavior = "silent"
    r = L.wire("p", 5 * D)
    for s in js[:silent]:
        L.net.checkers[s].behavior = "honest"
    return L, r, js

def t_flow():
    L, r, js = stalled_lab()
    w0, q0 = r["wire"], r["quorum"]
    check("stall.jury_same_as_drawn", WJ.jury(L.roster, w0) == js)
    check("stall.170_sign_marked_stalled", len(q0) == 170 and r.get("stalled") is True, len(q0))
    check("stall.does_not_enter", consortium_check(L.roster, w0, q0) is not None, consortium_check(L.roster, w0, q0))
    refused("early.redraw_in_its_own_epoch_refused", lambda: L.redraw_wire(r), "not after")
    next_epoch(L)
    r1 = L.redraw_wire(r)
    w1, q1 = r1["wire"], r1["quorum"]
    j1 = WJ.jury(L.roster, w1)
    check("redraw.record_names_first_epoch", w1["redraw"] == w0["epoch"] and w1["epoch"] == w0["epoch"] + 1, w1)
    check("redraw.fresh_jury_differs", set(j1) != set(js) and len(j1) == 256, len(set(j1) & set(js)))
    check("redraw.enters_with_171_or_more", len(q1) >= 171 and "stalled" not in r1 and
          consortium_check(L.roster, w1, q1) is None, len(q1))
    check("redraw.one_nullifier", wire_nullifier(w0) == wire_nullifier(w1))
    q170 = dict(list(q1.items())[:170])
    why = consortium_check(L.roster, w1, q170)
    check("threshold.170_of_fresh_jury_refused", why is not None and "171" in str(why), why)
    paid = WJ.paid_seats(L.roster, w0, q0)
    check("unpaid.stalled_jury_pays_only_signers", len(paid) == 170 and not set(paid) & set(js[:86]), len(paid))
    check("unpaid.fresh_jury_pays_its_signers", set(WJ.paid_seats(L.roster, w1, q1)) == set(q1), len(q1))

    for _ in range(2):
        next_epoch(L)
    refused("limits.past_wire_redraws_refused", lambda: WJ.jury(L.roster, dict(w0, epoch=L.roster.current(),
                                                                                redraw=w0["epoch"])), "at most")
    s = j1[0]
    refused("limits.redraw_signed_outside_its_epoch_refused", lambda: WJ.sign_record(L.net.checkers[s], w1),
            "own epoch")
    Loff = Lab(default_params(wire_redraw=False), seats=300, seed=61, stake=2_000 * D)
    next_epoch(Loff)
    wr = {"rail": "ACH", "ext_id": "ACH-00000001", "amount": 5 * D, "payee": "p", "epoch": 1, "redraw": 0}
    why = consortium_check(Loff.roster, wr, {})
    check("limits.redraw_record_with_switch_off_refused", why is not None and "off" in str(why), why)

def t_rule_e():
    L, r, js = stalled_lab(seed=67)
    w0, q0 = r["wire"], r["quorum"]
    next_epoch(L)
    w1 = dict(w0, epoch=L.roster.current(), redraw=w0["epoch"])
    j1 = WJ.jury(L.roster, w1)
    both = [s for s in j1 if s in q0]
    check("ruleE.some_seat_on_both_juries", len(both) > 0, len(both))
    s = both[0]
    try:
        WJ.sign_record(L.net.checkers[s], w1)
        check("ruleE.signer_of_first_signs_its_redraw", True)
    except Refused as e:
        check("ruleE.signer_of_first_signs_its_redraw", False, e)
    s2 = both[1]
    refused("ruleE.redraw_with_other_amount_refused", lambda: WJ.sign_record(L.net.checkers[s2],
                                                                            dict(w1, amount=w1["amount"] + 1)),
            "rule E")

def t_open():
    L = Lab(default_params(), seats=300, seed=71, stake=2_000 * D)
    P, rate = L.P, USD_RATE
    wl = Wallet(P, L.roster, L.net, "o", kind="coin")
    L.__dict__.setdefault("_wallets", {})[wl.account] = wl
    amt = 50 * D + units_up(P.open_fee, rate) + units_up(P.min_fee, rate)
    w = {"rail": "ACH", "ext_id": "ACH-00000001", "amount": amt, "payee": wl.account, "epoch": L.roster.current()}
    js = WJ.jury(L.roster, w)
    for s in js[:86]:
        L.net.checkers[s].behavior = "silent"
    r = L.wire(wl.account, amt)
    for s in js[:86]:
        L.net.checkers[s].behavior = "honest"
    check("open.first_record_stalled", r.get("stalled") is True, len(r["quorum"]))
    next_epoch(L)
    r1 = L.redraw_wire(r)
    try:
        wl.head = genesis_head(wl.account, L.roster.current(), L.roster.issue_beacon(P, wl.account, r1), wl.hidden)
        wl.pay([], [r1], fee=fee_for(P, [], rate, wl.hidden))
        b = L.open_account("b", 0)
        c = wl.pay([{"payee": b.account, "amount": 1 * D}])
        b.pay([], [L.credit(c, 0)])
        check("open.account_on_redrawn_wire_opens_and_pays", b.balance() >= 1 * D, (wl.balance(), b.balance()))
    except Refused as e:
        check("open.account_on_redrawn_wire_opens_and_pays", False, e)
    try:
        L.roster.issue_beacon(P, wl.account, r)
        check("open.stalled_first_record_buys_no_second_beacon", False, "issued")
    except Refused as e:
        check("open.stalled_first_record_buys_no_second_beacon", True, e)
    w0 = r["wire"]
    late = {"kind": "wire", "wire": w0, "quorum": {s: L.net.checkers[s].sk.sign(wire_msg(w0)).signature.hex()
                                                   for s in js}}
    check("open.late_first_record_has_its_171", consortium_check(L.roster, w0, late["quorum"], True) is None)
    try:
        L.roster.issue_beacon(P, wl.account, late)
        check("open.late_first_record_credited_no_second_time", False, "issued")
    except Refused as e:
        check("open.late_first_record_credited_no_second_time", True, e)

def bench(arms=6):
    out = {k: {"wire": [], "pay": [], "fold": []} for k in ("on", "off")}
    labs = {}
    for k, on in (("on", True), ("off", False)):
        L = Lab(default_params(wire_redraw=on), seats=300, seed=73, stake=2_000 * D)
        labs[k] = (L, L.open_account("a", 200 * D), L.open_account("b", 0))
    for _ in range(arms):
        for k in ("on", "off"):
            L, a, b = labs[k]
            t = time.perf_counter()
            L.wire("p", 1 * D)
            out[k]["wire"].append(time.perf_counter() - t)
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1 * D}])
            out[k]["pay"].append(time.perf_counter() - t)
            t = time.perf_counter()
            b.pay([], [L.credit(c, 0)])
            out[k]["fold"].append(time.perf_counter() - t)
    med = {k: {x: statistics.median(v) for x, v in d.items()} for k, d in out.items()}
    ratio = {x: med["on"][x] / med["off"][x] for x in ("wire", "pay", "fold")}
    check("latency.pay_and_fold_within_10_percent", ratio["pay"] <= 1.10 and ratio["fold"] <= 1.10,
          {x: round(v, 3) for x, v in ratio.items()})
    return {"arms": arms, "median_s": med, "ratio_on_over_off": ratio}

if __name__ == "__main__":
    t_default()
    t_flow()
    t_rule_e()
    t_open()
    lat = bench(int(os.environ.get("ECASH2_ARMS", "6")))
    ok = all(r["pass"] for r in RES)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "gapB_wire_redraw_test", "pass": ok, "checks": RES, "latency": lat,
                   "seconds": round(time.time() - T0, 1), "env": "2-core cloud container (MEASURED)"}, f, indent=1)
    print(f"{sum(r['pass'] for r in RES)} of {len(RES)} PASS in {time.time() - T0:.0f} s")
    sys.exit(0 if ok else 1)
