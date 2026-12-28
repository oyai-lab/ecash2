import json
import os
import platform
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2.core import Params
from key_rotation_pay_test import run

BASE = dict(n=5, m=7, v=5, u=4)
ROUNDS = 3

def ms(xs):
    return [round(x * 1000, 2) for x in xs]

def summary(xs):
    xs = sorted(xs)
    return {"payments": len(xs), "median_ms": round(statistics.median(xs) * 1000, 2),
            "mean_ms": round(statistics.mean(xs) * 1000, 2), "min_ms": round(xs[0] * 1000, 2),
            "max_ms": round(xs[-1] * 1000, 2)}

def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    off, on, per_run = [], [], []
    run(Params(**BASE), "warm")
    for i in range(reps):
        order = (False, True) if i % 2 == 0 else (True, False)
        for rot in order:
            _, _, _, t = run(Params(key_rotation=True, **BASE) if rot else Params(**BASE), "on" if rot else "off",
                             rounds=ROUNDS)
            after = t[1:]
            (on if rot else off).extend(after)
            per_run.append({"rep": i, "rotation": rot, "mean_ms": round(statistics.mean(after) * 1000, 2),
                            "payments_ms": ms(after)})
    s_off, s_on = summary(off), summary(on)
    diff = round((s_on["median_ms"] - s_off["median_ms"]) / s_off["median_ms"] * 100, 1)
    try:
        commit = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, text=True).strip()
    except Exception:
        commit = "unknown"
    out = {"what": "payment latency after an epoch change, key rotation (overlapping key periods) off and on",
           "setup": {"seats": 30, **BASE, "epoch_changes_a_run": ROUNDS, "repeats_a_side": reps,
                     "order": "alternating off/on, one warm-up run not counted", "commit": commit,
                     "host": {"python": platform.python_version(), "cores_visible": os.cpu_count(),
                              "machine": platform.machine()}},
           "off": s_off, "on": s_on, "median_change_percent": diff,
           "earlier_single_run": {"off_ms": 18.4, "on_ms": 17.9,
                                  "source": "tests/key_rotation_pay_test.py, one run each (article Keys and epochs#4, "
                                            "description)"},
           "runs": per_run,
           "basis": "MEASURED, one process, cloud container; the earlier single run is SOURCED from the article"}
    print(json.dumps({k: out[k] for k in ("setup", "off", "on", "median_change_percent")}, indent=1))
    path = os.path.join(HERE, "..", "results", "key_rotation_latency.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print("wrote results/key_rotation_latency.json")

if __name__ == "__main__":
    main()
