import json
import os
import platform
import statistics
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import nacl
from nacl.signing import SigningKey
from ecash2.core import Lab, Memory, Params, signer_places, verifier_places, H

PROFILES = {"Lean": (50, 54, 7), "Resilient": (80, 92, 7), "High assurance": (75, 81, 7)}

def cpu():
    return time.process_time()

def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p / 100 * len(xs)))]

def micro():
    sk = SigningKey.generate()
    vk = sk.verify_key
    msg = os.urandom(32)
    N = 20000
    t = cpu()
    for _ in range(N):
        s = sk.sign(msg)
    sign_us = (cpu() - t) / N * 1e6
    t = cpu()
    for _ in range(N):
        vk.verify(s)
    verify_us = (cpu() - t) / N * 1e6
    t = cpu()
    for i in range(N):
        H("claim", "acct", i)
    hash_us = (cpu() - t) / N * 1e6
    d = tempfile.mkdtemp(dir=os.environ.get("BENCH_DIR"))
    m = Memory(os.path.join(d, "claims.db"))
    lat = []
    for i in range(2000):
        t = time.perf_counter()
        m.claim(H("k", i), H("b", i), lambda s: b"x" * 64)
        lat.append((time.perf_counter() - t) * 1e6)
    return {"sign_us": sign_us, "verify_us": verify_us, "hash_us": hash_us,
            "durable_claim_us_p50": pct(lat, 50), "durable_claim_us_p99": pct(lat, 99),
            "durable_claim_us_p999": pct(lat, 99.9)}

def payment_costs(name, n, m, v, payments=12, durable=True):

    P = Params(n=n, m=m, v=v)
    memdir = tempfile.mkdtemp(dir=os.environ.get("BENCH_DIR")) if durable else None
    lab = Lab(P, seats=max(400, 2 * (m + v)), memdir=memdir, seed=3)
    a, b = lab.open_account("a", 10 ** 12), lab.open_account("b", 10 ** 12)

    sign_t, approve_t = [], []
    for c in lab.checkers:
        s0, a0 = c.sign, c.approve

        def sign(req, s0=s0):
            t = time.perf_counter()
            try:
                return s0(req)
            finally:
                sign_t.append(time.perf_counter() - t)

        def approve(f, x, y, a0=a0):
            t = time.perf_counter()
            try:
                return a0(f, x, y)
            finally:
                approve_t.append(time.perf_counter() - t)
        c.sign, c.approve = sign, approve
    last = a.pay([{"payee": b.account, "amount": 1_000}])
    sign_t.clear(); approve_t.clear()
    walls, cpus = [], []
    for i in range(payments):
        payer, payee = (b, a) if i % 2 == 0 else (a, b)
        t, c0 = time.perf_counter(), cpu()
        last = payer.pay([{"payee": payee.account, "amount": 1_000}], [lab.credit(last, 0)])
        walls.append(time.perf_counter() - t)
        cpus.append(cpu() - c0)
    cpu_pp = statistics.mean(cpus)
    return {"profile": name, "n": n, "m": m, "v": v, "durable_memory": durable, "payments_timed": payments,
            "cpu_s_per_payment": cpu_pp, "wall_s_per_payment_one_core": statistics.mean(walls),
            "signer_step_ms_p50": pct(sign_t, 50) * 1e3, "signer_step_ms_p99": pct(sign_t, 99) * 1e3,
            "verifier_step_ms_p50": pct(approve_t, 50) * 1e3, "verifier_step_ms_p99": pct(approve_t, 99) * 1e3,
            "signer_calls_per_payment": len(sign_t) / payments, "verifier_calls_per_payment": len(approve_t) / payments,
            "core_seconds_per_million_payments": cpu_pp * 1e6}

if __name__ == "__main__":
    host = {"machine": platform.machine(), "processor": platform.processor(), "python": platform.python_version(),
            "pynacl": nacl.__version__, "cores_visible": os.cpu_count(), "system": platform.platform(),
            "label": os.environ.get("BENCH_LABEL", "unlabelled")}
    try:
        host["cpu_model"] = next(l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if "model name" in l)
    except Exception:
        pass
    print("host:", host, flush=True)
    mi = micro()
    print("micro (MEASURED, one core):", {k: round(v, 1) for k, v in mi.items()}, flush=True)
    rows = []
    for name, (n, m, v) in PROFILES.items():
        r = payment_costs(name, n, m, v)
        rows.append(r)
        print(f"{name}: {r['cpu_s_per_payment']:.3f} core-s a payment; signer step p50 {r['signer_step_ms_p50']:.2f} ms "
              f"p99 {r['signer_step_ms_p99']:.2f} ms; verifier step p50 {r['verifier_step_ms_p50']:.2f} ms", flush=True)
    out = {"host": host, "micro": mi, "payments": rows}
    path = os.environ.get("BENCH_OUT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results",
                                                     f"bench_{host['label']}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(out, open(path, "w"), indent=1)
    print("wrote", path)
