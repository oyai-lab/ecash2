import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Refused, default_params, consortium_check
from ecash2 import wirejury as WJ
from ecash2 import misstally

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "wire_sitout_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def raw(lab, payee, amount, n=[0]):
    n[0] += 1
    return {"rail": "ACH", "ext_id": f"SO-{n[0]:06d}", "amount": amount, "payee": payee,
            "epoch": lab.roster.current()}

def main():
    P = default_params()
    check("params.count_on_in_intro126", P.wire_stake_count and P.wire_jury == 256)
    lab = Lab(P, seats=400, seed=61)
    r = lab.roster
    amt = 500_000_000
    w = raw(lab, "p1", amt)
    js = WJ.jury(r, w)
    honest = [s for s in js if lab.net.checkers[s].behavior == "honest"]
    s = honest[0]
    share = WJ.counted(r.wire_jury, amt)
    e = r.current()
    r.__dict__.setdefault("wire_signed", {})[(e, s)] = (r.stake[s] - share + 1, [])
    before = {k: v for k, v in r.__dict__.items() if k not in ("wire_signed",)}.keys()
    q = WJ.sign_parallel(lab.net.checkers, js, w) if r.wire_jury.get("echo") is not None else \
        {x: WJ.sign_record(lab.net.checkers[x], w) for x in js}
    ok = consortium_check(r, w, q) is None
    check("sitout.seat_does_not_sign", s not in q, f"seat {s}")
    check("sitout.wire_certified_without_it", ok and len(q) >= 171, f"{len(q)} of 256 signed")
    try:
        WJ.sign_record(lab.net.checkers[s], w)
        check("plain.refusal_is_ordinary_Refused", False, "signed")
    except Refused as x:
        check("plain.refusal_is_ordinary_Refused", type(x) is Refused and "pass its stake" in str(x), x)
    after = set(r.__dict__.keys())
    new = sorted(after - set(before) - {"wire_signed"})
    check("plain.no_excused_state", all("excus" not in k and "sit" not in k for k in new)
          and r.wire_signed[(e, s)][0] == r.stake[s] - share + 1, f"new roster fields {new}")
    paid = WJ.paid_seats(r, w, q)
    check("unpaid.not_in_paid_seats", s not in paid and len(paid) == len(q), f"{len(paid)} paid")

    lab.tick()
    w2 = raw(lab, "p2", amt)
    js2 = WJ.jury(r, w2)
    quiet = next(x for x in js2 if lab.net.checkers[x].behavior == "honest" and x != s)
    lab.net.checkers[quiet].behavior = "silent"
    q2 = WJ.sign_parallel(lab.net.checkers, js2, w2) if r.wire_jury.get("echo") is not None else {}
    lab.net.checkers[quiet].behavior = "honest"
    check("same.silent_seat_absent_alike", quiet not in q2 and quiet not in WJ.paid_seats(r, w2, q2)
          and consortium_check(r, w2, q2) is None, f"{len(q2)} of 256")

    w3 = raw(lab, "p3", amt)
    while s not in WJ.jury(r, w3):
        w3 = raw(lab, "p3", amt)
    try:
        check("next.signs_again_next_epoch", bool(WJ.sign_record(lab.net.checkers[s], w3)))
    except Refused as x:
        check("next.signs_again_next_epoch", False, x)

    src = open(misstally.__file__).read()
    check("tally.wire_juries_not_in_miss_tally_as_built", "wire" not in src.split("from . import bls")[1],
          "misstally reads payment heads only (juries, slot, statement_msg); a wire's absent seats make no statement")
    n = sum(1 for x in RES if x["pass"])
    print(f"{n} of {len(RES)}", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "gapB_wire_sitout_test", "pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "results": RES, "basis": "MEASURED, 2-core cloud container"}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
