import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import bls
from ecash2.core import (Lab, Params, Refused, Silent, Wallet, check_epoch, consume_msg,
                         consume_quorum_ok, credit_nullifier, rotate_msg, signer_places)
from nacl.signing import SigningKey

RESULTS = []
D = 1_000_000

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

SEEN = []
_orig = Wallet.consume_quorum

def _cap(self, fold, binding=None):
    out = _orig(self, fold, binding)
    SEEN.append((self.P, self.roster, out))
    return out

Wallet.consume_quorum = _cap

def run(P, rounds=3):

    SEEN.clear()
    L = Lab(P, seats=30, seed=11, stake=200_000 * D)
    a, b, c = L.open_account("alice", 50 * D), L.open_account("bob", 0), L.open_account("carol", 0)
    pays, folds = [a.pay([{"payee": b.account, "amount": 1 * D}])], []
    for _ in range(rounds):
        L.tick()
        y = a.pay([{"payee": b.account, "amount": 1 * D}])
        folds.append(b.pay([{"payee": c.account, "amount": D // 2}], [L.credit(pays[-1], 0)]))
        pays.append(y)
    return L, a, b, c, pays, folds, list(SEEN)

def q_ok(P, R, fold, q=None, fresh=False):
    cert = fold["cert_obj"]
    q = q if q is not None else fold["consume"]
    nul = credit_nullifier(cert, fold["out"], P)
    return consume_quorum_ok(P, R, cert, nul, q, q["consumer"], bytes.fromhex(q["consumer_head"]), fresh)

def agg_under(P, R, fold, e, ke):
    cert, q = fold["cert_obj"], fold["consume"]
    nul = credit_nullifier(cert, fold["out"], P)
    keys = [R.bls_key(e, s) for s in q["signers"]]
    if None in keys:
        return False
    try:
        return bls.fast_aggregate_verify(keys, consume_msg(nul, q["consumer"], bytes.fromhex(q["consumer_head"]), ke),
                                         bytes.fromhex(q["agg"]))
    except Exception:
        return False

def main():
    base = dict(n=5, m=7, v=5, u=4)

    L0, *_rest, seen0 = run(Params(key_rotation=True, bls_rotation=False, **base))
    R0 = L0.roster
    check("folded: 4 payments and 3 folds go through with key_rotation alone", len(_rest[4]) == 3)
    check("folded: BLS keys change across 3 epoch changes with key_rotation alone (bls_rotation has no effect)",
          all(R0.bls[e] != R0.bls[e - 1] for e in range(1, R0.current() + 1)))
    check("folded: every quorum names its key epoch", seen0 and all("epoch" in f["consume"] for _, _, f in seen0))

    P = Params(key_rotation=True, bls_rotation=True, **base)
    L, a, b, c, pays, folds, seen = run(P)
    R = L.roster
    check("on: 4 payments and 3 folds go through, across 3 epoch changes", len(pays) == 4 and len(folds) == 3)
    check("on: every seat's BLS key differs from one epoch to the next",
          all(R.bls[e][s] != R.bls[e - 1][s] for e in range(1, R.current() + 1) for s in R.bls[e]))
    check("on: every seat has a BLS key in every epoch (none refused)",
          all(len(R.bls[e]) == len(R.epochs[e]) for e in range(R.current() + 1)) and not R.refused_keys,
          str(R.refused_keys[:2]))
    allk = [k for b_ in R.bls for k in b_.values()]
    check("on: no BLS key is listed for two periods", len(set(allk)) == len(set(allk)) and
          all(sum(1 for e2 in range(R.current() + 1) if k in R.bls[e2].values()) == 1 for k in set(allk)))
    cq = [f for _, _, f in seen if f.get("kind") == "credit"]
    check("on: 3 consumption quorums, each naming a key epoch", len(cq) == 3 and all("epoch" in f["consume"] for f in cq))
    for f in cq:
        ke, he = f["consume"]["epoch"], check_epoch(P, R, f["cert_obj"].spent_head())
        check(f"on: quorum of key epoch {ke} (credit's head epoch {he}) checks", q_ok(P, R, f) is None, q_ok(P, R, f))
        check(f"on: key epoch {ke}: the aggregate holds under the period-{ke} keys", agg_under(P, R, f, ke, ke))
        if ke != he:
            check(f"on: key epoch {ke}: it does not hold under the head's period-{he} keys", not agg_under(P, R, f, he, ke))
            bad = dict(f["consume"], epoch=he)
            check(f"on: the same quorum relabelled to epoch {he} is refused", q_ok(P, R, f, bad) is not None)
        bad = dict(f["consume"])
        bad.pop("epoch")
        check(f"on: key epoch {ke}: a quorum naming no key epoch is refused", q_ok(P, R, f, bad) is not None)

    f = cq[0]
    ke = f["consume"]["epoch"]
    L.tick(2)
    check(f"fresh: two epochs on, the quorum of epoch {ke} is refused for a new signing",
          "past their two epochs" in (q_ok(P, R, f, fresh=True) or ""), q_ok(P, R, f, fresh=True))
    check(f"evidence: the same quorum still checks when read later", q_ok(P, R, f) is None)

    now = R.current()
    old = now - 2
    hit = 0
    for ch in L.checkers:
        try:
            ch.bsk_for(old)
        except Silent:
            hit += 1
    check(f"retired: no seat signs under its BLS key of period {old} in epoch {now}", hit == len(L.checkers))
    check(f"retired: every seat signs under its BLS key of epoch {now}",
          all(bls.verify(R.bls_key(now, ch.seat), b"m", bls.sign(ch.bsk_for(now), b"m")) for ch in L.checkers))
    check("retired: each seat holds BLS keys of two periods at most", all(len(ch.bring) <= 2 for ch in L.checkers))

    y = a.pay([{"payee": b.account, "amount": 1 * D}])
    z = b.pay([{"payee": c.account, "amount": D // 4}], [L.credit(y, 0)])
    check("on: a payment and a fold in the same epoch go through", z is not None)

    ch = L.checkers[0]
    nxt = R.current() + 1
    sk = SigningKey.generate()
    vk = sk.verify_key.encode()
    cur = ch.key_for(R.current())
    try:
        R.announce_key(ch.seat, vk, cur.sign(rotate_msg(ch.seat, nxt, vk)).signature, nxt)
        check("announce: a next signing key with no BLS key is refused", False)
    except Refused as e:
        check("announce: a next signing key with no BLS key is refused", True, str(e)[:60])
    _, used, upop = ch.bring[R.current()]
    try:
        R.announce_key(ch.seat, vk, cur.sign(rotate_msg(ch.seat, nxt, vk, used)).signature, nxt, (used, upop))
        check("announce: a BLS key already held is refused", False)
    except Refused as e:
        check("announce: a BLS key already held is refused", "held or announced" in str(e), str(e)[:60])
    sk2, pk2, pop2 = bls.keygen()
    _, pk3, _ = bls.keygen()
    try:
        R.announce_key(ch.seat, vk, cur.sign(rotate_msg(ch.seat, nxt, vk, pk3)).signature, nxt, (pk2, pop2))
        check("announce: a BLS key the signature does not cover is refused", False)
    except Refused as e:
        check("announce: a BLS key the signature does not cover is refused", True, str(e)[:60])
    other = L.checkers[1]
    try:
        R.announce_key(ch.seat, vk, cur.sign(rotate_msg(ch.seat, nxt, vk, pk2)).signature, nxt, (pk2, b"\x00" * 96))
        check("announce: a BLS key with a bad proof of possession is refused", False)
    except Refused as e:
        check("announce: a BLS key with a bad proof of possession is refused", True, str(e)[:60])
    R.announce_key(ch.seat, vk, cur.sign(rotate_msg(ch.seat, nxt, vk, pk2)).signature, nxt, (pk2, pop2))
    try:
        ov = other.key_for(R.current())
        sk9 = SigningKey.generate()
        R.announce_key(other.seat, sk9.verify_key.encode(),
                       ov.sign(rotate_msg(other.seat, nxt, sk9.verify_key.encode(), pk2)).signature, nxt, (pk2, pop2))
        check("announce: another seat's announced BLS key is refused", False)
    except Refused as e:
        check("announce: another seat's announced BLS key is refused", True, str(e)[:60])

    P2 = Params(key_rotation=True, bls_rotation=True, **base)
    L2 = Lab(P2, seats=30, seed=11, stake=200_000 * D)
    R2 = L2.roster
    a2, b2, c2 = L2.open_account("alice", 50 * D), L2.open_account("bob", 0), L2.open_account("carol", 0)
    x2 = a2.pay([{"payee": b2.account, "amount": D}])
    victim = signer_places(P2, R2, x2.spent_head())[0]
    e = L2.eject([victim])
    newc = L2.net.checkers[victim]
    check("eject: the new holder's BLS key is its own", R2.bls_key(e, victim) == newc.bpk and
          R2.bls[e][victim] not in [k for b_ in R2.bls[:e] for k in b_.values()])
    check("eject: the other seats rotated their BLS keys", all(R2.bls[e][s] != R2.bls[e - 1][s] for s in R2.bls[e]))
    y2 = a2.pay([{"payee": b2.account, "amount": D}])
    f2 = b2.pay([{"payee": c2.account, "amount": D // 2}], [L2.credit(y2, 0)])
    check("eject: a payment and fold after the change of holder go through", f2 is not None)

    try:
        g = b2.pay([{"payee": c2.account, "amount": D // 4}], [L2.credit(x2, 0)])
        last = SEEN[-1][2]
        signers = last["consume"]["signers"]
        check("eject: a credit drawn before the change folds without the handed-over place",
              victim not in signers, str(signers))
    except Exception as x:
        check("eject: a credit drawn before the change folds without the handed-over place", False, repr(x)[:120])

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass")
    sys.exit(0 if all(RESULTS) else 1)

if __name__ == "__main__":
    main()
