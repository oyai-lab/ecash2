import copy
import os
import sys
import time

R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import ring as rg
from ecash2.core import (Certificate, H, Lab, Params, Refused, Silent, canon, fee_for, sigs_ok,
                         signer_places)

RESULTS, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {str(detail)[:240]}", flush=True)

def refuses(f, tag=None):
    try:
        f()
    except (Refused, Silent) as e:
        w = getattr(e, "why", str(e))
        return (tag is None or tag in w), w
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    return False, "no refusal"

def world(on=True):
    P = Params(n=5, m=7, v=5, u=4)
    P.ring_settle = True
    P.lapse_head = on
    L = Lab(P, seats=30, seed=17, stake=200_000 * D)
    a, b = L.open_account("alice", 10 * D), L.open_account("bob", 10 * D)
    return P, L, a, b

def wire(P, L, a, b, toll="fee", deadline=None):
    t = fee_for(P, []) if toll == "fee" else toll
    pw = rg.post_pending_open(a.head, [(b.account, 500 * D)], L.roster.current() if deadline is None else deadline,
                              toll=t)
    pw["head"] = dict(a.head)
    return pw

def the_body(P, L, pw, head, epoch=None):
    places = signer_places(P, L.roster, head)
    extra = {"epoch": head["epoch"], "roster": L.roster.digest(head["epoch"]), "places": H("places", canon(places)).hex()}
    return rg.lapse_body(pw, head, L.roster.current() if epoch is None else epoch, extra)

def owned(a, body):

    return a.sign_owner(Certificate(body, {}, [], None)).owner

def lapse(P, L, a, pw, now, body=None, prev="own"):
    head = pw["head"]
    body = the_body(P, L, pw, head) if body is None else body
    prev = a.last if prev == "own" else prev
    ow = owned(a, body)
    sigs = {s: L.net.checkers[s].sign_lapse(pw, now, body=body, prev=prev, owner=ow)
            for s in signer_places(P, L.roster, head)}
    return Certificate(body, sigs, [], prev.light() if prev else None, None, None, ow), body

def main():
    P, L, a, b = world(True)
    toll = fee_for(P, [])
    print(f"INFO the posting toll: the fee of a body that pays nothing, {toll} units (ASSUMED rule; amount OPEN)")
    pw = wire(P, L, a, b)
    d = pw["deadline"]
    pl = signer_places(P, L.roster, a.head)
    c0 = L.net.checkers[pl[0]]
    body = the_body(P, L, pw, a.head)
    check("the toll is part of the wire's id", rg.wire_id(pw) != rg.wire_id({k: v for k, v in pw.items() if k != "toll"}))
    check("before the deadline: refused", *refuses(lambda: c0.sign_lapse(pw, d, body=body, prev=a.last), "deadline"))
    check("with the switch on, the old form (no body) is refused",
          *refuses(lambda: c0.sign_lapse(pw, d + 1, prev=a.last), "not this wire's lapse"))
    check("a body with more taken than the toll: refused", *refuses(lambda: c0.sign_lapse(
        pw, d + 1, body=dict(body, new_head=dict(body["new_head"], balance=body["new_head"]["balance"] - 1)),
        prev=a.last), "not this wire's lapse"))
    check("a body that pays an output: refused", *refuses(lambda: c0.sign_lapse(
        pw, d + 1, body=dict(body, outputs=[{"payee": b.account, "amount": 1}]), prev=a.last), "not this wire's lapse"))
    check("a body dated in another epoch: refused", *refuses(lambda: c0.sign_lapse(
        pw, d + 1, body=the_body(P, L, pw, a.head, epoch=L.roster.current() + 1), prev=a.last), "not this wire's lapse"))
    nt = wire(P, L, a, b, toll=None)
    check("a wire with no posting toll: refused", *refuses(lambda: c0.sign_lapse(nt, d + 1, body=body, prev=a.last), "toll"))
    lo = wire(P, L, a, b, toll=toll - 1)
    check("a toll below the fee of a body that pays nothing: refused",
          *refuses(lambda: c0.sign_lapse(lo, d + 1, body=the_body(P, L, lo, a.head), prev=a.last), "toll"))
    check("without the head's certificate (R5): refused", *refuses(lambda: c0.sign_lapse(pw, d + 1, body=body, prev=None)))
    check("with another account's certificate (R5): refused",
          *refuses(lambda: c0.sign_lapse(pw, d + 1, body=body, prev=b.last)))
    rich = copy.deepcopy(pw)
    rich["head"]["balance"] = 1000 * D
    check("a head stated richer than its certificate (R5): refused",
          *refuses(lambda: c0.sign_lapse(rich, d + 1, body=the_body(P, L, rich, rich["head"]), prev=a.last)))
    check("without the owner's authorization: refused",
          *refuses(lambda: c0.sign_lapse(pw, d + 1, body=body, prev=a.last), "owner"))
    check("with Bob's authorization of Alice's lapse: refused",
          *refuses(lambda: c0.sign_lapse(pw, d + 1, body=body, prev=a.last, owner=owned(b, body)), "owner"))
    check("a struck place's replacement: refused here (OPEN)",
          *refuses(lambda: c0.sign_lapse(pw, d + 1, for_node=pl[1], body=body, prev=a.last), "OPEN"))

    before = (a.head["balance"], a.head["fee_credit"])
    cert, body = lapse(P, L, a, pw, d + 1)
    check("every place signs the lapse; its certificate has n valid ordinary signatures", sigs_ok(P, L.roster, cert) is None,
          sigs_ok(P, L.roster, cert))
    check("a second signature of the same lapse at a place is the same one",
          c0.sign_lapse(pw, d + 1, body=body, prev=a.last, owner=cert.owner) == cert.sigs[pl[0]])
    a.advance(cert)
    try:
        a.acceptance(cert)
        acc = None
    except Exception as x:
        acc = getattr(x, "why", str(x))
    check("the head's verifiers accept the lapse as any body", acc is None and len(cert.accept or {}) >= P.u, acc)
    after = (a.head["balance"], a.head["fee_credit"])
    check("only the toll is spent (from the fee credit first)", sum(before) - sum(after) == toll and
          a.head["index"] == pw["index"] + 1, f"{before} -> {after}")

    hi = wire(P, L, a, b)
    hi["head"], hi["index"], hi["toll"] = dict(cert.body["old_head"]), cert.body["old_head"]["index"], toll + 5
    hb = the_body(P, L, hi, hi["head"])
    check("the lapsed slot holds its lapse: another lapse of the same old head is refused at a place",
          *refuses(lambda: c0.sign_lapse(hi, d + 1, body=hb, prev=cert.prev, owner=owned(a, hb)), "already spent"))

    pw2 = rg.post_pending_open(a.head, [(b.account, 500 * D)], 10 ** 6, toll=toll)
    check("the payer posts again from the new head (index + 1)", pw2["index"] == pw["index"] + 1)
    try:
        c2 = a.pay([{"payee": b.account, "amount": 1 * D}])
        why = None
    except Exception as x:
        c2, why = None, getattr(x, "why", f"{type(x).__name__}: {x}")
    check("an ordinary payment from the new head is certified (the lapse is its predecessor)", c2 is not None, why)
    try:
        cb = b.pay([], [b.approvals(L.credit(c2, 0), None)]) if c2 else None
        why = None
    except Exception as x:
        cb, why = None, getattr(x, "why", f"{type(x).__name__}: {x}")
    check("Bob folds that $1", cb is not None, why)

    P0, L0, a0, b0 = world(False)
    pw0 = rg.post_pending_open(a0.head, [(b0.account, 500 * D)], L0.roster.current())
    pw0["head"] = dict(a0.head)
    pl0 = signer_places(P0, L0.roster, a0.head)
    out = L0.net.checkers[pl0[0]].sign_lapse(pw0, pw0["deadline"] + 1)
    check("off: a place signs the old-form lapse as before", isinstance(out, dict) and "sig" in out)
    check("off: the wire's id is as before (no toll field)", "toll" not in rg.wire_fields(pw0))

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass, {time.time() - T0:.0f} s")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
