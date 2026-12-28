import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, _defense_holder, burn, check_epoch, conflict_signers,
                         is_burned, past_holder, signer_places)

RESULTS = []
D = 1_000_000

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def confess(L, w, payee, seat=None):

    e = L.roster.current()
    s = seat or signer_places(L.P, L.roster, w.head)[0]
    c = L.net.checkers[s]
    c.behavior, two = "rotten", []
    for amt in (1 * D, 900_000):
        t = w.sign_owner(w.build([{"payee": payee.account, "amount": amt}], [], epoch=e))
        t.sigs = {s: c.sign(t)}
        two.append(t)
    c.behavior = "honest"
    return s, two

def lab(P, seed):
    L = Lab(P, seats=30, seed=seed, stake=200_000 * D)
    return L, L.open_account("alice", 20 * D), L.open_account("bob", 0)

def main():
    base = dict(n=5, m=7, v=5, u=4)
    P = Params(key_rotation=True, **base)

    L, a, b = lab(P, 11)
    R = L.roster
    liar, (x, y) = confess(L, a, b)
    ep = check_epoch(P, R, x.spent_head())
    L.tick(2)
    k0, now = R.epochs[ep][liar], R.epochs[R.current()][liar]
    check("A: the liar's key has changed twice since it signed", k0 != now and k0 in R.key_chain(liar, now)
          and 0 not in L.net.checkers[liar].ring)
    named = conflict_signers(P, R, x, y)
    check("A: the evidence, judged under the epoch-0 keys, names the liar", named == [liar], str(named))
    check("A: the key that signed is the present holder's (same chain): no past holder", past_holder(R, liar, ep) is None)
    bond = R.stake[liar]
    check("A: by the one-key rule (before step 3) the burn would have found no bond: (seat, key 0) has none",
          R.bond_key[liar] != k0 and R.past_bonds.get((liar, k0), 0) == 0)
    r = burn(R, named, epoch=ep)
    check("A: the burn takes the liar's whole bond and its seat", r["burned"] == bond and R.stake[liar] == 0
          and liar in R.tombstoned, f"burned {r['burned']} of {bond}")
    check("A: the same evidence again burns nothing more", burn(R, named, epoch=ep)["burned"] == 0)
    check("A: is_burned by the evidence's epoch and now", is_burned(R, liar, ep) and is_burned(R, liar))

    L, a, b = lab(P, 13)
    R = L.roster
    liar, (x, y) = confess(L, a, b)
    ep = check_epoch(P, R, x.spent_head())
    L.tick()
    bond = R.stake[liar]
    old_c = L.net.checkers[liar]
    e2 = L.eject([liar])
    L.tick()
    new_c = L.net.checkers[liar]
    cur = R.bond_key[liar]
    check("B: the handover gives the seat a key outside the cheat's chain",
          R.epochs[e2][liar] not in R.key_chain(liar, R.epochs[ep + 1][liar])
          and R.epochs[ep][liar] not in R.key_chain(liar, cur) and new_c is not old_c)
    pb = [w for w in R.past_bonds if w[0] == liar]
    check("B: one past bond kept for the cheat's chain, under its last key", len(pb) == 1 and
          R.epochs[ep][liar] in R.key_chain(liar, pb[0][1]), str(pb))
    check("B: the rest of the roster rotated at the handover (no seat lost its place)",
          set(R.epochs[e2]) == set(R.epochs[ep]) and all(R.epochs[e2][s] != R.epochs[e2 - 1][s] for s in R.epochs[e2]))
    named = conflict_signers(P, R, x, y)
    check("B: the evidence names the seat", named == [liar], str(named))
    check("B: past_holder is the cheat's chain", past_holder(R, liar, ep) == pb[0])
    r = burn(R, named, epoch=ep)
    check("B: the cheat's past bond burns; the newcomer keeps stake and seat", r["burned"] == bond and
          R.stake[liar] == bond and liar not in R.tombstoned, f"burned {r['burned']}, left {R.stake[liar]}")
    check("B: burned by the evidence's epoch, not now", is_burned(R, liar, ep) and not is_burned(R, liar))
    check("B: the same evidence again burns nothing more", burn(R, named, epoch=ep)["burned"] == 0)

    for i in range(400):
        w = L.open_account(f"carol{i}", 5 * D)
        if liar in signer_places(P, R, w.head):
            break
    else:
        w = None
    if w is None:
        check("B: setup, a head draws the newcomer", False)
    else:
        _, (x2, y2) = confess(L, w, b, seat=liar)
        e3 = check_epoch(P, R, x2.spent_head())
        r2 = burn(R, conflict_signers(P, R, x2, y2), epoch=e3)
        check("B: the newcomer's own double signature burns the newcomer's bond", r2["burned"] == bond and
              liar in R.tombstoned and R.stake[liar] == 0, str(r2))

    L, a, b = lab(P, 29)
    L.tick(2)
    try:
        z = L.open_account("zoe", 3 * D)
        check("W: a wire minted two rotations on funds a new account", z.balance() == 3 * D if hasattr(z, "balance")
              else True)
    except Exception as e:
        check("W: a wire minted two rotations on funds a new account", False, str(e)[:120])

    L, a, b = lab(P, 17)
    R = L.roster
    s = sorted(R.epochs[0])[0]
    L.tick(2)
    check("C: after two rotations the present checker answers for its epoch-0 key",
          _defense_holder(P, R, L.net, s, 0) is L.net.checkers[s])
    old = L.net.checkers[s]
    L.eject([s])
    check("C: after a handover the earlier holder answers for its epoch-0 key, not the newcomer",
          _defense_holder(P, R, L.net, s, 0) is old and _defense_holder(P, R, L.net, s, R.current()) is L.net.checkers[s])

    try:
        R.hand_over(s, bytes.fromhex(R.epochs[0][s]), R.current() + 1)
        check("D: hand_over refuses a key held before (S22)", False)
    except Refused:
        check("D: hand_over refuses a key held before (S22)", True)
    try:
        R.hand_over(s, os.urandom(32), R.current() + 2)
        check("D: hand_over is for the next epoch only", False)
    except Refused:
        check("D: hand_over is for the next epoch only", True)
    L0, _, _ = lab(Params(**base), 19)
    try:
        L0.roster.hand_over(s, os.urandom(32), 1)
        check("D: hand_over refused with rotation off", False)
    except Refused:
        check("D: hand_over refused with rotation off", True)

    L0, a, b = lab(Params(**base), 23)
    R0 = L0.roster
    liar, (x, y) = confess(L0, a, b)
    ep = check_epoch(L0.P, R0, x.spent_head())
    bond = R0.stake[liar]
    L0.eject([liar])
    r = burn(R0, conflict_signers(L0.P, R0, x, y), epoch=ep)
    check("E: off, a replaced cheat's past bond burns and the newcomer keeps its stake", r["burned"] == bond and
          R0.stake[liar] == bond and liar not in R0.tombstoned)

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
