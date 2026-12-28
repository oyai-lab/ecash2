import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset

PRESET = sys.argv[1] if len(sys.argv) > 1 else "c32"
K = int(sys.argv[2]) if len(sys.argv) > 2 else 6
SEATS = int(sys.argv[3]) if len(sys.argv) > 3 else 120
W = float(sys.argv[4]) if len(sys.argv) > 4 else -1.0
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   f"seed_passon_bench_{PRESET.replace(':', '_')}.json")

def P_of(on):
    name, _, jury = PRESET.partition(":")
    return Params(**seed_preset(name, signers=jury or None, hidden_amounts=True, profile="coin", call_timeout=60.0,
                                signer_no_proof=True, objection_stop=True, early_check=True, checker_passon=on,
                                passon_w=W))

LABS = {}

def one(on):
    if on not in LABS:
        lab = Lab(P_of(on), seats=SEATS, seed=31, stake=10 ** 12)
        a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
        a.pay([{"payee": b.account, "amount": 1_000}])
        LABS[on] = (lab, a, b)
    lab, a, b = LABS[on]
    w0 = getattr(lab.roster, "passon_waited", 0.0)
    t = time.perf_counter()
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    tp = time.perf_counter() - t
    w1 = getattr(lab.roster, "passon_waited", 0.0)
    t = time.perf_counter()
    b.pay([], [lab.credit(c, 0)])
    tf = time.perf_counter() - t
    w2 = getattr(lab.roster, "passon_waited", 0.0)
    return tp, tf, w1 - w0, w2 - w1

def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))]

if __name__ == "__main__":
    arms = {k: {"pay": [], "fold": [], "wait_pay": [], "wait_fold": []} for k in ("off", "on")}
    t0 = time.time()
    for i in range(K):
        for name in (("off", "on") if i % 2 == 0 else ("on", "off")):
            tp, tf, wp, wf = one(name == "on")
            for k, v in (("pay", tp), ("fold", tf), ("wait_pay", wp), ("wait_fold", wf)):
                arms[name][k].append(v)
            print(name, f"pay {tp:.3f} s fold {tf:.3f} s (deadline waits {wp:.3f}, {wf:.3f})", flush=True)
    out = {"preset": PRESET, "per_arm": K, "seats": SEATS, "passon_w": W, "seconds": round(time.time() - t0, 1),
           "basis": "MEASURED, one process, 2-core lab; the deadline waits are summed over every judge in the process"}
    for name, d in arms.items():
        out[name] = {k: {"median": round(statistics.median(v), 4), "p90": round(q(v, 0.9), 4)} for k, v in d.items()}
    for k in ("pay", "fold"):
        out[f"{k}_ratio_median"] = round(out["on"][k]["median"] / out["off"][k]["median"], 3)
    print(json.dumps({k: out[k] for k in ("on", "off", "pay_ratio_median", "fold_ratio_median")}))
    json.dump(out, open(OUT, "w"), indent=1)
