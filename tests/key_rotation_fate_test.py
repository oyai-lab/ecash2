import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (DoubleSpendCaught, Lab, Params, Refused, Silent, Stall, abandon_msg,
                         abandonment_ok, binding_digest, fate_conflict_signers, fold_binding, rel_binding,
                         same_holder, signer_places, skip_ask_msg)

RESULTS = []
D = 1_000_000
BASE = dict(n=5, m=7, v=5, u=4)

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def lab(rot):
    P = Params(**BASE, key_rotation=rot)
    return P, Lab(P, seats=30, seed=11, stake=200_000 * D)

def verifies(R, e, seat, msg, sig_hex):
    try:
        R.key(e, seat).verify(msg, bytes.fromhex(sig_hex))
        return True
    except Exception:
        return False

def abandonment(rot):
    P, L = lab(rot)
    R = L.roster
    a, b = L.open_account("alice", 50 * D), L.open_account("bob", 0)
    c = a.pay([{"payee": b.account, "amount": D}])
    L.tick()
    cr = L.credit(c, 0)
    st = b.build([{"payee": a.account, "amount": 10_000}], [cr]).body
    e0, ne = b.head["epoch"], st["new_head"]["epoch"]
    try:
        rel = b.abandon(st)
    except Stall as x:
        return P, L, None, f"abandonment stalls: {x}"
    bind = rel_binding(P, rel)
    good_ne = sum(verifies(R, ne, s, abandon_msg(bind), g) for s, g in rel["sigs"].items())
    good_e0 = sum(verifies(R, e0, s, abandon_msg(bind), g) for s, g in rel["sigs"].items())
    try:
        f = b.pay([], [dict(cr, releases=[rel])])
        refold = f is not None
    except (Refused, Stall, DoubleSpendCaught) as x:
        refold = f"refused: {getattr(x, 'why', x)}"
    return P, L, dict(rel=rel, bind=bind, e0=e0, ne=ne, good_ne=good_ne, good_e0=good_e0, refold=refold, a=a, b=b), None

def main():

    P0, L0, r0, err0 = abandonment(False)
    check("off: a draft built after an epoch change is abandoned and its credit folds again (control)",
          err0 is None and r0["refold"] is True, err0 or "")
    check("off: the abandonment is judged under the head's epoch, as before",
          err0 is None and r0["good_e0"] == len(r0["rel"]["sigs"]))

    P, L, r, err = abandonment(True)
    R = L.roster
    check("on: a draft built after an epoch change is abandoned (n of the head's signer places)",
          err is None and len(r["rel"]["sigs"]) >= P.n, err or f"{len(r['rel']['sigs'])} signatures")
    check("on: every abandonment verifies under the key of the transition's key epoch ne",
          r["good_ne"] == len(r["rel"]["sigs"]), f"head epoch {r['e0']}, ne {r['ne']}")
    check("on: none verifies under the head epoch's (rotated) keys", r["good_e0"] == 0)
    check("on: the released credit folds again", r["refold"] is True, str(r["refold"]))
    a, b = r["a"], r["b"]

    c2 = a.pay([{"payee": b.account, "amount": D}])
    cr2 = L.credit(c2, 0)
    st2 = b.build([{"payee": a.account, "amount": 10_000}], [cr2]).body
    L.tick(2)
    try:
        b.abandon(st2)
        late = "abandoned"
    except Stall as x:
        late = str(x)
    check("on: past the key's two epochs no place signs a new abandonment", late != "abandoned", late)
    pl = signer_places(P, R, st2["old_head"])
    why = None
    try:
        L.net.checkers[pl[0]].abandon(st2, b.owner_sign(abandon_msg(rel_binding(P, {"body": st2}))))
    except Refused as x:
        why = x.why
    except Silent as x:
        why = f"silent {x}"
    check("on: a place says why (its key for that epoch is past its two epochs)",
          why is not None and "past its two epochs" in why, str(why))

    rel, bind = r["rel"], r["bind"]
    acct = rel["body"]["old_head"]["account"]
    check("on: an old abandonment certificate still reads as evidence",
          abandonment_ok(P, R, rel, acct, bind) is None)
    why = abandonment_ok(P, R, rel, acct, bind, fresh=True)
    check("on: and releases no new fold once its keys are past their two epochs",
          why is not None and "past their two epochs" in why, str(why))

    P3, L3 = lab(True)
    R3 = L3.roster
    a3, b3 = L3.open_account("alice", 50 * D), L3.open_account("bob", 0)
    c3 = a3.pay([{"payee": b3.account, "amount": D}])
    cr3 = L3.credit(c3, 0)
    pl3 = signer_places(P3, R3, b3.head)
    gone = pl3[0]
    e3 = L3.eject([gone])
    st3 = b3.build([{"payee": a3.account, "amount": 10_000}], [cr3]).body
    check("on: same_holder: an ejected place has a new holder, the others keep theirs",
          not same_holder(R3, gone, b3.head["epoch"], e3) and same_holder(R3, pl3[1], b3.head["epoch"], e3))
    rel3 = b3.abandon(st3)
    b3d = rel_binding(P3, rel3)
    forged = dict(rel3["sigs"])
    forged[gone] = L3.net.checkers[gone].sk.sign(abandon_msg(b3d)).signature.hex()
    keep = [s for s in forged if s != gone][:P3.n - 1] + [gone]
    forged = {s: forged[s] for s in keep}
    why = abandonment_ok(P3, R3, {"body": st3, "sigs": forged}, b3.account, b3d)
    check("on: the new holder's abandonment is not counted toward n", why is not None and "only" in why,
          f"{gone not in rel3['sigs']=}, {why}")

    P4, L4 = lab(True)
    R4 = L4.roster
    a4, b4 = L4.open_account("alice", 50 * D), L4.open_account("bob", 0)
    L4.tick()
    cert = a4.pay([{"payee": b4.account, "amount": D}])
    bd4 = fold_binding(P4, cert.spent_head(), binding_digest(cert.body))
    ne4 = cert.body["new_head"]["epoch"]
    two = sorted(cert.sigs)[:2]
    sigs = {s: L4.net.checkers[s].key_for(ne4).sign(abandon_msg(bd4)).signature.hex() for s in two}
    found = fate_conflict_signers(P4, R4, cert, {"body": cert.body, "sigs": sigs})
    check("on: signed-and-abandoned is found under the payment's key epoch", found == two, f"{found} vs {two}")

    def double_spend(rot):
        Px, Lx = lab(rot)
        Rx = Lx.roster
        al, bo, ca = Lx.open_account("alice", 50 * D), Lx.open_account("bob", 0), Lx.open_account("carol", 0)
        Lx.tick()
        pl = signer_places(Px, Rx, al.head)
        for s in pl:
            Lx.net.checkers[s].behavior = "rotten"
        h = pl[1]
        Lx.net.checkers[h].behavior = "honest"
        g = pl[5:]
        Lx.set_behavior(g, "silent")
        A = al.collect(al.build([{"payee": bo.account, "amount": D}], []), skip_refusers=False)
        Lx.set_behavior(g, "honest")
        try:
            B = al.collect(al.build([{"payee": ca.account, "amount": D}], []), avoid=[h], skip_refusers=False)
            return h in A.sigs, f"second copy certified, {sum(s in B.sigs for s in g)} honest later signers"
        except DoubleSpendCaught:
            return h in A.sigs, "caught"
    for rot in (False, True):
        signed_h, out = double_spend(rot)
        check(f"{'on' if rot else 'off'}: a second copy of a head across an epoch change is caught by an honest "
              f"later signer's skip query", signed_h and out == "caught", out)

    P5, L5 = lab(True)
    R5 = L5.roster
    a5, b5 = L5.open_account("alice", 50 * D), L5.open_account("bob", 0)
    old = dict(a5.head)
    L5.tick()
    a5.pay([{"payee": b5.account, "amount": 10_000}])
    pl5 = signer_places(P5, R5, old)
    s, later, first = pl5[2], pl5[-1], pl5[0]
    chk, net = L5.net.checkers[s], L5.net
    now = R5.current()
    q = L5.net.checkers[later]._skip_ask(old, now)(s)
    check("on: a later place's question under its key of the payment's epoch is answered",
          chk._skip_ask_ok(q, old["account"], old["index"]) and
          net.query(s, old["account"], old["index"], q) is not None)
    bare = {"head": old, "from": later, "sig": L5.net.checkers[later].sk.sign(skip_ask_msg(old, s, later)).signature.hex()}
    check("on: a question naming no key epoch is not answered", not chk._skip_ask_ok(bare, old["account"], old["index"]))
    lie = dict(q, epoch=old["epoch"])
    check("on: a question whose named epoch is not the one signed is not answered",
          not chk._skip_ask_ok(lie, old["account"], old["index"]))
    q_first = L5.net.checkers[first]._skip_ask(old, now)(s)
    check("on: an earlier place's question is not answered", not chk._skip_ask_ok(q_first, old["account"], old["index"]))
    L5.tick(2)
    check("on: a question under a key past its two epochs is not answered",
          not chk._skip_ask_ok(q, old["account"], old["index"]))

    def per_check(Lx, Px, rot):
        al = Lx.open_account("zed", 50 * D)
        o = dict(al.head)
        Lx.tick()
        pl = signer_places(Px, Lx.roster, o)
        c = Lx.net.checkers[pl[2]]
        qq = Lx.net.checkers[pl[-1]]._skip_ask(o, Lx.roster.current() if rot else None)(pl[2])
        t0 = time.perf_counter()
        for _ in range(300):
            assert c._skip_ask_ok(qq, o["account"], o["index"])
        return (time.perf_counter() - t0) / 300 * 1e3
    P6, L6 = lab(False)
    off_ms = per_check(L6, P6, False)
    P7, L7 = lab(True)
    on_ms = per_check(L7, P7, True)
    print(f"INFO judging one skip question: {off_ms:.3f} ms off, {on_ms:.3f} ms on (MEASURED, 300 each); asked only "
          f"when a place was skipped, as before; no new round", flush=True)

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
    sys.exit(0 if all(RESULTS) else 1)

if __name__ == "__main__":
    main()
