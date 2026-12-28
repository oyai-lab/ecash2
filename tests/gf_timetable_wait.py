import json
import math
import os
import random
import statistics

M, N, V, U, MED, B = 81, 75, 17, 15, 0.040, 0.020

def one(r, sig, D_off, slot, check, early):
    d = lambda: MED * math.exp(r.gauss(0, sig))
    phase = r.uniform(0, slot)
    got = [d() for _ in range(M)]
    signed = [g + check for g in got]
    back = [s + d() for s in signed]
    t_pay = sorted(back)[N - 1]
    commit = got if early else signed
    D = [math.ceil((c + D_off - phase) / slot) * slot + phase for c in commit]
    base, gf = [], []
    for _ in range(V):
        req = t_pay + d()
        base.append(req + check)
        ok = sorted(max(D[k] + d(), back[k]) for k in range(M) if commit[k] + d() < D[k] - B)
        gf.append(max(req + check, ok[N - 1]) if len(ok) >= N else math.inf)
    return sorted(base)[U - 1], sorted(gf)[U - 1]

def main():
    rows = []
    for sig in (0.25, 0.6):
        for D_off, slot in ((0.2, 0.1), (0.2, 0.02), (0.15, 0.02), (0.1, 0.02)):
            for check in (0.025, 0.25):
                for early in (False, True):
                    r = random.Random(805)
                    xs = [one(r, sig, D_off, slot, check, early) for _ in range(400)]
                    add = [(g - b) * 1e3 for b, g in xs if g < math.inf]
                    row = dict(spread=sig, D_off_ms=round(D_off * 1e3), slot_ms=round(slot * 1e3), check_ms=round(check * 1e3),
                               commit="early" if early else "late", fail_pct=round(100 * (1 - len(add) / len(xs)), 1),
                               base_ms=round(statistics.median(b for b, _ in xs) * 1e3),
                               added_ms=round(statistics.median(add)) if add else None)
                    rows.append(row)
                    print(row, flush=True)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gf_timetable_wait.json")
    json.dump({"basis": "MODELED", "seed": 805, "trials": 400, "rows": rows}, open(out, "w"), indent=1)

if __name__ == "__main__":
    main()
