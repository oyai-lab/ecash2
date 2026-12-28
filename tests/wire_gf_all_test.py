import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, Stall, wire_msg, wire_verifier_places
from ecash2 import gf_stage1 as s1

SMALL = dict(n=5, m=7, v=5, u=4)
OUT = []

def check(name, cond, detail=""):
    OUT.append({"check": name, "pass": bool(cond), "detail": str(detail)[:300]})
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def lab_for(on):
    P = Params(**SMALL, hidden_amounts=True, profile="banknote")
    P.wire_gf_all = on
    lab = Lab(P, seats=40, seed=11, stake=20_000_000_000)
    g = s1.GFNet(lab)
    return P, lab, g

def forge(lab, w, tag):

    fake = {"rail": "ACH", "ext_id": f"ACH-forged-{tag}", "amount": 300_000_000, "payee": w.account,
            "epoch": lab.roster.current()}
    q = {c.seat: c.sk.sign(wire_msg(fake)).signature.hex() for c in lab.checkers}
    for s in wire_verifier_places(lab.P, lab.roster, fake):
        lab.net.checkers[s].behavior = "rotten"
    return fake, q

def try_pay(w, fold):
    try:
        w.pay([], [fold])
        return ""
    except (Refused, Stall) as e:
        return getattr(e, "why", str(e))

def try_pay_out(w, payee):
    try:
        w.pay([{"payee": payee.account, "amount": 50_000_000}], [])
        return ""
    except (Refused, Stall) as e:
        return getattr(e, "why", str(e))

def main():
    t0 = time.time()
    rows = {}

    for on in (False, True):
        P, lab, g = lab_for(on)
        w = lab.open_account(f"h_{on}", 0)
        fold, rw = s1.wire(lab, g, w.account, 300_000_000)
        c, r = s1.pay(lab, g, w, [], [fold])
        check(f"honest wire, switch {'on' if on else 'off'}: opens an account and folds",
              bool(c.accept) and w.balance() == 300_000_000, str(w.balance()))

    for on in (False, True):
        P, lab, g = lab_for(on)
        w = lab.open_account(f"f_{on}", 0)
        fake, q = forge(lab, w, on)
        why = try_pay(w, {"kind": "wire", "wire": fake, "quorum": q})
        rows[f"forged_{on}"] = {"balance": w.balance(), "why": why}
        if on:
            check("forged wire, every checker rotten, switch on: refused, nothing added",
                  w.balance() == 0 and ("at this signer" in why or "will not record" in why), why)
        else:
            check("forged wire, every checker rotten, switch off: $300 from nothing (the gap of notes §2 (b))",
                  w.balance() == 300_000_000, why)

    P, lab, g = lab_for(True)
    w = lab.open_account("g3", 0)
    fake, q = forge(lab, w, "g3")
    for c in lab.checkers:
        c.gf_wire = lambda seat, wire, _all=set(q): set(_all)
    why = try_pay(w, {"kind": "wire", "wire": fake, "quorum": q}) or (getattr(w, "accept_error", None) or "")
    other = lab.open_account("g3_payee", 0)
    onward = try_pay_out(w, other)
    rows["consortium_only"] = {"signed_balance": w.balance(), "why": why, "onward": onward,
                               "payee_balance": other.balance()}
    check("forged wire, checkers and head's signers fooled, switch on: the consortium will not record it, so the "
          "head is signed but never accepted and nothing can be spent onward",
          "will not record" in why and onward != "" and other.balance() == 0, f"{why}; onward: {onward}")

    P, lab, g = lab_for(True)
    w = lab.open_account("g2", 0)
    fake, q = forge(lab, w, "g2")
    lab.roster.gf_vote = lambda seat, wire, _all=set(q): set(_all)
    why = try_pay(w, {"kind": "wire", "wire": fake, "quorum": q})
    check("forged wire, checkers and consortium fooled, switch on: the head's signers refuse it",
          w.balance() == 0 and "at this signer" in why, why)

    P, lab, g = lab_for(True)
    w = lab.open_account("late", 0)
    fold, rw = s1.wire(lab, g, w.account, 300_000_000)
    some = next(iter(fold["quorum"]))
    check("a seat of the wire's epoch vouches for the honest signers", some in g.check_wire(some, fold["wire"]))
    check("a seat outside the wire's epoch vouches for none", g.check_wire("s99999", fold["wire"]) == set())

    P, lab, g = lab_for(True)
    w = lab.open_account("noview", 0)
    fold, rw = s1.wire(lab, g, w.account, 300_000_000)
    for c in lab.checkers:
        c.gf_wire = None
    why = try_pay(w, fold)
    check("switch on, signers with no Guy Fawkes view: the wire is refused, not waved through",
          w.balance() == 0 and ("cannot check" in why), why)

    ok = all(r["pass"] for r in OUT)
    print(f"{sum(r['pass'] for r in OUT)} of {len(OUT)} pass, {time.time() - t0:.0f} s", flush=True)
    os.makedirs("results", exist_ok=True)
    with open("results/wire_gf_all_test.json", "w") as f:
        json.dump({"checks": OUT, "rows": rows, "seconds": round(time.time() - t0, 1)}, f, indent=1)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
