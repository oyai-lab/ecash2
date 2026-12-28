#!/bin/sh
N=${N:-3}; D=results/seed/per_seat_3805/bench; mkdir -p $D
for pr in ${PRESETS:-c32 c64 c128}; do
  i=0
  for arm in off on on off on off off on; do
    i=$((i+1)); ECASH2_BLST=1 ECASH2_BATCH_SIGS=1 python3 tests/seed_perseat_bench.py $pr $arm $N $D/${pr}_p${i}_$arm.json || exit 1
  done
done
python3 - <<'PY'
import glob, json, statistics as st
D = "results/seed/per_seat_3805/bench"
def q(xs, p): xs = sorted(xs); return xs[min(len(xs) - 1, int(p * len(xs)))]
out = {}
for pr in ("c32", "c64", "c128"):
    arms = {"off": [], "on": []}; rem = {"off": [], "on": []}; errs = 0
    for f in sorted(glob.glob(f"{D}/{pr}_p*.json")):
        j = json.load(open(f)); arms[j["arm"]] += j["rows"]; rem[j["arm"]].append(j["removal"]["s"]); errs += len(j["errors"])
    if not arms["on"]:
        continue
    s = {}
    for a, rows in arms.items():
        s[a] = {k: {"median": st.median([r[k] for r in rows]), "p90": q([r[k] for r in rows], 0.9)}
                for k in ("pay_s", "pay_cpu_s", "fold_s", "fold_cpu_s", "miss_fold_s", "record_bytes")}
        s[a]["n"] = len(rows); s[a]["removal_s_median"] = st.median(rem[a])
    s["ratio_on_off"] = {k: {m: (s["on"][k][m] / s["off"][k][m] if s["off"][k][m] else None) for m in ("median", "p90")}
                         for k in ("pay_s", "pay_cpu_s", "fold_s", "fold_cpu_s", "miss_fold_s")}
    s["errors"] = errs
    out[pr] = s
out["basis"] = ("MEASURED (2-core lab, 200 seats, 4 silent, miss_reports and distinct_nodes on in both arms, arms "
                "alternating); ratios DERIVED")
json.dump(out, open(D + "/../bench_summary.json", "w"), indent=1)
for pr in ("c32", "c64", "c128"):
    if pr in out:
        r = out[pr]["ratio_on_off"]
        print(pr, "n", out[pr]["on"]["n"], out[pr]["off"]["n"], "err", out[pr]["errors"],
              {k: (round(v["median"], 3), round(v["p90"], 3)) for k, v in r.items() if v["median"]})
PY
