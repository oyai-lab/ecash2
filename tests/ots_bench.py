import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import guyfawkes as gf

W, N, L1, L2 = 16, 32, 64, 3
L = L1 + L2

def h(*p):
    x = hashlib.sha256()
    for b in p:
        x.update(b)
    return x.digest()

def chain(x, start, steps, idx):
    for j in range(start, start + steps):
        x = h(idx.to_bytes(2, "big"), j.to_bytes(1, "big"), x)
    return x

def digits(msg):
    d = h(msg)
    ds = []
    for b in d:
        ds += [b >> 4, b & 15]
    c = sum(W - 1 - x for x in ds)
    ds += [(c >> 8) & 15, (c >> 4) & 15, c & 15]
    return ds

def keygen(seed):
    sk = [h(seed, i.to_bytes(2, "big")) for i in range(L)]
    pk = h(*[chain(s, 0, W - 1, i) for i, s in enumerate(sk)])
    return sk, pk

def sign(sk, msg):
    return [chain(s, 0, d, i) for i, (s, d) in enumerate(zip(sk, digits(msg)))]

def verify(pk, msg, sig):
    return h(*[chain(s, d, W - 1 - d, i) for i, (s, d) in enumerate(zip(sig, digits(msg)))]) == pk

def main():
    reps = 200
    msg = os.urandom(32)
    sk, pk = keygen(b"seed")
    t = time.perf_counter()
    for _ in range(reps):
        sig = sign(sk, msg)
    t_sign = (time.perf_counter() - t) / reps
    t = time.perf_counter()
    for _ in range(reps):
        ok = verify(pk, msg, sig)
    t_ver = (time.perf_counter() - t) / reps
    t = time.perf_counter()
    for _ in range(reps // 4):
        keygen(os.urandom(8))
    t_key = (time.perf_counter() - t) / (reps // 4)
    assert ok and not verify(pk, os.urandom(32), sig)

    s = gf.Signer("seat", n=reps + 1)
    t = time.perf_counter()
    for _ in range(reps):
        i, c = s.commit(msg)
    t_gfc = (time.perf_counter() - t) / reps
    v = gf.TimedVerifier("v", 0.02)
    v.register("seat", s.anchor)
    t = time.perf_counter()
    for i in range(1, reps + 1):
        v.accepted[("seat", i)] = (gf.commitment("seat", i, s.reveal(i), msg), 0.0)
        assert v.check("seat", i, s.reveal(i), msg, 1.0)
    t_gfv = (time.perf_counter() - t) / reps

    h_tree = 20
    out = {
        "basis": "MEASURED, Python hashlib, one core of this cloud container, while two attack slices ran on its 2 cores",
        "wots_sig_bytes": L * N, "xmss_sig_bytes_h20": L * N + 4 + h_tree * N,
        "wots_sign_ms": round(t_sign * 1e3, 3), "wots_verify_ms": round(t_ver * 1e3, 3),
        "wots_keygen_ms": round(t_key * 1e3, 3),
        "xmss_tree_build_s_h20_DERIVED": round(t_key * 2 ** h_tree, 1),
        "gf_bytes_per_sig": 64, "gf_commit_ms": round(t_gfc * 1e3, 4), "gf_check_ms": round(t_gfv * 1e3, 4),
        "cert75_bytes": {"guy_fawkes_reveals": 75 * 32, "xmss_h20": 75 * (L * N + 4 + h_tree * N),
                         "ed25519": 75 * 64},
        "cert75_verify_ms": {"guy_fawkes": round(75 * t_gfv * 1e3, 2), "wots": round(75 * t_ver * 1e3, 1)},
    }
    print(json.dumps(out, indent=1))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "ots_bench.json"), "w") as f:
        json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
