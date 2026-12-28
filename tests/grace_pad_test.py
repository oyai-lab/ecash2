import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nacl.signing import SigningKey
from ecash2.core import Params, Silent, fanout_grace
from ecash2 import hidden

RESULTS, ROWS = [], {}

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def run_grace(delays, n, grace, bad=()):

    P = Params(n=n, m=len(delays), stage1_grace=grace)
    kept, silent, other = [], [], []

    def fn(s):
        time.sleep(delays[s])
        if s in bad:
            raise ValueError("bad")
        return "sig"

    def handle(s, a, err):
        if err is None:
            kept.append(s)
        elif isinstance(err, Silent):
            silent.append(s)
        else:
            other.append(s)
    t = time.monotonic()
    fanout_grace(P, fn, range(len(delays)), lambda: len(kept) >= n, handle)
    return kept, silent, other, time.monotonic() - t

def main():
    t0 = time.time()

    k, s, o, w = run_grace([0.05] * 5 + [3.0] * 2, 5, 0.25)
    ROWS["slow_tail"] = {"wall_s": round(w, 3)}
    check("two slow seats: payer stops at n good plus grace, does not wait for them",
          sorted(k) == [0, 1, 2, 3, 4] and sorted(s) == [5, 6] and w < 0.6, f"wall {w*1000:.0f} ms (MEASURED)")
    k, s, o, w = run_grace([0.05] * 5 + [0.15, 3.0], 5, 0.25)
    check("a reply inside the grace period is kept; one after it is dropped",
          5 in k and 6 in s and len(k) == 6, f"kept {len(k)}, wall {w*1000:.0f} ms")
    k, s, o, w = run_grace([0.05] * 7, 5, 0.25)
    check("all seats prompt: every signature kept", len(k) == 7 and not s, f"wall {w*1000:.0f} ms")
    k, s, o, w = run_grace([0.05] * 4 + [0.6, 0.6, 0.6], 5, 0.25, bad={0})
    check("one refuser: payer waits for the spares, then grace",
          o == [0] and len(k) >= 5 and 0.6 <= w < 1.0, f"kept {len(k)}, wall {w*1000:.0f} ms")

    check("the default is no grace period", Params().stage1_grace == 0.0)
    k, s, o, w = run_grace([0.05] * 5 + [0.15, 3.0], 5, 0.0)
    ROWS["no_grace"] = {"wall_s": round(w, 3)}
    check("no grace: payer goes with the first n, waits for no other place",
          sorted(k) == [0, 1, 2, 3, 4] and sorted(s) == [5, 6] and w < 0.14, f"wall {w*1000:.0f} ms (MEASURED)")
    k, s, o, w = run_grace([0.05] * 4 + [0.3, 0.6, 3.0], 5, 0.0, bad={0})
    check("no grace, one refuser: the fifth good signature ends the wait",
          o == [0] and sorted(k) == [1, 2, 3, 4, 5] and s == [6] and 0.6 <= w < 0.9, f"wall {w*1000:.0f} ms")
    P = Params(n=2, m=4, stage1_grace=0.0)
    got = []

    def fn(x):
        time.sleep([0.02, 0.02, 0.2, 0.4][x])
        return x
    late = fanout_grace(P, fn, range(4), lambda: len(got) >= 2, lambda x, a, e: got.append(x) if e is None else None)
    a, b, c = late.next(), late.next(), late.next()
    check("late replies are kept as spares, in the order they came, then end",
          sorted(got) == [0, 1] and a[0] == 2 and b[0] == 3 and c is None and 0 < a[3] < b[3])

    payee = SigningKey.generate()
    vk, sk64 = bytes(payee.verify_key), bytes(payee._signing_key)
    import secrets
    from ecash2.hidden import _open_sealed
    amounts = [1, 999, 100_000_000, 10**12, 2**62]
    lens, ok = [], True
    for v in amounts:
        from ecash2 import zk
        r = zk.rand_scalar()
        nonce = secrets.token_bytes(16)
        sealed = hidden.seal(vk, v, r, nonce)
        lens.append(len(sealed) // 2)
        o = json.loads(_open_sealed(sk64, sealed))
        ok = ok and o["v"] == v and o["n"] == nonce.hex()
    ROWS["seal_bytes_x25519"] = lens
    check("today's seal is one length for every amount", len(set(lens)) == 1, f"{lens[0]} bytes (MEASURED)")
    check("padded seal opens to the same amount and nonce", ok)
    total = time.time() - t0
    passed = sum(RESULTS)
    print(f"{'ALL PASS' if passed == len(RESULTS) else 'FAILURES'}: {passed} of {len(RESULTS)} in {total:.1f} s")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "grace_pad_test.json"), "w") as f:
        json.dump({"passed": passed, "total": len(RESULTS), "seconds": round(total, 1), "rows": ROWS}, f, indent=1)
    return 0 if passed == len(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
