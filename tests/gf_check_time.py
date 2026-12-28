import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, verifier_places

P = Params(n=5, m=7, v=5, u=4, hidden_amounts=True, profile="banknote")
lab = Lab(P, seats=40, seed=11, stake=20_000_000_000)
payee = lab.open_account("payee", 0)
w = lab.open_account("p", 900_000_000)
sign, accept = [], []
for k in range(6):
    if k:
        w = lab.open_account(f"p{k}", 900_000_000)
        w.pay([{"payee": payee.account, "amount": 200_000_000}])
        time.sleep(1.0)
    req = w.sign_owner(w.build([{"payee": payee.account, "amount": 200_000_000}], [], epoch=lab.roster.current()))
    vps = verifier_places(P, lab.roster, w.head)
    ch = lab.net.checkers[lab.places(w)[0]]
    t = time.perf_counter()
    ch.sign(req)
    sign.append(time.perf_counter() - t)
    cert = w.collect(req)
    time.sleep(1.5)
    t = time.perf_counter()
    lab.net.checkers[vps[0]].accept(cert)
    accept.append(time.perf_counter() - t)
row = {"basis": "MEASURED", "sign_ms": [round(x * 1e3) for x in sign], "accept_ms": [round(x * 1e3) for x in accept],
       "sign_median_ms": round(statistics.median(sign[1:]) * 1e3), "accept_median_ms": round(statistics.median(accept[1:]) * 1e3)}
print(row)
json.dump(row, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gf_check_time.json"), "w"), indent=1)
