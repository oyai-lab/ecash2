import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nacl.signing import SigningKey
from ecash2.core import (Lab, Params, Refused, Stall, ser, is_hidden, cert_valid, owner_sig_ok, owner_msg,
                         body_digest, account_of, fold_binding, binding_digest)
from ecash2 import hashsig

SMALL = dict(n=5, m=7, v=5, u=4)
RESULTS = []

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def timed(f, reps=50):
    t = time.perf_counter()
    for _ in range(reps):
        f()
    return round((time.perf_counter() - t) / reps * 1000, 3)

def main():
    t0 = time.time()
    rows = {}

    k = hashsig.OwnerKey(8)
    s1 = k.sign(b"m1")
    check("a one-time signature verifies on its message", hashsig.verify(k.vk, b"m1", s1))
    check("and not on another message", not hashsig.verify(k.vk, b"m2", s1))
    bad = bytearray(s1)
    bad[100] ^= 1
    check("one flipped bit in the signature: refused", not hashsig.verify(k.vk, b"m1", bytes(bad)))
    path_bad = bytearray(s1)
    path_bad[-1] ^= 1
    check("one flipped bit in the Merkle path: refused", not hashsig.verify(k.vk, b"m1", bytes(path_bad)))
    check("a retry of the same message reuses its leaf (no leaf signs two messages)",
          k.sign(b"m1") == s1 and k.next == 1)
    s2 = k.sign(b"m2")
    check("a new message takes the next leaf", int.from_bytes(s2[:4], "big") == 1 and hashsig.verify(k.vk, b"m2", s2))
    other = hashsig.OwnerKey(8)
    check("another owner's key does not verify it", not hashsig.verify(other.vk, b"m1", s1))
    small = hashsig.OwnerKey(1, layers=1)
    small.sign(b"a")
    small.sign(b"b")
    try:
        small.sign(b"c")
        ok = False
    except ValueError:
        ok = True
    check("when the leaves run out the key refuses to sign", ok)
    rows["sig_bytes_h8"] = len(s1)
    rows["vk_bytes"] = len(k.vk)
    k.confirm(1)
    rows["sign_ms_h8"] = timed(lambda: hashsig.OwnerKey.sign(k, os.urandom(32)), reps=50)
    rows["verify_ms_h8"] = timed(lambda: hashsig.verify(k.vk, b"m1", s1), reps=200)
    t = time.perf_counter()
    hashsig.OwnerKey(8)
    rows["keygen_s_h8"] = round(time.perf_counter() - t, 3)
    ed = SigningKey.generate()
    rows["ed25519_sign_ms"] = timed(lambda: ed.sign(b"m1"), reps=200)
    rows["ed25519_verify_ms"] = timed(lambda: ed.verify_key.verify(ed.sign(b"m1")), reps=200)

    def stops(f):
        try:
            f()
            return None
        except ValueError as e:
            return str(e)
    check("S26: 65,536 signatures at the lab size", k.total == 65_536)
    t3, seen = hashsig.OwnerKey(2, layers=3), set()
    good = True
    for j in range(t3.total):
        m = b"m%d" % j
        sg = t3.sign(m)
        seen.add(hashsig.leaf_of(sg))
        good = good and hashsig.verify(t3.vk, m, sg) and not hashsig.verify(t3.vk, b"x", sg)
        t3.confirm(j)
    check("S26: every key of a three-layer tree signs once and verifies", good and len(seen) == 64)
    check("S26: then it refuses", "used up" in str(stops(lambda: t3.sign(b"more"))))
    cut = t3.sign(b"m0")
    check("S26: a signature that names another height or layer count is refused", not any(
        hashsig.verify(t3.vk, b"m0", cut[:4] + bytes(x) + cut[6:]) for x in ((3, 2), (2, 2), (6, 1), (2, 4))))
    again = hashsig.OwnerKey(4, t3.secret)
    check("S10: a key rebuilt from its secret does not start again at the first leaf",
          "rebuilt" in str(stops(lambda: again.sign(b"z"))))
    import tempfile
    import threading
    path = os.path.join(tempfile.mkdtemp(), "owner.json")
    one = hashsig.OwnerKey(4, store=path)
    used = [hashsig.leaf_of(one.sign(b"a%d" % j)) for j in range(5)]
    two = hashsig.OwnerKey(4, one.secret, store=path)
    two.confirm(0)
    more = []
    e = stops(lambda: more.append(hashsig.leaf_of(two.sign(b"b"))))
    check("S10: reopened from its store, it goes on past every leaf it may have used", not set(more) & set(used) and
          (more and min(more) > max(used) or "since the last" in str(e)), f"{used} then {more or e}")
    q, got = hashsig.OwnerKey(6), []
    ths = [threading.Thread(target=lambda b=b: got.append(hashsig.leaf_of(q.sign(b"t%d" % b)))) for b in range(40)]
    [x.start() for x in ths]
    [x.join() for x in ths]
    check("S10: 40 signatures asked at once use 40 leaves", len(set(got)) == 40)
    w = hashsig.OwnerKey(3)
    for j in range(8):
        w.sign(b"c%d" % j)
    check("S10: it stops one tree past the last certified payment", "since the last" in str(stops(lambda: w.sign(b"d"))))
    w.confirm(3)
    first = [hashsig.leaf_of(w.sign(b"d%d" % j)) for j in range(4)]
    check("S10: and goes on once a payment is certified", first == [8, 9, 10, 11] and
          stops(lambda: w.sign(b"e")) is not None)
    back = hashsig.OwnerKey(3, w.secret)
    back.resume_after(3)
    new = hashsig.leaf_of(back.sign(b"f"))
    check("S10: a rebuilt key told the last certified leaf starts past every leaf the old one could use",
          new > max(first) and hashsig.verify(w.vk, b"f", back.sign(b"f")), f"old up to {max(first)}, new from {new}")
    old = hashsig.OwnerKey(4, store=os.path.join(tempfile.mkdtemp(), "k.json"))
    old.sign(b"g")
    old.confirm(9)
    check("S10: an old copy of the store is noticed, and the key stops", stops(lambda: old.sign(b"h")) is not None)

    ed_acct = account_of(ed.verify_key.encode())
    msg = b"x" * 32
    ed_auth = {"vk": ed.verify_key.encode().hex(), "sig": ed.sign(msg).signature.hex()}
    ots_auth = {"ots": 1, "vk": k.vk.hex(), "sig": k.sign(msg).hex()}
    check("Ed25519 authorization still accepted for an Ed25519 account", owner_sig_ok(ed_auth, msg, ed_acct) is None)
    check("one-time authorization accepted for its own account", owner_sig_ok(ots_auth, msg, k.account) is None)
    check("an Ed25519 signature cannot sign for a one-time-key account", owner_sig_ok(ed_auth, msg, k.account) == "key")
    check("a one-time signature cannot sign for an Ed25519 account", owner_sig_ok(ots_auth, msg, ed_acct) == "key")
    relabel = {"vk": k.vk.hex(), "sig": ots_auth["sig"]}
    check("dropping the one-time mark does not pass", owner_sig_ok(relabel, msg, k.account) is not None)

    P = Params(**SMALL, hidden_amounts=True, profile="coin", pq_seal=True, pq_owner=True)
    lab = Lab(P, seats=40, seed=11, stake=22_000_000)
    a = lab.open_account("alice", 5_000_000)
    b = lab.open_account("bob", 0)
    c = lab.open_account("carol", 0)
    check("accounts are one-time-key accounts", a.hkey is not None and a.account == a.hkey.account)
    t = time.perf_counter()
    cert = a.pay([{"payee": b.account, "amount": 1_500_000}, {"payee": c.account, "amount": 250_000}])
    rows["pay_s_pq_owner"] = round(time.perf_counter() - t, 2)
    check("the payment carries a one-time owner signature and is valid",
          cert.owner.get("ots") == 1 and cert_valid(P, lab.roster, cert) is None)
    blob = ser(cert)
    check("still hidden: no amount and no payee account in what the checkers see",
          is_hidden(cert.body) and b"1500000" not in blob and b"250000" not in blob and
          b.account.encode() not in blob and c.account.encode() not in blob)
    check("bob opens his output and only his", b.opening_of(cert, 0) is not None and b.opening_of(cert, 1) is None)
    b.pay([], [lab.credit(cert, 0)])
    c.pay([], [lab.credit(cert, 1)])
    check("bob folds his credit with a one-time authorization: balance 1.50", b.balance() == 1_500_000)
    check("carol folds hers: balance 0.25", c.balance() == 250_000)
    cert2 = b.pay([{"payee": c.account, "amount": 400_000}])
    check("bob spends onward", cert_valid(P, lab.roster, cert2) is None and b.balance() == 1_100_000,
          f"{cert_valid(P, lab.roster, cert2)}, balance {b.balance()}")

    forged = cert2.light()
    forged.owner = dict(cert2.owner, sig=hashsig.OwnerKey(8).sign(owner_msg(body_digest(cert2.body))).hex())
    check("another key's one-time signature on bob's body: refused", cert_valid(P, lab.roster, forged) is not None,
          cert_valid(P, lab.roster, forged))
    mallory = SigningKey.generate()
    forged2 = cert2.light()
    forged2.owner = {"vk": mallory.verify_key.encode().hex(),
                     "sig": mallory.sign(owner_msg(body_digest(cert2.body))).signature.hex()}
    check("an Ed25519 signature on bob's body: refused", cert_valid(P, lab.roster, forged2) is not None,
          cert_valid(P, lab.roster, forged2))

    req = a.build([{"payee": c.account, "amount": 10_000}], [])
    req.owner = {"ots": 1, "vk": a.hkey.vk.hex(), "sig": a.hkey.sign(b"not this body").hex()}
    try:
        a.collect(req)
        ok = False
    except (Refused, Stall):
        ok = True
    check("signers will not sign a body the owner's one-time key did not sign", ok)

    from ecash2.core import rel_binding, abandon_msg, signer_places, verifier_places
    stale = c.build([{"payee": a.account, "amount": 10_000}], []).body
    binding = rel_binding(P, {"body": stale})
    seats = (signer_places if P.fixes["abandon_by_signers"] else verifier_places)(P, lab.roster, stale["old_head"])
    place = lab.net.checkers[seats[0]]

    def why(owner):
        try:
            place.abandon(stale, owner)
            return None
        except Refused as e:
            return str(e)
    good = why(c.owner_sign(abandon_msg(binding)))
    check("an abandonment requested with the owner's one-time signature is granted by a place", good is None, good)
    bad = why({"ots": 1, "vk": c.hkey.vk.hex(), "sig": c.hkey.sign(b"something else").hex()})
    check("with a one-time signature on another message: refused", bad is not None and "owner" in bad, bad)
    bad2 = why({"vk": mallory.verify_key.encode().hex(), "sig": mallory.sign(abandon_msg(binding)).signature.hex()})
    check("with a stranger's Ed25519 signature: refused", bad2 is not None and "owner" in bad2, bad2)
    rows["leaves_used_alice"] = a.hkey.next
    rows["leaves_used_bob"] = b.hkey.next
    rows["owner_auth_bytes"] = len(json.dumps(cert2.owner))

    P0 = Params(**SMALL, hidden_amounts=True, profile="coin", pq_seal=True)
    lab0 = Lab(P0, seats=40, seed=11, stake=22_000_000)
    a0, b0 = lab0.open_account("alice", 5_000_000), lab0.open_account("bob", 0)
    c0 = a0.pay([{"payee": b0.account, "amount": 1_500_000}])
    a1, b1 = lab.open_account("alice2", 5_000_000), lab.open_account("bob2", 0)
    c1 = a1.pay([{"payee": b1.account, "amount": 1_500_000}])
    rows["cert_bytes_ed25519_owner"] = len(ser(c0))
    rows["cert_bytes_ots_owner"] = len(ser(c1))
    rows["added_bytes_per_owner_signature_hex_json"] = len(json.dumps(c1.owner)) - len(json.dumps(c0.owner))
    total = time.time() - t0
    passed = sum(RESULTS)
    print(json.dumps(rows))
    print(f"{'ALL PASS' if passed == len(RESULTS) else 'FAILURES'}: {passed} of {len(RESULTS)} in {total:.1f} s")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "pq_owner_test.json")
    with open(out, "w") as f:
        json.dump({"passed": passed, "total": len(RESULTS), "seconds": round(total, 1), "rows": rows}, f, indent=1)
    return 0 if passed == len(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
