import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import Lab, Params, seed_preset

arm, N, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
P = Params(**seed_preset("c64", fold_release=True, round_release=(arm == "on")))
lab = Lab(P, seats=200, seed=41)
a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
a.pay([{"payee": b.account, "amount": 1_000}])
rows, errs = [], []
for k in range(N):
    try:
        t0, c0 = time.perf_counter(), time.process_time()
        c = a.pay([{"payee": b.account, "amount": 1_000 + k}])
        tp, cp = time.perf_counter() - t0, time.process_time() - c0
        t0, c0 = time.perf_counter(), time.process_time()
        b.pay([{"payee": a.account, "amount": 500}], [lab.credit(c, 0)])
        rows.append({"pay_s": tp, "pay_cpu_s": cp, "fold_s": time.perf_counter() - t0,
                     "fold_cpu_s": time.process_time() - c0})
    except Exception as ex:
        errs.append(f"{k}: {type(ex).__name__}: {ex}"[:160])
rel = None
if arm == "on":
    c = a.pay([{"payee": b.account, "amount": 777}])
    real, moved = core.Wallet.collect, []

    def collect(w, req, *x, **kw):
        if not moved:
            moved.append(1)
            w.roster.slot_wait(w.roster.slot_round() + 1)
        return real(w, req, *x, **kw)
    core.Wallet.collect = collect
    t0, c0 = time.perf_counter(), time.process_time()
    try:
        b.pay([{"payee": a.account, "amount": 500}], [lab.credit(c, 0)])
        rel = {"fold_s": time.perf_counter() - t0, "fold_cpu_s": time.process_time() - c0,
               "round_releases": len(getattr(b, "round_releases", []))}
    except Exception as ex:
        rel = {"error": f"{type(ex).__name__}: {ex}"[:160]}
    core.Wallet.collect = real
json.dump({"arm": arm, "rows": rows, "errors": errs, "release_path": rel,
           "basis": "MEASURED, one process an arm, 2-core container, c64, 200 seats"}, open(out, "w"))
print(arm, len(rows), "steps", len(errs), "errors", rel)
