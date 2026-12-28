import glob, json, statistics, sys
D = sys.argv[1] if len(sys.argv) > 1 else "results/seed/round_release/bench"
arms = {"off": {}, "on": {}}
rel = []
for f in sorted(glob.glob(D + "/p*_*.json")):
    j = json.load(open(f))
    for r in j["rows"]:
        for k, v in r.items():
            arms[j["arm"]].setdefault(k, []).append(v)
    if j.get("release_path"):
        rel.append(j["release_path"])
out = {}
for a, m in arms.items():
    out[a] = {k: {"n": len(v), "median": round(statistics.median(v), 4),
                  "p90": round(sorted(v)[int(0.9 * (len(v) - 1))], 4)} for k, v in m.items()}
out["on_vs_off_pct"] = {f"{k}_{q}": round(100 * (out["on"][k][q] / out["off"][k][q] - 1), 1)
                        for k in arms["off"] for q in ("median", "p90")}
out["release_path"] = rel
out["release_path_vs_on_fold_median"] = round(statistics.median(r["fold_s"] for r in rel) / out["on"]["fold_s"]["median"], 3)
out["basis"] = "MEASURED, c64, 200 seats, fold_release on in both arms, one process an arm, 2-core container"
json.dump(out, open(D + "/../bench_summary.json", "w"), indent=1)
print(json.dumps(out, indent=1))
