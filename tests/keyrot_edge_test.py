import json
import os
import sys
import time

os.environ["ECASH2_KEY_ROTATION"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import attacks as A
from ecash2.core import DoubleSpendCaught, Params, Refused, Stall, fee_for, genesis_head, Wallet

RESULTS = []

def check(name, cond, detail=""):
    RESULTS.append({"check": name, "pass": bool(cond), "detail": detail})
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def fit(P, fold_window=None, unbond_epochs=None):

    if fold_window is not None:
        P.fold_window = fold_window
    if unbond_epochs is not None:
        P.unbond_epochs = unbond_epochs
    return P

def late_credit(P):
    fit(P, fold_window=0)
    lab = A.lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.tick(P.fold_window + 1)
    try:
        bob.pay([], [lab.credit(c, 0)])
        return True, f"credit folded {P.fold_window + 1} epoch after payment, past its window of {P.fold_window}"
    except (Refused, Stall) as e:
        return False, f"credit refused ({getattr(e, 'why', e)})"

def late_opening(P):
    P.lifetime = 2
    lab = A.lab_for(P)
    w = Wallet(P, lab.roster, lab.net, "late")
    wire = lab.wire(w.account, P.open_fee + P.min_fee)
    e = lab.roster.current()
    w.head = genesis_head(w.account, e, lab.roster.issue_beacon(P, w.account, wire), P.hidden_amounts)
    lab.tick(P.lifetime + P.closing_window + 1)
    again = dict(wire["wire"], epoch=lab.roster.current())
    wire = {"kind": "wire", "wire": again, "quorum": lab.sign_wire(again)}
    try:
        w.pay([], [wire], fee=fee_for(P, []))
        return True, f"opened {P.lifetime + P.closing_window + 1} epochs after its beacon"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"refused ({getattr(ex, 'why', ex)})"

def forwarded_credit_expires(P):
    fit(P, fold_window=1)
    lab = A.lab_for(P)
    alice, bob, carol = (lab.open_account(x, f) for x, f in (("alice", 5_000_000), ("bob", 0), ("carol", 0)))
    c = alice.pay([{"payee": bob.account, "amount": 2_000_000}])
    lab.tick(P.fold_window)
    c2 = bob.pay([{"payee": carol.account, "amount": 1_000_000}], [lab.credit(c, 0)])
    if getattr(bob, "accept_error", None):
        A.wrong(f"setup: bob's payment not accepted ({bob.accept_error})")
    lab.tick(1)
    try:
        carol.pay([], [lab.credit(c2, 0)])
        return False, "carol folded bob's credit inside its own deadline"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return True, f"carol's fold of an accepted, in-deadline credit refused ({getattr(ex, 'why', ex)})"

def departed_roster_wire(P):
    fit(P, unbond_epochs=0)
    lab = A.lab_for(P)
    alice = lab.open_account("alice", 0)
    e0 = lab.roster.current()
    old = {"rail": "ACH", "ext_id": "ACH-old-0001", "amount": 1_000_000, "payee": alice.account, "epoch": e0}
    w = {"kind": "wire", "wire": old, "quorum": lab.sign_wire(old)}
    lab.tick()
    edge = dict(old, ext_id="ACH-edge-0001", epoch=lab.roster.current())
    edge_q = lab.sign_wire(edge)
    try:
        alice.pay([], [w])
        return True, f"a wire 1 epoch back, past the horizon of {P.unbond_epochs}, folded: 1,000,000 minted"
    except (Refused, Stall, DoubleSpendCaught) as e:
        why = getattr(e, "why", str(e))
    try:
        alice.pay([], [{"kind": "wire", "wire": edge, "quorum": edge_q}])
    except (Refused, Stall, DoubleSpendCaught) as e:
        A.wrong(f"the control wire at the edge was refused too ({getattr(e, 'why', e)})")
    return False, f"old wire refused ({why}); a wire of this epoch folds"

def recorded_wire_expires(P):
    fit(P, unbond_epochs=0)
    lab = A.lab_for(P)
    alice, bob = lab.open_account("alice", 0), lab.open_account("bob", 0)
    w = {"rail": "ACH", "ext_id": "ACH-edge-0801", "amount": 3_000_000, "payee": alice.account,
         "epoch": lab.roster.current()}
    old = dict(w, ext_id="ACH-old-0801", payee=bob.account)
    wq, old_q = lab.sign_wire(w), lab.sign_wire(old)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}], [{"kind": "wire", "wire": w, "quorum": wq}])
    if getattr(alice, "accept_error", None):
        A.wrong(f"setup: {alice.accept_error}")
    lab.tick()
    try:
        bob.pay([], [{"kind": "wire", "wire": old, "quorum": old_q}])
        A.wrong("a wire outside the horizon, never recorded, folded")
    except (Refused, Stall, DoubleSpendCaught):
        pass
    if P.fixes["wire_recorded_stays"]:
        for d in c.body["folds"]:
            kept = lab.roster.wire_consumed.pop(d["nul"])
            if lab.roster.record_wires(P, c) is None:
                A.wrong("a wire outside the horizon was recorded for the first time")
            lab.roster.wire_consumed[d["nul"]] = kept
    try:
        bob.pay([], [lab.credit(c, 0)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"bob's credit, one epoch old, is stuck: {str(getattr(e, 'why', e))[:90]}"
    return False, "bob folded the credit; an unrecorded wire as old was refused, at folding and at recording"

CASES = [("deadline", late_credit), ("account_lifetime", late_opening), ("fold_time_deadline", forwarded_credit_expires),
         ("wire_horizon", departed_roster_wire), ("wire_recorded_stays", recorded_wire_expires)]

if __name__ == "__main__":
    t0 = time.time()
    assert A.PROFILE.get("key_rotation"), "rotation must be on"
    for fix, fn in CASES:
        t = time.time()
        arms = []
        for P in (Params(**A.PROFILE), Params(**A.PROFILE).off(fix)):
            assert P.key_rotation
            try:
                arms.append(fn(P))
            except Exception as e:
                arms.append((None, f"ERROR {type(e).__name__}: {getattr(e, 'why', e)}"))
        check(f"{fix}: defended with the fix on (rotation on)", arms[0][0] is False, arms[0][1])
        check(f"{fix}: the attack shows with the fix off (rotation on)", arms[1][0] is True, arms[1][1])
        print(f"   {fix}: {time.time() - t:.1f} s", flush=True)
    n = sum(r["pass"] for r in RESULTS)
    print(f"{n}/{len(RESULTS)} pass in {time.time() - t0:.0f} s")
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "keyrot_edge_test.json")
    json.dump({"results": RESULTS, "pass": n == len(RESULTS), "seconds": round(time.time() - t0, 1)},
              open(path, "w"), indent=1)
    sys.exit(0 if n == len(RESULTS) else 1)
