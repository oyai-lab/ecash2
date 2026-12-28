import copy
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import Lab, Params, Refused, seed_preset, body_digest, owner_msg
from seed_sampled_test import corrupt

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   "seed_signer_shape_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(shape):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0,
                                signer_no_proof=True, signer_shape=shape))

def t_params():
    check("params.off_by_default", Params().signer_no_proof is False and
          Params().signer_shape is False)
    try:
        Params(signer_shape=True)
        check("params.needs_signer_no_proof", False, "accepted")
    except ValueError as e:
        check("params.needs_signer_no_proof", True, e)

def lab_of(shape, seed):
    lab = Lab(P_of(shape), seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    return lab, a, b

def padded(lab, a, b, pad):
    req = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    req.body = copy.deepcopy(req.body)
    if pad == "field":
        req.body["zk"]["junk"] = "00" * 500_000
    else:
        req.body["zk"]["bal"] = req.body["zk"]["bal"][:2] + " " * 1_000_000 + req.body["zk"]["bal"][2:]
    ch = lab.net.checkers[lab.places(a)[0]]
    try:
        ch.sign(a.sign_owner(req))
        return None
    except Refused as e:
        return e.why

def t_pads(shape, seed):
    out = {}
    for n, pad in enumerate(("field", "spaces")):
        lab, a, b = lab_of(shape, seed + n)
        out[pad] = padded(lab, a, b, pad)
    return out

def t_open_pads(shape, seed):

    out = {}
    for n, pad in enumerate(("field", "payee")):
        P = Params(**seed_preset("c32", call_timeout=60.0, signer_no_proof=True, signer_shape=shape))
        lab = Lab(P, seats=120, seed=seed + n, stake=22_000_000)
        a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
        req = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
        req.body = copy.deepcopy(req.body)
        if pad == "field":
            req.body["junk"] = "0" * 1_000_000
        else:
            req.body["outputs"][0]["payee"] = "x" * 1_000_000
        ch = lab.net.checkers[lab.places(a)[0]]
        try:
            ch.sign(a.sign_owner(req))
            out[pad] = None
        except Refused as e:
            out[pad] = e.why
    return out

def main():
    t_params()
    off = t_pads(False, 61)
    check("asbuilt.field_signed", off["field"] is None, off["field"])
    check("asbuilt.spaces_signed", off["spaces"] is None, off["spaces"])
    on = t_pads(True, 61)
    check("shape.field_refused", on["field"] is not None and "the rules do not read" in on["field"], on["field"])
    check("shape.spaces_refused", on["spaces"] is not None and "the rules do not read" in on["spaces"], on["spaces"])
    oo, on_ = t_open_pads(False, 71), t_open_pads(True, 71)
    check("open_asbuilt.field_signed", oo["field"] is None, oo["field"])
    check("open_asbuilt.payee_signed", oo["payee"] is None, oo["payee"])
    check("open_shape.field_refused", on_["field"] is not None and "the rules do not read" in on_["field"], on_["field"])
    check("open_shape.payee_refused", on_["payee"] is not None and "the rules do not read" in on_["payee"], on_["payee"])
    lab, a, b = lab_of(True, 62)
    t = time.time()
    try:
        c = a.pay([{"payee": b.account, "amount": 1_000_000}])
        c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
        res = (c is not None, c2 is not None)
    except Exception as e:
        res = repr(e)[:200]
    check("honest.payment_and_fold_through", res == (True, True), f"{res}; {time.time() - t:.1f} s")
    lab.roster.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    ch = lab.net.checkers[lab.places(a)[0]]
    try:
        ch.sign(x)
        check("noproof.spoiled_bit_still_signed", True)
    except Refused as e:
        check("noproof.spoiled_bit_still_signed", False, e.why)
    ok = all(r["pass"] for r in RES)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "seed_signer_shape_test", "all_pass": ok, "seconds": round(time.time() - T0, 1),
                   "basis": "MEASURED, 2-core lab", "results": RES}, f, indent=1)
    print(("ALL PASS" if ok else "SOME FAILED") + f" in {time.time() - T0:.1f} s")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
