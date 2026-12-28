import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import py_arkworks_bls12381 as ak
from ecash2 import bls, compact as cp, zk

R = []
SEED = int(os.environ.get("ECASH2_SEED", "0")) or int.from_bytes(os.urandom(4), "big")
rng = random.Random(SEED)

def check(name, ok):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name, flush=True)

def seeded(seed):
    r = random.Random(seed)
    return lambda: ak.Scalar.from_le_bytes_mod_order(r.getrandbits(512).to_bytes(64, "little"))

def prove(on, seed, *a):
    bls.use_blst(on)
    cp.rand_scalar = seeded(seed)
    try:
        return cp.prove(*a)
    finally:
        cp.rand_scalar = zk.rand_scalar
        bls.use_blst(False)

def refused(on, *a):
    bls.use_blst(on)
    try:
        cp.prove(*a)
        return False
    except zk.ZkError:
        return True
    finally:
        bls.use_blst(False)

def main():
    shapes = [[1], [8], [32], [63], [32, 32], [8, 16, 32], [63, 63], [40] * 7, [63] * 7, [63] * 16, [1] * 5]
    for i, widths in enumerate(shapes):
        vals = [rng.choice([0, 1, 2 ** b - 1, rng.randrange(2 ** b)]) % 2 ** b for b in widths]
        bl = [zk.rand_scalar() for _ in widths]
        ctx = b"ctx-%d" % i
        s = rng.getrandbits(32)
        pp, pn = prove(False, s, ctx, vals, bl, widths), prove(True, s, ctx, vals, bl, widths)
        check(f"same bytes, widths {widths if len(widths) < 6 else f'{len(widths)} x {widths[0]}'}", pp == pn)
        Vs = [cp.msm([zk.G, zk.H], [zk.sc(v), r]) for v, r in zip(vals, bl)]
        ok = []
        for on in (False, True):
            bls.use_blst(on)
            ok.append(cp.verify(ctx, Vs, widths, pn))
        bls.use_blst(False)
        check("  verifies on both checks", ok == [True, True])
        bad = bytearray(pn); bad[-1] ^= 1
        check("  a damaged proof fails", not cp.verify(ctx, Vs, widths, bytes(bad)))
        check("  another context fails", not cp.verify(ctx + b"x", Vs, widths, pn))
    for on in (False, True):
        w = "blst" if on else "python"
        b1 = [zk.rand_scalar()]
        check(f"{w}: refuses a value at 2**bits", refused(on, b"c", [2 ** 8], b1, [8]))
        check(f"{w}: refuses a negative value", refused(on, b"c", [-1], b1, [8]))
        check(f"{w}: refuses width 0", refused(on, b"c", [0], b1, [0]))
        check(f"{w}: refuses width 64", refused(on, b"c", [0], b1, [64]))
        check(f"{w}: refuses a count mismatch", refused(on, b"c", [1, 2], b1, [8, 8]))
        check(f"{w}: refuses more than 1024 bits", refused(on, b"c", [0] * 17, b1 * 17, [63] * 17))

    bls.use_blst(True)
    bl = [zk.rand_scalar() for _ in range(7)]
    p1, p2 = cp.prove(b"f", [5] * 7, bl, [63] * 7), cp.prove(b"f", [5] * 7, bl, [63] * 7)
    Vs = [cp.msm([zk.G, zk.H], [zk.sc(5), r]) for r in bl]
    check("fresh draws: two proofs differ, both verify", p1 != p2 and cp.verify(b"f", Vs, [63] * 7, p1)
          and cp.verify(b"f", Vs, [63] * 7, p2))
    bls.use_blst(False)
    bench = {}
    for widths in ([32], [63] * 2, [63] * 7, [63] * 16):
        bl = [zk.rand_scalar() for _ in widths]
        vals = [3] * len(widths)
        row = {}
        for on in (False, True):
            bls.use_blst(on)
            cp.prove(b"w", vals, bl, widths)
            ts = []
            for _ in range(5):
                t0 = time.perf_counter(); cp.prove(b"w", vals, bl, widths); ts.append(time.perf_counter() - t0)
            row["blst_ms" if on else "python_ms"] = round(1000 * sorted(ts)[2], 1)
        bls.use_blst(False)
        bench[f"{len(widths)}x{widths[0]}"] = row
    print(json.dumps(bench, indent=1))
    ok = all(R)
    print(f"{sum(R)} of {len(R)} PASS\n" + ("ALL PASS" if ok else "FAILURES"))
    os.makedirs("results/gapB", exist_ok=True)
    json.dump({"what": "tests/gapB_native_prove_test.py, MEASURED, wall time, median of 5, 2-core cloud container",
               "seed": SEED, "passed": sum(R), "of": len(R), "all_pass": ok, "bench": bench,
               "threads": os.environ.get("ECASH2_PROVE_THREADS", "all cores up to 4")},
              open("results/gapB/native_prove_test.json", "w"), indent=1)
    return ok

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
