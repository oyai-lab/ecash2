import json
import os
import statistics as st
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Proof, seed_preset

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_signer_shape_bench.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 6

OPEN = len(sys.argv) > 2 and sys.argv[2] == "open"
if OPEN:
    OUT = OUT.replace(".json", "_open.json")

def arm(shape, seed):
    P = Params(**(seed_preset("c32", call_timeout=60.0, signer_no_proof=True, signer_shape=shape) if OPEN else
                  seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                              signer_shape=shape)))
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    b = lab.open_account("b", 0)
    sign_s, shape_s = [], []
    for i in range(N):
        a = lab.open_account(f"a{i}", 9_000_000)
        req = a.sign_owner(a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current()))
        ch = lab.net.checkers[lab.places(a)[0]]
        t = time.perf_counter()
        ch.sign(req)
        sign_s.append(time.perf_counter() - t)
        t = time.perf_counter()
        for _ in range(200):
            Proof.shape_only(P, req.body, lab.roster)
        shape_s.append((time.perf_counter() - t) / 200)
    return sign_s, shape_s

def main():
    off_sign, sh = arm(False, 71)
    on_sign, _ = arm(True, 71)
    r = {"amounts": "open" if OPEN else "hidden", "payments_per_arm": N, "basis": "MEASURED, 2-core lab shared with an attack pass: read as ratios",
         "signer_sign_off_median_ms": round(1e3 * st.median(off_sign), 2),
         "signer_sign_on_median_ms": round(1e3 * st.median(on_sign), 2),
         "shape_only_median_ms": round(1e3 * st.median(sh), 4),
         "shape_only_share_of_sign_off_pct": round(100 * st.median(sh) / st.median(off_sign), 3)}
    print(json.dumps(r, indent=1))
    json.dump(r, open(OUT, "w"), indent=1)

if __name__ == "__main__":
    main()
