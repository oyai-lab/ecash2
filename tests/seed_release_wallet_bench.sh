#!/bin/sh
N=${N:-3}; D=results/seed/release_wallet/bench; mkdir -p $D
i=0
for arm in off on on off on off off on; do
  i=$((i+1)); ECASH2_BLST=1 ECASH2_BATCH_SIGS=1 python3 tests/seed_release_wallet_bench.py $arm $N $D/p${i}_$arm.json || exit 1
done
python3 - <<'PY'
import glob, json, statistics as st
D = "results/seed/release_wallet/bench"
arms = {"off": [], "on": []}
for f in sorted(glob.glob(D + "/p*.json")):
    j = json.load(open(f)); arms[j["arm"]] += j["rows"]
def q(xs, p): xs = sorted(xs); return xs[min(len(xs) - 1, int(p * len(xs)))]
s = {}
for a, rows in arms.items():
    s[a] = {k: {"median": st.median([r[k] for r in rows]), "p90": q([r[k] for r in rows], 0.9)}
            for k in ("pay_s", "pay_cpu_s", "fold_s", "fold_cpu_s")} | {"n": len(rows)}
s["ratio_on_off"] = {k: {m: s["on"][k][m] / s["off"][k][m] for m in ("median", "p90")} for k in s["on"] if k != "n"}
s["basis"] = "MEASURED (2-core lab, c64, 200 seats, fold_release and round_release on in both arms); ratios DERIVED"
json.dump(s, open(D + "/../bench_summary.json", "w"), indent=1)
print(json.dumps(s["ratio_on_off"], indent=1)); print(s["off"]["pay_s"], s["on"]["pay_s"], s["off"]["fold_s"], s["on"]["fold_s"], s["on"]["n"], s["off"]["n"])
PY
