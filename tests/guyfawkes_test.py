import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.guyfawkes import H, Medium, Signer, TimedVerifier, commitment, evidence, guilt, verify

def check(name, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    return ok

def main():
    oks = []
    M = Medium()
    alice = Signer("alice", n=64)
    M.register("alice", alice.anchor)

    i, c = alice.commit(b"pay 1")
    M.post_commit("alice", i, c)
    oks.append(check("before the reveal nothing verifies", not verify(M, "alice", i, b"pay 1")))
    oks.append(check("the reveal chains to the anchor and is recorded", M.post_reveal("alice", i, alice.reveal(i))))
    oks.append(check("an honest signature verifies", verify(M, "alice", i, b"pay 1")))
    oks.append(check("the same key does not verify another message", not verify(M, "alice", i, b"pay 2")))

    x_i = alice.reveal(i)
    late = commitment("alice", i, x_i, b"forged")
    oks.append(check("a commitment posted after the reveal is refused", not M.post_commit("alice", i, late)))
    M.commits[("alice", i)].append((M.seq + 1, late))
    oks.append(check("a commitment recorded after the reveal does not verify", not verify(M, "alice", i, b"forged")))

    j, cj = alice.commit(b"pay 3")
    M.post_commit("alice", j, cj)
    oks.append(check("a reveal that does not chain to the last key is refused",
                     not M.post_reveal("alice", j, os.urandom(32))))
    oks.append(check("the old key cannot be replayed for the next step", not M.post_reveal("alice", j, x_i)))
    oks.append(check("the true next key is accepted", M.post_reveal("alice", j, alice.reveal(j))))
    oks.append(check("the second signature verifies", verify(M, "alice", j, b"pay 3")))

    for _ in range(5):
        alice.commit(b"unused")
    k, ck = alice.commit(b"pay 4")
    M.post_commit("alice", k, ck)
    oks.append(check("a reveal after skipped steps still chains", M.post_reveal("alice", k, alice.reveal(k))
                     and verify(M, "alice", k, b"pay 4")))

    bob = Signer("bob", n=8)
    M.register("bob", bob.anchor)
    b1, cb = bob.commit(b"pay carol 5")
    cb2 = bob.equivocate(b1, b"pay dave 5")
    M.post_commit("bob", b1, cb)
    M.post_commit("bob", b1, cb2)
    M.post_reveal("bob", b1, bob.reveal(b1))
    both = verify(M, "bob", b1, b"pay carol 5") and verify(M, "bob", b1, b"pay dave 5")
    ev = evidence(M, "bob", b1)
    xb = M.reveals[("bob", b1)][1]
    chain_ok = lambda x: H(x) == bob.anchor
    oks.append(check("an equivocation leaves both commitments in the medium", both and len(ev) == 2))
    oks.append(check("the pair is a confession checked with hashes alone",
                     guilt(chain_ok, "bob", b1, xb, b"pay carol 5", b"pay dave 5", cb, cb2)))
    oks.append(check("an honest seat's one commitment is no confession",
                     not guilt(lambda x: True, "alice", i, x_i, b"pay 1", b"pay 1", c, c)))
    oks.append(check("a used-up chain refuses to sign", _used_up()))

    t0 = time.perf_counter()
    s = Signer("bench", n=10_000)
    t1 = time.perf_counter()
    M2 = Medium()
    M2.register("bench", s.anchor)
    t2 = time.perf_counter()
    for _ in range(1000):
        ii, cc = s.commit(b"m")
        M2.post_commit("bench", ii, cc)
        M2.post_reveal("bench", ii, s.reveal(ii))
        assert verify(M2, "bench", ii, b"m")
    t3 = time.perf_counter()
    print(f"keygen 10,000 steps {t1 - t0:.3f} s; 1,000 sign-commit-reveal-verify {t3 - t2:.3f} s "
          f"({(t3 - t2) * 1e3:.1f} us each, MEASURED); 32-byte commitment + 32-byte reveal per signature (DERIVED)")
    oks += timed_rule()
    print("ALL PASS" if all(oks) else "SOME FAILED", f"({sum(oks)} of {len(oks)})")
    return all(oks)

def timed_rule():

    oks = []
    B, D = 0.020, 1.200
    s = Signer("seat7", n=16)
    v = TimedVerifier("v1", B)
    v.register("seat7", s.anchor)
    i, c = s.commit(b"wire 42")
    oks.append(check("timed: a commitment well before D - B is accepted", v.receive_commit("seat7", i, c, D, 1.000)))
    oks.append(check("timed: the reveal before D is held, not used", not v.check("seat7", i, s.reveal(i), b"wire 42", 1.150)))
    oks.append(check("timed: after D the honest signature checks", v.check("seat7", i, s.reveal(i), b"wire 42", 1.210)))

    v2 = TimedVerifier("v2", B)
    v2.register("seat7", s.anchor)
    j, _ = s.commit(b"honest")
    forged = commitment("seat7", j, s.reveal(j), b"steal")
    oks.append(check("timed: a forged commitment arriving after D - B is refused",
                     not v2.receive_commit("seat7", j, forged, D, D - B + 0.001)))
    oks.append(check("timed: the forgery does not check", not v2.check("seat7", j, s.reveal(j), b"steal", D + 0.01)))

    v3 = TimedVerifier("v3", B, clock_offset_s=-0.015)
    v3.register("seat7", s.anchor)
    k, ck = s.commit(b"m")
    oks.append(check("timed: a seat outside B/2 refuses (clock-health refusal)",
                     not v3.receive_commit("seat7", k, ck, D, 1.000) and v3.refusals[-1][0] == "clock"))
    v4 = TimedVerifier("v4", B, clock_trusted=False)
    oks.append(check("timed: a seat that cannot trust its clock refuses",
                     not v4.receive_commit("seat7", k, ck, D, 1.000)))

    v5 = TimedVerifier("v5", B)
    v5.register("seat7", s.anchor)
    m, cm = s.commit(b"a")
    v5.receive_commit("seat7", m, cm, D, 1.0)
    oks.append(check("timed: a second commitment for the same step is refused",
                     not v5.receive_commit("seat7", m, s.equivocate(m, b"b"), D, 1.0)))
    return oks

def _used_up():
    s = Signer("z", n=1)
    s.commit(b"a")
    try:
        s.commit(b"b")
        return False
    except ValueError:
        return True

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
