import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import miss
from ecash2.core import Lab, Params, seed_preset

preset, arm, N, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
on = arm == "on"
P = Params(**seed_preset(preset, miss_reports=True, distinct_nodes=True, miss_per_seat=on))
lab = Lab(P, seats=200, seed=43, stake=10 ** 12)
R = lab.roster
for s in random.Random(7).sample(sorted(R.epochs[-1]), 4):
    lab.net.checkers[s].behavior = "silent"
a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
a.pay([{"payee": b.account, "amount": 1_000}])
rows, errs, recs = [], [], []
for k in range(N):
    try:
        t0, c0 = time.perf_counter(), time.process_time()
        c = a.pay([{"payee": b.account, "amount": 1_000 + k}])
        tp, cp = time.perf_counter() - t0, time.process_time() - c0
        h = c.spent_head()
        t0, c0 = time.perf_counter(), time.process_time()
        b.pay([{"payee": a.account, "amount": 500}], [lab.credit(c, 0)])
        tf, cf = time.perf_counter() - t0, time.process_time() - c0
        rec = miss.report(lab, h)
        t0 = time.perf_counter()
        n = lab.fold_misses([(rec, h)]) if rec else 0
        rows.append({"pay_s": tp, "pay_cpu_s": cp, "fold_s": tf, "fold_cpu_s": cf,
                     "miss_fold_s": time.perf_counter() - t0, "records": n,
                     "record_bytes": miss.record_bytes(rec)["packed"] if rec else 0})
        recs.append(n)
    except Exception as ex:
        errs.append(f"{k}: {type(ex).__name__}: {ex}"[:160])
t0, c0 = time.perf_counter(), time.process_time()
book = R.__dict__.setdefault("miss_book", miss.MissBook())
gone = book.removals(P, R, R.current())
removal = {"s": time.perf_counter() - t0, "cpu_s": time.process_time() - c0, "removed": len(set(gone))}
with open(out, "w") as f:
    json.dump({"preset": preset, "arm": arm, "N": N, "rows": rows, "errors": errs, "removal": removal,
               "basis": "MEASURED, 2-core lab"}, f, indent=1)
print(preset, arm, len(rows), "ok", len(errs), "errors", sum(recs), "records", removal)
