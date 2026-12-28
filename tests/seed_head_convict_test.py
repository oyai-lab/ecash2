import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset,
                         double_body_payer, owner_msg, body_digest, deser, ser)
from nacl.signing import SigningKey

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_head_convict_test.json")
SEATS = 320

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def J(on=True, **more):
    return Params(**seed_preset("c64", signers="v3933", payer_convict=True, head_convict=on, **more))

def lab_of(P, seed=7):
    lab = Lab(P, seats=SEATS, seed=seed)
    return lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0), lab.open_account("c", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def t_params():
    check("params.off_by_default", Params().head_convict is False)
    bad = []
    for kw in (dict(payer_convict=False), dict(ring_settle=True)):
        try:
            Params(**seed_preset("c64", head_convict=True, **dict(dict(payer_convict=True), **kw)))
            bad.append(kw)
        except ValueError:
            pass
    try:
        Params(head_convict=True, payer_convict=True)
        bad.append("no seed_table")
    except ValueError:
        pass
    check("params.needs_and_clashes", not bad, bad)

def two_bodies(P, seed):
    lab, a, b, c = lab_of(P, seed)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    x = a.collect(a.build(out(b), [], epoch=r.current()))
    bal = a.head["balance"]
    y = a.build(out(c, 2_000_000), [], epoch=r.current())
    why = refuses(lambda: a.collect(y))
    return lab, a, b, c, x, y, why, bal

def t_convict():
    lab, a, b, c, x, y, why, bal = two_bodies(J(), 12)
    r = lab.roster
    acct = a.head["account"]
    ev = r.__dict__.get("double_evidence", {}).get(acct)
    check("convict.refused_and_convicted", why is not None and acct in r.convicted and
          r.account_burned.get(acct) == bal, f"{why}; burned {r.account_burned.get(acct)} of balance {bal}")
    check("convict.evidence_rechecks", ev is not None and double_body_payer(J(), r, *ev)
          == acct)
    why1 = refuses(lambda: a.acceptance(x))
    why2 = refuses(lambda: a.pay(out(b)))
    check("convict.no_later_payment", why1 is not None and why2 is not None, f"{why1} | {why2}")

def t_off():
    lab, a, b, c, x, y, why, bal = two_bodies(J(on=False), 12)
    check("off.refused_not_convicted", why is not None and a.head["account"] not in lab.roster.convicted, why)

def t_frame():
    P = J()
    lab, a, b, c = lab_of(P, 14)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    x = a.collect(a.build(out(b), [], epoch=r.current()))
    y = a.build(out(c, 2_000_000), [], epoch=r.current())
    k = SigningKey.generate()
    y.owner = {"vk": k.verify_key.encode().hex(), "sig": k.sign(owner_msg(body_digest(y.body))).signature.hex()}
    why = refuses(lambda: a.collect(y))
    check("frame.stranger_body_convicts_nobody", why is not None and a.head["account"] not in r.convicted and
          double_body_payer(P, r, x, y) is None, why)

def signed(a, cert):
    cert.owner = a.owner_sign(owner_msg(body_digest(cert.body)))
    return cert

def t_resign():
    P = J()
    lab, a, b, c = lab_of(P, 15)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    x = signed(a, a.build(out(b), [], epoch=r.current()))
    y = deser(ser(x))
    y.body["new_head"]["round"] = x.body["new_head"]["round"] + 1
    y.owner = a.owner_sign(owner_msg(body_digest(y.body)))
    check("resign.same_content_convicts_nobody", double_body_payer(P, r, x, y) is None)
    z = signed(a, a.build(out(c, 2_000_000), [], epoch=r.current()))
    check("resign.control_other_content_convicts", double_body_payer(P, r, x, z) == a.head["account"])

def t_release():
    P = J()
    lab, a, b, c = lab_of(P, 16)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    x = signed(a, a.build(out(b), [], epoch=r.current()))
    z = signed(a, a.build(out(c, 2_000_000), [], epoch=r.current()))
    check("release.control_without_release_convicts", double_body_payer(P, r, x, z) == a.head["account"])
    z.releases = [{"body": x.body}]
    check("release.named_release_convicts_nobody", double_body_payer(P, r, x, z) is None)

def t_honest():
    P = J()
    lab, a, b, c = lab_of(P, 17)
    for _ in range(3):
        a.pay(out(b))
    check("honest.three_payments_no_conviction", not lab.roster.convicted and a.head["index"] == 4,
          f"index {a.head['index']}")

def main():
    for t in (t_params, t_convict, t_off, t_frame, t_resign, t_release, t_honest):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
