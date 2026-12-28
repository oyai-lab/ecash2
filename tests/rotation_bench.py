import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nacl.signing import SigningKey
from ecash2 import bls

N = 30

def per(fn):
    t = time.perf_counter()
    for _ in range(N):
        fn()
    return (time.perf_counter() - t) / N * 1000

def main():
    ed = per(lambda: SigningKey.generate())
    sk, pk, _ = bls.keygen()
    kg = per(bls.keygen)
    pp = per(lambda: bls.pop_prove(sk, pk))
    pop = bls.pop_prove(sk, pk)
    pv = per(lambda: bls.pop_ok(pk, pop))
    row = {"ed25519_keygen_ms": round(ed, 3), "bls_keygen_ms": round(kg, 3), "bls_pop_prove_ms": round(pp, 3),
           "bls_pop_check_ms": round(pv, 3), "bls_pk_bytes": len(pk), "bls_pop_bytes": len(pop), "ed_pk_bytes": 32,
           "runs": N, "basis": "MEASURED, one thread, lab container (2 cores, another job on the other core)"}
    print(json.dumps(row, indent=1))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "rotation_bench.json"), "w") as f:
        json.dump(row, f, indent=1)

if __name__ == "__main__":
    main()
