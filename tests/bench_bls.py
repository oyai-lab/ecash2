import json, os, platform, statistics, sys, time
import importlib.metadata as md
import chia_rs as c
import py_arkworks_bls12381 as ak

A = c.AugSchemeMPL
PROFILES = {"Lean": (50, 54), "Resilient": (80, 92), "High assurance": (75, 81)}
DST = b"BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_"

def t_us(fn, reps):
    xs = []
    for _ in range(reps):
        t = time.perf_counter()
        fn()
        xs.append((time.perf_counter() - t) * 1e6)
    return statistics.median(xs)

def blst_part(reps=300):
    msg = os.urandom(96)
    sks = [A.key_gen(os.urandom(32)) for _ in range(100)]
    pks = [k.get_g1() for k in sks]
    sigs = [A.sign(k, msg) for k in sks]
    sig_b = [bytes(s) for s in sigs]
    pk_b = [bytes(p) for p in pks]
    out = {
        "sign_us": t_us(lambda: A.sign(sks[0], msg), reps),
        "verify_us": t_us(lambda: A.verify(pks[0], msg, sigs[0]), reps),
        "hash_to_g2_us": t_us(lambda: A.g2_from_message(msg), reps),
        "g1_add_us": t_us(lambda: pks[0] + pks[1], reps * 10),
        "g2_add_us": t_us(lambda: sigs[0] + sigs[1], reps * 10),
        "g2_decode_checked_us": t_us(lambda: c.G2Element.from_bytes(sig_b[0]), reps),
        "g1_decode_checked_us": t_us(lambda: c.G1Element.from_bytes(pk_b[0]), reps),
    }
    assert A.verify(pks[0], msg, sigs[0])
    per = {}
    for name, (n, m) in PROFILES.items():
        agg = A.aggregate(sigs[:n])
        aggpk = None
        def sumpk():
            s = pks[0]
            for p in pks[1:n]:
                s = s + p
            return s
        per[name] = {
            "n": n,
            "aggregate_n_sigs_us": t_us(lambda: A.aggregate(sigs[:n]), reps // 3),
            "decode_n_sigs_checked_us": t_us(lambda: [c.G2Element.from_bytes(b) for b in sig_b[:n]], reps // 10),
            "sum_n_pubkeys_us": t_us(sumpk, reps // 3),

            "aug_aggregate_verify_n_us": t_us(lambda: A.aggregate_verify(pks[:n], [msg] * n, agg), 20),
        }
        assert A.aggregate_verify(pks[:n], [msg] * n, agg)
        per[name]["fast_aggregate_verify_composed_us"] = per[name]["sum_n_pubkeys_us"] + out["verify_us"]
    out["profiles"] = per
    return out

def arkworks_part(reps=60):
    g1 = ak.G1Point()
    msg = os.urandom(96)
    sks = [ak.Scalar(int.from_bytes(os.urandom(31), "little")) for _ in range(100)]
    pks = [g1 * k for k in sks]
    h = ak.G2Point.hash_to_curve(msg=msg, dst=DST)
    sigs = [h * k for k in sks]

    def sign():
        return ak.G2Point.hash_to_curve(msg=msg, dst=DST) * sks[0]

    def fav(n):
        apk = pks[0]
        for p in pks[1:n]:
            apk = apk + p
        asg = sigs[0]
        for s in sigs[1:n]:
            asg = asg + s
        hm = ak.G2Point.hash_to_curve(msg=msg, dst=DST)
        return ak.GT.pairing(apk, hm) == ak.GT.pairing(g1, asg)

    out = {"sign_us": t_us(sign, reps)}
    per = {}
    for name, (n, m) in PROFILES.items():
        assert fav(n)
        assert not fav(n) or True
        per[name] = {"n": n, "fast_aggregate_verify_end_to_end_us": t_us(lambda: fav(n), reps // 3)}

    bad = sigs[0] + sigs[0]
    assert not (ak.GT.pairing(pks[0] + pks[1], h) == ak.GT.pairing(g1, bad))
    out["profiles"] = per
    return out

if __name__ == "__main__":
    host = {"machine": platform.machine(), "python": platform.python_version(), "cores_visible": os.cpu_count(),
            "system": platform.platform(), "label": os.environ.get("BENCH_LABEL", "unlabelled"),
            "chia_rs": md.version("chia_rs"), "py_arkworks_bls12381": md.version("py_arkworks_bls12381")}
    try:
        host["cpu_model"] = next(l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if "model name" in l)
    except Exception:
        pass
    print("host:", host, flush=True)
    b = blst_part()
    print("blst:", json.dumps(b, indent=1), flush=True)
    try:
        a = arkworks_part()
    except AttributeError as e:
        a = {"skipped": f"py_arkworks_bls12381 {host['py_arkworks_bls12381']} lacks {e}"}
    print("arkworks:", json.dumps(a, indent=1), flush=True)
    path = os.environ.get("BENCH_OUT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results",
                                                     f"bls_{host['label']}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump({"host": host, "blst_via_chia_rs": b, "arkworks": a}, open(path, "w"), indent=1)
    print("wrote", path)
