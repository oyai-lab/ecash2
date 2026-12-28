import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2 import zk

CTX = b"body-digest-under-test"

def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    return bool(cond)

def tests():
    ok = True

    for v, bits in ((0, 63), (1, 63), (2 ** 63 - 1, 63), (9_999_999, 24), (2 ** 24 - 1, 24)):
        C, r = zk.commit(v)
        ok &= check(f"range accepts {v} in {bits} bits", zk.range_verify(CTX, C, zk.range_prove(CTX, v, r, bits), bits))

    try:
        zk.range_prove(CTX, 2 ** 24, zk.rand_scalar(), 24)
        ok &= check("range refuses to prove 2**24 in 24 bits", False)
    except zk.ZkError:
        ok &= check("range refuses to prove 2**24 in 24 bits", True)

    C_neg = zk.G * (zk.ZERO - zk.sc(5)) + zk.H * zk.rand_scalar()
    C_pos, r_pos = zk.commit(5)
    pf = zk.range_prove(CTX, 5, r_pos, 63)
    ok &= check("range proof for 5 does not pass for -5", not zk.range_verify(CTX, C_neg, pf, 63))

    C, r = zk.commit(12345)
    pf = zk.range_prove(CTX, 12345, r, 32)
    ok &= check("range proof bound to its context", not zk.range_verify(b"other", C, pf, 32))
    ok &= check("range proof bound to its commitment", not zk.range_verify(CTX, zk.commit(12345)[0], pf, 32))
    for at in (0, 1, 1 + zk.PT, len(pf) - 1):
        bad = bytearray(pf)
        bad[at] ^= 1
        ok &= check(f"range proof with byte {at} flipped fails", not zk.range_verify(CTX, C, bytes(bad), 32))
    ok &= check("range proof checked at a different width fails", not zk.range_verify(CTX, C, pf, 33))

    C2, r2 = zk.commit(2)
    ok &= check("bit proof for a 2 fails", not zk.bit_verify(CTX, C2, zk.bit_prove(CTX, C2, 0, r2)))

    Cb, rb = zk.commit(50_000)
    Ccr, rcr = zk.commit(2_000)
    Cout, rout = zk.commit(1_000)
    Cchg, rchg = zk.commit(52_000 - 1_000 - 10)
    proof = zk.balance_prove(CTX, [Cb, Ccr], [Cout, Cchg], 10, [rb, rcr], [rout, rchg])
    ok &= check("balance accepts figures that add up", zk.balance_verify(CTX, [Cb, Ccr], [Cout, Cchg], 10, proof))
    ok &= check("balance refuses a different fee", not zk.balance_verify(CTX, [Cb, Ccr], [Cout, Cchg], 9, proof))
    Cmore, rmore = zk.commit(1_001)
    bad = zk.balance_prove(CTX, [Cb, Ccr], [Cmore, Cchg], 10, [rb, rcr], [rmore, rchg])
    ok &= check("balance refuses figures that do not add up (one unit minted)",
                not zk.balance_verify(CTX, [Cb, Ccr], [Cmore, Cchg], 10, bad))
    ok &= check("balance proof bound to its context", not zk.balance_verify(b"x", [Cb, Ccr], [Cout, Cchg], 10, proof))
    return ok

def bench(reps=5):
    out = {}
    for bits in (24, 63):
        C, r = zk.commit(2 ** bits - 1)
        t = time.perf_counter()
        for _ in range(reps):
            pf = zk.range_prove(CTX, 2 ** bits - 1, r, bits)
        tp = (time.perf_counter() - t) / reps
        t = time.perf_counter()
        for _ in range(reps):
            assert zk.range_verify(CTX, C, pf, bits)
        tv = (time.perf_counter() - t) / reps
        out[f"range_{bits}"] = {"prove_ms": round(tp * 1e3, 1), "verify_ms": round(tv * 1e3, 1), "bytes": len(pf)}
    Ca, ra = zk.commit(10)
    Cb, rb = zk.commit(7)
    pf = zk.balance_prove(CTX, [Ca], [Cb], 3, [ra], [rb])
    t = time.perf_counter()
    for _ in range(50):
        zk.balance_verify(CTX, [Ca], [Cb], 3, pf)
    out["balance"] = {"verify_ms": round((time.perf_counter() - t) / 50 * 1e3, 2), "bytes": len(pf)}
    return out

if __name__ == "__main__":
    good = tests()
    b = bench()
    print(json.dumps(b, indent=1))
    os.makedirs("results", exist_ok=True)
    with open("results/zk_bench.json", "w") as f:
        json.dump({"all_pass": good, "bench": b, "basis": "MEASURED, this cloud container (2 cores), one thread",
                   "lib": "py_arkworks_bls12381 G1"}, f, indent=1)
    print("ALL PASS" if good else "SOME FAIL")
    sys.exit(0 if good else 1)
