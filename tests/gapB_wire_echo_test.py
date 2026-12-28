import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import wirejury as WJ
from ecash2.core import Lab, Params, Refused, consortium_check, default_params

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "wire_echo_test.json")
D = 1_000_000

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def rec(lab, ext, amount):
    return {"rail": "ACH", "ext_id": ext, "amount": amount, "payee": "p", "epoch": lab.roster.current()}

def t_default():
    check("default.on_in_intro126", default_params().wire_echo is True)
    check("default.off_in_Params", Params().wire_echo is False)
    try:
        Params(wire_echo=True)
        check("default.needs_wire_jury", False, "accepted")
    except ValueError as e:
        check("default.needs_wire_jury", True, e)

def t_once():
    P = default_params()
    L = Lab(P, seats=300, seed=41, stake=2_000 * D)
    a, b = rec(L, "ONCE-1", 5 * D), rec(L, "ONCE-1", 6 * D)
    s = WJ.jury(L.roster, a)[0]
    WJ.sign_record(L.net.checkers[s], a)
    try:
        WJ.sign_record(L.net.checkers[s], b)
        check("once.second_record_of_a_transfer_refused", False, "signed")
    except Refused as e:
        check("once.second_record_of_a_transfer_refused", True, e)
    try:
        WJ.sign_record(L.net.checkers[s], a)
        check("once.same_record_again_signed", True)
    except Refused as e:
        check("once.same_record_again_signed", False, e)

def double(echo: bool):
    P = default_params(wire_echo=echo)
    L = Lab(P, seats=300, seed=43, stake=2_000 * D)
    a, b = rec(L, "DBL-1", 10 * D), rec(L, "DBL-1", 11 * D)
    js = WJ.jury(L.roster, a)
    rot, hon = js[:86], js[86:]
    for s in rot:
        L.net.checkers[s].behavior = "rotten"
    qa, qb = {}, {}

    def run(seats, w, q):
        q.update(WJ.sign_parallel(L.net.checkers, seats, w))
    ts = [threading.Thread(target=run, args=(rot + hon[:85], a, qa)),
          threading.Thread(target=run, args=(rot + hon[85:], b, qb))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ina, inb = consortium_check(L.roster, a, qa) is None, consortium_check(L.roster, b, qb) is None
    return ina, inb, len(qa), len(qb)

def t_double():
    ina, inb, na, nb = double(False)
    check("double.off_both_records_enter", ina and inb, f"signatures {na} and {nb}")
    ina, inb, na, nb = double(True)
    check("double.on_neither_enters", not ina and not inb, f"signatures {na} and {nb} (86 rotten)")

def t_honest():
    P = default_params()
    L = Lab(P, seats=300, seed=47, stake=2_000 * D)
    w = L.wire("p", 5 * D)
    check("honest.wire_signed_by_all_256_and_enters", len(w["quorum"]) == 256 and
          consortium_check(L.roster, w["wire"], w["quorum"]) is None, len(w["quorum"]))
    a, b = L.open_account("a", 50 * D), L.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1 * D}])
    b.pay([], [L.credit(c, 0)])
    check("honest.account_opens_pays_folds", b.balance() >= 1 * D, b.balance())

def bench(arms=4):
    out = {k: {"wire": [], "pay": [], "fold": []} for k in ("on", "off")}
    labs = {}
    for k, echo in (("on", True), ("off", False)):
        P = default_params(wire_echo=echo)
        L = Lab(P, seats=300, seed=53, stake=2_000 * D)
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
    med = {k: {x: round(statistics.median(v[x]), 3) for x in v} for k, v in out.items()}
    r = {x: round(med["on"][x] / med["off"][x], 3) for x in ("wire", "pay", "fold")}
    check("latency.pay_and_fold_within_10_percent", r["pay"] <= 1.10 and r["fold"] <= 1.10,
          f"on/off {r}; medians s {med}")
    return {"medians_s": med, "ratio_on_off": r, "arms": arms}

def main():
    t_default()
    t_once()
    t_double()
    t_honest()
    lat = bench(int(os.environ.get("GAPB_ARMS", "4")))
    npass = sum(r["pass"] for r in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "latency": lat, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
