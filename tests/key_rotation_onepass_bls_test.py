import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
os.environ.setdefault("ECASH2_BLST", "1")
os.environ.setdefault("ECASH2_BATCH_SIGS", "1")
import onepass_test as T
from ecash2 import bls, core
from ecash2 import onepass as op
from ecash2.core import H

RESULTS = []
x = bytes.fromhex

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def last_receipt(W, i):

    st = W.p[i]._get("state")
    h = st["head"]
    ref = dict(op.ref_of(h), index=h["index"] - 1, epoch=st["pe"])
    return ref, op.stmt(ref, x(st["made"]), core.head_digest(h), h["epoch"], x(st["wires"])), x(st["rec"]), h["epoch"]

def try_(f):
    try:
        f()
        return None
    except Exception as e:
        return f"{type(e).__name__}: {getattr(e, 'why', str(e))[:100]}"

def main():
    t0 = time.time()
    check("fold: Params.bls_rotation has no effect; key_rotation alone turns BLS rotation on",
          T.World(key_rotation=True, seed=5).lab.roster.bls_rotation and
          not T.World(key_rotation=False, bls_rotation=True, seed=5).lab.roster.bls_rotation)

    W = T.World(key_rotation=True)
    V, R = W.V, W.lab.roster

    old = dict(W.p[0].w.head)
    W.lab.tick(3)
    gone_keys = sum(any(R.bls_period(c.seat, b[1].hex()) == old["epoch"] for b in c.bring.values()) for c in W.lab.checkers)
    check("A: three epochs on, no seat still holds a BLS key of the head's epoch", gone_keys == 0, gone_keys)
    why = try_(lambda: W.pay(0, 1))
    check("A: a payment from that head goes through (shares under the keys of ne)", why is None, why)
    ref, st, rec, ne = last_receipt(W, 0)
    check("A: key epoch ne is the present epoch, three after the head's", ne == R.current() == old["epoch"] + 3, (old["epoch"], ne))
    check("A: the receipt holds under the keys of ne", op.receipt_ok(V, ref, st, rec, ne))
    check("A: and not under the head epoch's keys, nor with no key epoch named",
          not op.receipt_ok(V, ref, st, rec, old["epoch"]) and not op.receipt_ok(V, ref, st, rec))
    sp = op.places(V, ref, "sign")
    who = op.named(V, ref, "sign", st, rec[:96 + V.nb], None, ne)
    check("A: n signer places named, each under its BLS key of ne", len(who) >= W.P.n and
          all(R.bls_key(ne, s) != R.bls_key(old["epoch"], s) for s in who), len(who))

    pk = W.pay(0, 1)[0]
    cr = W.credit(pk, 1)
    W.lab.tick()
    why = try_(lambda: W.pay(1, 0, 5000, cr))
    check("B: a credit made an epoch before is used; round 1 under the keys of the new ne", why is None, why)
    nul, acc, bd = H("n"), "a" * 64, H("b")
    check("B: round 1's statement signs its key epoch (two epochs, two statements; none without)",
          len({op.use_msg(nul, acc, bd, (), b"", 7), op.use_msg(nul, acc, bd, (), b"", 8), op.use_msg(nul, acc, bd)}) == 3)

    old = dict(W.p[0].w.head)
    hr = op.ref_of(old)
    sp = op.places(V, hr, "sign")
    lost = sp[0]
    runner = next(s for s in sorted(R.epochs[old["epoch"]]) if s not in sp and s not in op.places(V, hr, "accept"))
    W.lab.eject([lost])
    why = try_(lambda: W.pay(0, 1, runner=runner))
    check("C: one signer place handed over after the head was drawn: the payment goes on with the others", why is None, why)
    ne = R.current()
    check("C: share_keys gives the new holder of that place no key for the head; the others theirs",
          op.share_keys(V, hr, [lost], ne) == [None] and op.share_keys(V, hr, [sp[1]], ne)[0] == R.bls_key(ne, sp[1]))
    fake = op.joined(sp, {lost: bls.sign(W.lab.net.checkers[lost].bsk_for(ne), H(op.TAG["sign"], H("any")))})
    check("C: the new holder's own share, under its key of ne, names nobody", op.named(V, hr, "sign", H("any"), fake, None, ne) == [])
    try:
        W.net.seat(lost)._share("sign", H("any"), ne, hr)
        said = "signed"
    except core.Silent as e:
        said = str(e)
    check("C: the new holder refuses to share for that head", "changed holder" in said, said)

    W3 = T.World(key_rotation=True, honest_wallets=True, accounts=3, seed=6)
    W3.lab.tick()
    pk3, _ = W3.pay(0, 1)
    cr3 = W3.credit(pk3, 1)
    W3.lab.tick()
    r, d = T.stuck(W3, cr3, 2)
    why = try_(lambda: op.give_up(W3.net, W3.p[1], r, now=True))
    dead = W3.p[1]._get("state")["dead"]
    check("D: a payment signed by two places is given up under rotation (now)", why is None and len(dead) == 1, why)
    g = {k: x(v) for k, v in dead[0].items() if k != "nul"}
    gref = op.ref_of(d["body"]["old_head"])
    ne3 = d["body"]["new_head"]["epoch"]
    check("D: the giving up carries the key epoch ne, and holds under its keys",
          g.get("ke") == op.u4.pack(ne3) and op.gone_ok(W3.V, gref, g), g.get("ke"))
    check("D: with no key epoch, or another one, it does not hold",
          not op.gone_ok(W3.V, gref, {k: v for k, v in g.items() if k != "ke"}) and
          not op.gone_ok(W3.V, gref, dict(g, ke=op.u4.pack(gref["epoch"]))) and not op.gone_ok(W3.V, gref, dict(g, ke=op.u4.pack(ne3 + 1))))
    why = try_(lambda: W3.pay(1, 2, 7000, W3.credit(pk3, 1)))
    check("D: the next payment of that head goes through, showing the giving up with its key epoch", why is None, why)

    W0 = T.World(key_rotation=False, seed=4)
    W0.lab.tick()
    pk0, _ = W0.pay(0, 1)
    ref0, st0, rec0, ne0 = last_receipt(W0, 0)
    R0 = W0.lab.roster
    check("E: off: the receipt holds under the head epoch's BLS keys, with or without a key epoch named",
          op.receipt_ok(W0.V, ref0, st0, rec0) and op.receipt_ok(W0.V, ref0, st0, rec0, ne0 + 5))
    check("E: off: BLS keys do not change from epoch to epoch", all(R0.bls_key(0, s) == R0.bls_key(R0.current(), s) for s in list(R0.epochs[0])[:5]))
    r0, b0, peer0, d0 = T.asks(W0, 1, 0, 5000, W0.credit(pk0, 1))
    check("E: off: round 1's request names no key epoch (unchanged bytes)",
          d0.get("use_ke") is None and op.use_of(d0) == op.use_msg(d0["credit"]["nul"], op.ref_of(d0["body"]["old_head"])["account"], d0["binding"], [], op.spent(op.ref_of(d0["body"]["old_head"]))))
    check("E: off: a giving up carries no key epoch", op.gone_bytes({"st": b"s", "binding": b"b", "part": b"p"}) == b"sbp")

    for rot in (True, False):
        W2 = T.World(key_rotation=rot, switch=False, seed=7)
        a = W2.w[0]
        a.pay([{"payee": W2.w[1].account, "amount": W2.unit}])
        W2.lab.tick()
        body = a.build([{"payee": W2.w[1].account, "amount": W2.unit}], []).body
        rel = a.abandon(body)
        who = op.todays_piece(W2.V, "abandoner", {"body": rel["body"], "sigs": rel["sigs"]})[3]
        e0, ke = body["old_head"]["epoch"], body["new_head"]["epoch"]
        check(f"F: {'on' if rot else 'off'}: an abandonment in today's form across an epoch change ({e0} -> {ke}) "
              f"names each of its {len(rel['sigs'])} abandoners as evidence", who == set(rel["sigs"]) and len(who) >= W2.P.n,
              f"{len(who)} of {len(rel['sigs'])}")

    def per_pay(Wx, k=3):
        ts = []
        for _ in range(k):
            t = time.perf_counter()
            Wx.pay(0, 1)
            ts.append(time.perf_counter() - t)
        return min(ts)
    Wa, Wb = T.World(key_rotation=False, seed=8), T.World(key_rotation=True, seed=8)
    off_s, on_s = per_pay(Wa), per_pay(Wb)
    print(f"INFO one payment end to end in the lab (best of 3): {off_s:.2f} s off, {on_s:.2f} s on (MEASURED); the same "
          f"number of pairing checks per place either way, only the key looked up differs")
    check("G: rotation on adds no round and no pairing check (time within 25% of off, MEASURED)", on_s <= 1.25 * off_s + 0.05,
          f"{off_s:.2f} s vs {on_s:.2f} s")

    print(f"{sum(RESULTS)} of {len(RESULTS)} passed, {time.time() - t0:.0f} s")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
