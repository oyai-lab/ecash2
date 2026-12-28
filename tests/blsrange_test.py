import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compact_test as ct
from ecash2 import bls, compact as cp, zk

R, COIN, NOTE = [], ct.COIN, ct.NOTE
SEED = int(os.environ.get("ECASH2_SEED", "0")) or int.from_bytes(os.urandom(4), "big")
rng = random.Random(SEED)
ORDER = bls.R

def check(name, ok):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name, flush=True)

def both(items):

    out = []
    for on in (False, True):
        bls.use_blst(on)
        out.append(cp.verify_batch(items))
    bls.use_blst(False)
    return tuple(out)

def same(name, items, want):
    check(name, both(items) == (want, want))

def off_group():

    while True:
        b = bytes([0x80 | rng.randrange(0x1a)]) + rng.randbytes(47)
        try:
            zk.ak.G1Point.from_compressed_bytes_unchecked(b)
        except Exception:
            continue
        try:
            zk.pt(b)
        except zk.ZkError:
            return b

def damage(item):

    ctx, Vs, w, pf = item
    n_lr = (len(pf) - 352) // 48
    pts = [i * 48 for i in range(4)] + [352 + i * 48 for i in range(n_lr)]
    o, so, k = rng.choice(pts), 192 + 32 * rng.randrange(5), rng.randrange(12)
    put = lambda off, b: (ctx, Vs, w, pf[:off] + b + pf[off + len(b):])
    if k == 0:
        i = rng.randrange(len(pf) * 8)
        return put(i // 8, bytes([pf[i // 8] ^ 1 << i % 8]))
    if k == 1:
        return put(o, zk.IDENTITY)
    if k == 2:
        return put(o, bytes([0xc0 | rng.randrange(64)]) + rng.randbytes(47))
    if k == 3:
        return put(o, off_group())
    if k == 4:
        return put(o, bytes([pf[o] ^ 0x20]) + pf[o + 1:o + 48])
    if k == 5:
        s = int.from_bytes(pf[so:so + 32], "little") + ORDER
        return put(so, s.to_bytes(32, "little")) if s < 2 ** 256 else put(so, bytes(32))
    if k == 6:
        return put(so, rng.choice([bytes(32), (ORDER - 1).to_bytes(32, "little"), ORDER.to_bytes(32, "little"), b"\xff" * 32]))
    if k == 7:
        return ctx, Vs, w, rng.choice([pf[:-1], pf + b"\0", pf[:-96], pf + pf[-96:], b"", pf[:352]])
    if k == 8:
        W = list(Vs)
        W[rng.randrange(len(W))] = rng.choice([zk.ak.G1Point.identity(), zk.G, Vs[0] + zk.G])
        return ctx, W, w, pf
    if k == 9:
        x = list(w)
        x[rng.randrange(len(x))] = rng.choice([0, 1, 62, 63, 64, 255, 256, -1])
        return ctx, Vs, x, pf
    if k == 10:
        return put(o, pf[rng.choice(pts):][:48])
    return ctx + b"x", Vs, w, pf

def main():
    print("seed", SEED)
    bls.lib()
    for w in ([1], [2], [8], [63], [3, 5], [24, 63], COIN, NOTE, [63] * 8, [63] * 16):
        same(f"honest proof, widths {w}", [ct.make(w)], True)
    same("all zero", [ct.make(COIN, [0] * 6)], True)
    same("all at the top", [ct.make(COIN, [2 ** b - 1 for b in COIN])], True)

    z = zk.commit(0, zk.ZERO)[0]
    ident = (b"c", [z, z], [8, 8], cp.prove(b"c", [0, 0], [zk.ZERO, zk.ZERO], [8, 8]))
    same("commitments that are the identity, honest proof", [ident], True)
    same("a value one past its range", [ct.cheat(COIN, [2 ** COIN[0]] + [5] * 5, 0)], False)
    batch = [ct.make(COIN if i % 2 else NOTE, ctx=bytes([i])) for i in range(8)]
    same("a batch of 8, both tiers", batch, True)
    same("a batch with sizes mixed", batch[:2] + [ct.make([1]), ct.make([63] * 16)], True)
    same("the same proof twice in a batch", [batch[0], batch[0]], True)
    for i in (0, 3, 7):
        same(f"the batch with proof {i} bad", batch[:i] + [(b"x",) + batch[i][1:]] + batch[i + 1:], False)
    a, b = batch[1], batch[3]
    same("two proofs swapped between payments", [a[:3] + (b[3],), b[:3] + (a[3],)], False)

    d = [(x[0], x[1], x[2], x[3][:192] + (zk.scal(x[3][192:224]) + zk.sc(k)).to_le_bytes() + x[3][224:])
         for x, k in ((a, 1), (a, ORDER - 1))]
    same("two false proofs whose errors cancel", d, False)

    junk = bytes([0xc0]) + bytes(46) + b"\1"
    try:
        zk.pt(junk)
        strict = False
    except zk.ZkError:
        strict = True
    zk.ONE_IDENTITY = False
    loose = zk.pt(junk) == zk.ak.G1Point.identity()
    zk.ONE_IDENTITY = True
    check("the identity in a second form: refused with the fix, read as the identity without it", strict and loose)
    check("the identity in its standard form still reads", zk.pt(zk.IDENTITY) == zk.ak.G1Point.identity())
    base = [ct.make(COIN), ct.make(NOTE), ct.make([8]), ct.make([3, 5], [0, 0]), ident]
    flat = lambda it: (it[0], [zk.pt_bytes(V) for V in it[1]], list(it[2]), it[3])
    N, diff, yes, forged = int(os.environ.get("ECASH2_N", "2000")), [], 0, 0
    for i in range(N):
        org = it = rng.choice(base)
        it = damage(it)
        if rng.random() < 0.3 and len(it[3]) > 352 and (len(it[3]) - 352) % 48 == 0:
            it = damage(it)
        x, y = both([it])
        yes += x
        forged += (x or y) and flat(it) != flat(org)
        if x != y:
            diff.append((i, x, y))
    check(f"{N} damaged proofs: the same answer from both ({yes} of them accepted by both)", not diff)
    check("every one accepted was one the change had left as it was", forged == 0)
    print("differences:", diff[:5])

    def t(f, k):
        out = []
        for _ in range(k):
            s = time.thread_time()
            assert f()
            out.append((time.thread_time() - s) * 1e3)
        return round(statistics.median(out), 2)
    many, bench = [ct.make(COIN, ctx=i.to_bytes(2, "big")) for i in range(64)], {}
    for on in (False, True):
        bls.use_blst(on)
        cp.verify(*many[0])
        bench["blst" if on else "today"] = {f"batch_{k}_ms_each": round(t(lambda: cp.verify_batch(many[:k]), 7) / k, 2)
                                            for k in (1, 4, 16, 64)}
    bls.use_blst(False)
    print(json.dumps(bench, indent=1))
    ok = all(R)
    print(f"{sum(R)} of {len(R)} PASS\n" + ("ALL PASS" if ok else "FAILURES"))
    json.dump({"what": "tests/blsrange_test.py, MEASURED, thread CPU time, this container, attack tests beside it",
               "seed": SEED, "passed": sum(R), "of": len(R), "all_pass": ok, "bench": bench},
              open("results/blsrange_test.json", "w"), indent=1)
    return ok

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
