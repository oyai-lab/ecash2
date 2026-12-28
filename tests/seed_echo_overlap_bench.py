import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset

N = int(sys.argv[1]) if len(sys.argv) > 1 else 8
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_echo_overlap_bench.json")
ARMS = {"off": dict(echo_wait=False), "built": dict(echo_wait=True),
        "overlap_w0": dict(echo_wait=True, echo_overlap=True, echo_w=0.0),
        "overlap": dict(echo_wait=True, echo_overlap=True)}

def P_of(arm, jury):
    kw = dict(ARMS[arm])
    return Params(**(seed_preset("c64", signers=jury, **kw) if jury else seed_preset("c32", **kw)))

def one(arm, jury, seed):
    P = P_of(arm, jury)
    lab = Lab(P, seats=320 if jury else 160, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    lab.roster.slot_wait(a.head["round"] + 1)
    a.pay([{"payee": b.account, "amount": 2_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    t, p = time.perf_counter(), time.process_time()
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    pw, pc = time.perf_counter() - t, time.process_time() - p
    lab.roster.slot_wait(b.head["round"] + 1)
    t, p = time.perf_counter(), time.process_time()
    b.pay([{"payee": a.account, "amount": 100_000}], [b.claimed(lab.credit(c, 0))])
    fw, fc = time.perf_counter() - t, time.process_time() - p
    return pw, pc, fw, fc

def st(xs):
    s = sorted(xs)
    return {"median": round(statistics.median(s), 3), "p90": round(s[min(len(s) - 1, int(0.9 * len(s)))], 3),
            "max": round(s[-1], 3), "n": len(s)}

def main():
    res = {}
    for jname, jury in (("c64_128_of_86", "v3933"), ("c32_35_of_31", None)):
        got = {k: ([], [], [], []) for k in ARMS}
        order = list(ARMS)
        for i in range(N):
            for arm in (order if i % 2 == 0 else order[::-1]):
                for j, v in enumerate(one(arm, jury, 500 + i)):
                    got[arm][j].append(v)
        r = {}
        for arm, (pw, pc, fw, fc) in got.items():
            r[arm] = {"payment_wall_s": st(pw), "payment_cpu_s": st(pc), "fold_wall_s": st(fw), "fold_cpu_s": st(fc)}
        base = got["off"]
        for arm in ("built", "overlap_w0", "overlap"):
            r[arm]["change_pct_vs_off"] = {
                k: round(100 * (statistics.median(got[arm][j]) / statistics.median(base[j]) - 1), 1)
                for j, k in enumerate(("payment_wall", "payment_cpu", "fold_wall", "fold_cpu"))}
        m = P_of("off", jury).m
        r["echoes_a_payment"] = m * (m - 1)
        res[jname] = r
        print(jname, json.dumps(r), flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"payments_an_arm": N, "basis": "MEASURED, 2-core lab, one process, arms alternating", **res}, f,
                  indent=1)

if __name__ == "__main__":
    main()
