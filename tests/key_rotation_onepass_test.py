import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
os.environ.setdefault("ECASH2_BLST", "1")
os.environ.setdefault("ECASH2_BATCH_SIGS", "1")
import onepass_test as T
from ecash2 import onepass as op
from ecash2.core import H, Refused

RESULTS = []

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def own_pieces(W, old):

    V, ref, out = W.V, op.ref_of(old), {}
    for s in op.places(V, ref, "sign"):
        row = W.lab.net.checkers[s].mem.lookup(H("claim", old["account"], old["index"]))
        if row is not None and len(row[2]) == 169:
            out[s] = (row, W.net.seat(s)._signed(row))
    return out

def key_ok(R, e, s, st, b):
    try:
        R.key(e, s).verify(op.own_msg(st, s, int.from_bytes(b[1:9], "big")), b[9:])
        return True
    except Exception:
        return False

def main():
    t0 = time.time()
    W = T.World(key_rotation=True)
    V, R = W.V, W.lab.roster

    oks = []
    for i in range(4):
        old = dict(W.p[0].w.head)
        try:
            W.pay(0, 1)
            oks.append((old["epoch"], R.current()))
        except Exception as e:
            oks.append(("FAIL", type(e).__name__, str(e)[:80]))
        if i < 3:
            W.lab.tick()
    check("A: four payments, three of them from a head of the epoch before (ne = head's epoch + 1)",
          all(o[0] != "FAIL" for o in oks) and [o[1] - o[0] for o in oks] == [0, 1, 1, 1], str(oks))

    old = None
    W.lab.tick()
    old = dict(W.p[0].w.head)
    W.pay(0, 1)
    ne = R.current()
    pieces = own_pieces(W, old)
    ref = op.ref_of(old)
    good_ne = good_old = 0
    read = 0
    for s, (row, piece) in pieces.items():
        st = op.read_opening(op.Cut(piece[2:]))["st"]
        b = row[2][96:]
        good_ne += key_ok(R, ne, s, st, b)
        good_old += key_ok(R, old["epoch"], s, st, b)
        role, r2, st2, who = op.read_piece(V, piece)
        read += who == {s}
    check("B: head epoch e, key epoch ne = e + 1", ne == old["epoch"] + 1, f"{old['epoch']} -> {ne}")
    check("B: every own statement holds under the signer's key of ne", pieces and good_ne == len(pieces),
          f"{good_ne} of {len(pieces)}")
    check("B: none holds under its key of the head's epoch (another key)", good_old == 0)
    check("B: each kept own statement reads as evidence against its signer (read_piece, own_ok)",
          pieces and read == len(pieces), f"{read} of {len(pieces)}")
    s0 = sorted(pieces)[0]
    row, piece = pieces[s0]
    o = op.read_opening(op.Cut(piece[2:]))
    check("B: own_ok judges under ne; with the head's epoch named instead it finds nobody",
          op.own_ok(V, ref, o["st"], row[2][96:], ne) == s0 and op.own_ok(V, ref, o["st"], row[2][96:], old["epoch"]) is None)

    n = W.net.number(s0, old["epoch"])
    k_ne, k_old = op.key_at(V, ref, n, ne), op.key_at(V, ref, n)
    check("C: key_at names the runner's key of ne, another than its key of the head's epoch",
          k_ne == R.key(ne, s0).encode() and k_old == bytes.fromhex(R.epochs[old["epoch"]][s0]) and k_ne != k_old)
    link = W.net.seat(s0).key()
    check("C: the seat's link proves both of its live keys in the overlap", op.owns(link, k_ne) and op.owns(link, k_old))
    other = sorted(set(R.epochs[ne]) - {s0})[0]
    check("C: another seat's link proves neither", not op.owns(W.net.seat(other).key(), k_ne) and
          not op.owns(W.net.seat(other).key(), k_old))
    check("C: a ticket's runner key is found among those of the overlap (keys_now)", k_ne in op.keys_now(V, ref, n))
    W.lab.tick(2)
    check("C: two epochs on, the old key is no longer proved by the link", not op.owns(W.net.seat(s0).key(), k_old))

    old = dict(W.p[0].w.head)
    ref = op.ref_of(old)
    sp = op.places(V, ref, "sign")
    gone = sp[0]
    runner = next(s for s in sorted(R.epochs[old["epoch"]]) if s not in sp and s not in op.places(V, ref, "accept"))
    W.lab.eject([gone])
    why = None
    try:
        W.pay(0, 1, runner=runner)
    except Exception as e:
        why = f"{type(e).__name__}: {str(e)[:100]}"
    pieces = own_pieces(W, old)
    check("D: one signer place handed over after the head was drawn: the payment goes on with the others", why is None, why)
    check("D: the new holder of that place signed nothing for the head", gone not in pieces and len(pieces) >= W.P.n,
          f"{len(pieces)} signed")
    try:
        op.key_at(V, ref, W.net.number(gone, old["epoch"]), R.current())
        k = "named"
    except Refused as e:
        k = str(e)
    check("D: the new holder can't be named runner for that head (key_at refuses)", "changed holder" in k, k)
    row = W.lab.net.checkers[sp[1]].mem.lookup(H("claim", old["account"], old["index"]))
    st = op.read_opening(op.Cut(W.net.seat(sp[1])._signed(row)[2:]))["st"]
    fake = bytes([0]) + (0).to_bytes(8, "big") + W.lab.net.checkers[gone].sk.sign(op.own_msg(st, gone, 0)).signature
    check("D: an own statement by the new holder, under its own key of ne, does not count for the place",
          op.own_ok(V, ref, st, fake, R.current()) is None)

    W0 = T.World(key_rotation=False, seed=4)
    oks0 = []
    for i in range(3):
        old = dict(W0.p[0].w.head)
        try:
            W0.pay(0, 1)
            oks0.append(True)
        except Exception as e:
            oks0.append(str(e)[:60])
        W0.lab.tick()
    check("E: rotation off: payments across epoch changes as before", oks0 == [True] * 3, str(oks0))
    old = dict(W0.p[0].w.head)
    W0.pay(0, 1)
    pieces = own_pieces(W0, old)
    R0 = W0.lab.roster
    check("E: rotation off: own statements under the head epoch's key, links prove the one key",
          pieces and all(key_ok(R0, old["epoch"], s, op.read_opening(op.Cut(p[2:]))["st"], r[2][96:]) for s, (r, p) in pieces.items())
          and type(W0.net.seat(sorted(pieces)[0]).key()) is bytes)

    print(f"{sum(RESULTS)} of {len(RESULTS)} passed, {time.time() - t0:.0f} s")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
