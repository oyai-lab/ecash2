import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nacl.signing import SigningKey
from ecash2 import bls
from ecash2.core import Lab, Params, Refused, Silent, rotate_msg

def fresh_bls():

    k = bls.keygen()
    return k[1], k[2]

RESULTS = []

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def refused(name, fn, why=None, kinds=(Refused,)):
    try:
        fn()
        check(name + " -> refused", False, "it went through")
    except kinds as e:
        w = str(e)
        check(name + " -> refused", why is None or why in w, w)

def next_epoch(L, extra=None):
    keys = {c.seat: c.vk for c in L.checkers}
    keys.update(extra or {})
    return L.roster.new_epoch(keys, {c.seat: (c.bpk, c.bpop) for c in L.checkers})

def main():

    P0 = Params(n=5, m=7, v=5, u=4)
    L0 = Lab(P0, seats=20, seed=3)
    refused("off: an announcement", lambda: L0.checkers[0].rotate_key(), "rotation is off")
    e = next_epoch(L0)
    check("off: a seat keeps its one key into the next epoch", L0.roster.epochs[e]["s00000"] == L0.checkers[0].vk.hex())

    P = Params(n=5, m=7, v=5, u=4, key_rotation=True)
    L = Lab(P, seats=20, seed=3)
    R, c0, c1 = L.roster, L.checkers[0], L.checkers[1]
    k0 = c0.key_for(0)
    check("on: epoch 0's key is in the ring", k0.verify_key.encode() == R.key(0, c0.seat).encode())

    for c in L.checkers[:-1]:
        c.rotate_key()
    b1 = fresh_bls()
    refused("a second announcement of a key already announced", lambda: R.announce_key(
        c1.seat, R.announced[1][c0.seat] and bytes.fromhex(R.announced[1][c0.seat]),
        c1.sk.sign(rotate_msg(c1.seat, 1, bytes.fromhex(R.announced[1][c0.seat]), b1[0])).signature, 1, b1), "held or announced")
    stranger = SigningKey.generate()
    nk = SigningKey.generate().verify_key.encode()
    refused("an announcement not signed by the seat's present key",
            lambda: R.announce_key(c0.seat, nk, stranger.sign(rotate_msg(c0.seat, 1, nk)).signature, 1), "not signed")
    refused("an announcement for two epochs ahead",
            lambda: R.announce_key(c0.seat, nk, c0.sk.sign(rotate_msg(c0.seat, 2, nk)).signature, 2), "next epoch only")
    refused("a seat announcing its own present key again",
            lambda: R.announce_key(c0.seat, c0.vk, c0.sk.sign(rotate_msg(c0.seat, 1, c0.vk, b1[0])).signature, 1, b1),
            "held or announced")

    stake_before = dict(R.stake)
    e1 = next_epoch(L)
    check("epoch 1: a seat that announced holds its new key", R.epochs[e1][c0.seat] == R.announced[1][c0.seat])
    check("epoch 1: the new key differs from epoch 0's", R.epochs[e1][c0.seat] != R.epochs[0][c0.seat])
    last = L.checkers[-1].seat
    check("epoch 1: a seat that did not announce has no place", last not in R.epochs[e1])
    check("epoch 1: refusal recorded", any(x == (e1, last, "no key announced for this epoch") for x in R.refused_keys))
    check("a rotation keeps the one bond (no past bond made)", not any(s == c0.seat for s, _ in R.past_bonds))
    check("the bond follows the new key", R.bond_key[c0.seat] == R.epochs[e1][c0.seat])
    check("stake unchanged by rotation", R.stake == stake_before)
    check("key chain: the new key leads back to the old", R.key_chain(c0.seat, R.epochs[e1][c0.seat]) ==
          [R.epochs[e1][c0.seat], R.epochs[0][c0.seat]])

    check("epoch 1: key of period 0 still live (overlap)", c0.key_for(0).verify_key.encode() == R.key(0, c0.seat).encode())
    check("epoch 1: key of period 1 live", c0.key_for(1).verify_key.encode() == R.key(1, c0.seat).encode())
    check("epoch 1: the two keys are distinct", c0.key_for(0).verify_key.encode() != c0.key_for(1).verify_key.encode())
    check("retire in epoch 1 forgets nothing", c0.retire_keys() == [])

    newc = SigningKey.generate()
    for c in L.checkers[:-1]:
        c.rotate_key()
    e2 = next_epoch(L, {"s99000": newc.verify_key.encode()})
    check("epoch 2: a new seat joins with a fresh key", R.epochs[e2].get("s99000") == newc.verify_key.encode().hex())
    refused("epoch 2: period 0's key is past its two epochs", lambda: c0.key_for(0), "past its two epochs", (Silent,))
    check("epoch 2: period 1 and period 2 keys live", c0.key_for(1) is not None and c0.key_for(2) is not None)
    check("retire in epoch 2 forgets period 0 only", c0.retire_keys() == [0])
    refused("after retiring, period 0's key is gone", lambda: c0.key_for(0), None, (Silent,))
    check("chain over three periods", len(R.key_chain(c0.seat, R.epochs[e2][c0.seat])) == 3)

    e3 = R.reepoch()
    check("burn epoch: same key as epoch 2", R.epochs[e3][c0.seat] == R.epochs[e2][c0.seat])
    check("burn epoch: period 1's key still live (a burn is not time)", c0.key_for(1) is not None)
    check("burn epoch: the key listed in it is period 2's", c0.key_for(e3).verify_key.encode() == R.key(e2, c0.seat).encode())
    for c in L.checkers[:-1]:
        c.rotate_key()
    e4 = next_epoch(L)
    check("after the burn epoch, the next epoch rotates", R.epochs[e4][c0.seat] != R.epochs[e3][c0.seat])
    refused("then period 1's key is past", lambda: c0.key_for(1), "past", (Silent,))

    old0 = bytes.fromhex(R.epochs[0][c0.seat])
    b4 = fresh_bls()
    refused("another seat announcing a key seat 0 once held", lambda: R.announce_key(
        c1.seat, old0, c1.key_for(e4).sign(rotate_msg(c1.seat, e4 + 1, old0, b4[0])).signature, e4 + 1, b4), "held or announced")

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass")
    sys.exit(0 if all(RESULTS) else 1)

if __name__ == "__main__":
    main()
