import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, seed_preset, cert_valid, sigs_ok, acceptance_ok, recheck_folds,
                         fold_descriptor, Proof, verifier_places)

R = int(sys.argv[1]) if len(sys.argv) > 1 else 20
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "open_proof_parts.json")

def med(f):
    xs = []
    for _ in range(R):
        t = time.perf_counter()
        f()
        xs.append(time.perf_counter() - t)
    return round(1000 * statistics.median(xs), 3)

def parts(preset, seats):
    P = Params(**seed_preset(preset))
    lab = Lab(P, seats=seats, seed=900)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    c2 = b.pay([{"payee": a.account, "amount": 100_000}], [b.claimed(lab.credit(c, 0))])
    r, ch = lab.roster, lab.net.checkers[verifier_places(P, lab.roster, c2.spent_head())[0]]

    def folds():
        v = recheck_folds(P, r, c2)
        assert not isinstance(v, str)
        assert [fold_descriptor(f, P) for f in (c2.folds or [])] == c2.body["folds"]
        return v
    vals = folds()
    out = {"cert": med(lambda: cert_valid(P, r, c2)), "pred_sigs": med(lambda: sigs_ok(P, r, c2.prev)),
           "pred_accept": med(lambda: acceptance_ok(P, r, c2.prev)), "folds": med(folds),
           "proof": med(lambda: Proof.check(P, c2.body, vals, r, ch.batch.verify))}
    out["signatures"] = {"cert": len(c2.sigs), "pred_sigs": len(c2.prev.sigs), "pred_accept": len(c2.prev.accept or {})}
    return out

def main():
    res = {}
    for name, preset, seats in (("j128_128_of_86", "j128", 400), ("c32_35_of_31", "c32", 160)):
        res[name] = parts(preset, seats)
        print(name, json.dumps(res[name]), flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"repeats": R, "basis": "MEASURED, 2-core lab, one thread, median, wall ms; amounts open",
                   "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}, **res}, f, indent=1)

if __name__ == "__main__":
    main()
