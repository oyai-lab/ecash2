import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import compact as cp, zk

R = []
COIN = [24, 63, 63, 63, 63, 63]
NOTE = [30, 30, 30, 63, 63, 63, 63]

def check(name, ok):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name, flush=True)

def make(widths, vals=None, ctx=b"ctx"):
    vals = [int.from_bytes(os.urandom(8), "big") % 2 ** b for b in widths] if vals is None else vals
    cr = [zk.commit(v) for v in vals]
    return ctx, [c for c, _ in cr], widths, cp.prove(ctx, vals, [r for _, r in cr], widths)

def cheat(widths, vals, j):

    cr = [zk.commit(v) for v in vals]
    low = [v % 2 ** b for v, b in zip(vals, widths)]
    return b"ctx", [c for c, _ in cr], widths, cp.prove(b"ctx", low, [r for _, r in cr], widths)

def refused(f):
    try:
        f()
        return False
    except zk.ZkError:
        return True

def main():
    for w in ([1], [8], [63], [3, 5], [24, 63], COIN, NOTE):
        check(f"honest proof, widths {w}", cp.verify(*make(w)))
    check("edges: all zero", cp.verify(*make(COIN, [0] * 6)))
    check("edges: all at the top", cp.verify(*make(COIN, [2 ** b - 1 for b in COIN])))
    check("prover refuses a value past its range", refused(lambda: make([24], [2 ** 24])))
    check("prover refuses a negative value", refused(lambda: cp.prove(b"c", [-1], [zk.ONE], [8])))
    for j in range(len(COIN)):
        v = [5] * 6
        v[j] = 2 ** COIN[j] if COIN[j] < 63 else 2 ** 62
        if COIN[j] < 63:
            check(f"a value one past its range, statement {j}", not cp.verify(*cheat(COIN, v, j)))

    ctx, Vs, w, pf = make(COIN, [5] * 6)
    for j in range(6):
        W = list(Vs)
        W[j] = W[j] - zk.G * zk.sc(6)
        check(f"a negative value, statement {j}", not cp.verify(ctx, W, w, pf))
    check("another context", not cp.verify(b"ctx2", Vs, w, pf))
    W = list(Vs)
    W[2], W[3] = W[3], W[2]
    check("two commitments swapped", not cp.verify(ctx, W, w, pf))
    check("widths swapped", not cp.verify(ctx, Vs, [63, 24, 63, 63, 63, 63], pf))
    check("a narrower width claimed", not cp.verify(ctx, Vs, [23] + w[1:], pf))
    check("one byte short", not cp.verify(ctx, Vs, w, pf[:-1]))
    check("one byte long", not cp.verify(ctx, Vs, w, pf + b"\0"))
    check("a missing commitment", not cp.verify(ctx, Vs[:-1], w, pf))
    n_pts, bad = (len(pf) - 5 * 32) // 48, 0
    slots = [(i * 48, 48) for i in range(4)] + [(4 * 48 + i * 32, 32) for i in range(5)] + \
            [(4 * 48 + 160 + i * 48, 48) for i in range(n_pts - 4)]
    _, _, _, other = make(COIN, [5] * 6)
    for o, ln in slots:
        bad += cp.verify(ctx, Vs, w, pf[:o] + other[o:o + ln] + pf[o + ln:])
    check(f"each of the proof's {len(slots)} parts replaced by a valid one from another proof", bad == 0)
    rr = (zk.scal(pf[192:224]) + zk.ONE).to_le_bytes()
    check("taux changed by one", not cp.verify(ctx, Vs, w, pf[:192] + rr + pf[224:]))
    big = (int.from_bytes(pf[192:224], "little") + 0x73EDA753299D7D483339D80809A1D80553BDA402FFFE5BFEFFFFFFFF00000001)
    if big < 2 ** 256:
        check("a scalar not reduced", not cp.verify(ctx, Vs, w, pf[:192] + big.to_bytes(32, "little") + pf[224:]))
    batch = [make(COIN if i % 2 else NOTE, ctx=bytes([i])) for i in range(8)]
    check("a batch of 8, both tiers mixed", cp.verify_batch(batch))
    for i in (0, 3, 7):
        b = list(batch)
        b[i] = (b"x",) + b[i][1:]
        check(f"the same batch with proof {i} bad", not cp.verify_batch(b))
    a, b = batch[1], batch[3]
    check("two proofs swapped between payments", not cp.verify_batch([a[:3] + (b[3],), b[:3] + (a[3],)]))
    check("an empty batch", cp.verify_batch([]))

    def t(f, k):
        out = []
        for _ in range(k):
            s = time.thread_time()
            assert f() is not False
            out.append((time.thread_time() - s) * 1e3)
        return round(statistics.median(out), 2)
    many = [make(COIN, ctx=i.to_bytes(2, "big")) for i in range(64)]
    bench = {"prove_coin_ms": t(lambda: make(COIN), 3), "verify_coin_alone_ms": t(lambda: cp.verify(*many[0]), 9)}
    for k in (4, 16, 64):
        bench[f"verify_coin_batch_{k}_ms_each"] = round(t(lambda: cp.verify_batch(many[:k]), 5) / k, 2)
    acc = {"g": [zk.ZERO] * 512, "h": [zk.ZERO] * 512, "G": zk.ZERO, "H": zk.ZERO, "U": zk.ZERO}
    per = t(lambda: cp._equation(*many[0], acc) is not None, 15)
    dec = t(lambda: [zk.pt(many[0][3][o:o + 48]) for o, ln in slots if ln == 48] != [], 15)
    bench["of_which_python_arithmetic_ms"] = round(per - dec, 2)
    bench["coin_bytes"], bench["banknote_bytes"] = cp.proof_size(COIN), cp.proof_size(NOTE)
    print(json.dumps(bench, indent=1))
    ok = all(R)
    print(f"{sum(R)} of {len(R)} PASS\n" + ("ALL PASS" if ok else "FAILURES"))
    json.dump({"what": "tests/compact_test.py, MEASURED, thread CPU time, this container", "passed": sum(R),
               "of": len(R), "all_pass": ok, "bench": bench}, open("results/compact_test.json", "w"), indent=1)
    return ok

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
