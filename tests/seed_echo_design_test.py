import json
import os
import random
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, seed_preset, signer_places,
                         owner_msg, body_digest, SIGNER_JURIES)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_echo_design_test.json")
BASE = dict(hidden_amounts=True, profile="coin", call_timeout=120.0, signer_no_proof=True)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def D(jury="v3950", **more):
    return Params(**seed_preset("c32", signers=jury, **dict(BASE, **more)))

def t_params():
    P0, P = Params(), D()
    check("params.default_off", not P0.echo_wait and not P0.echo_overlap and not P0.head_convict)
    check("params.v3950_is_the_ruling", (P.m, P.n) == (128, 86) and P.echo_wait and P.echo_overlap and P.head_convict
          and P.payer_convict and P.echo_w == -1 and SIGNER_JURIES["v3933"] == dict(m=128, n=86))

def t_honest():
    P = D()
    lab = Lab(P, seats=320, seed=41, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    t0 = time.time()
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    c2 = a.pay([{"payee": b.account, "amount": 20_000}])
    check("honest.pays_and_folds", c2 is not None and not lab.roster.convicted and a.head["index"] >= 2,
          f"index {a.head['index']}; {time.time() - t0:.1f} s")

def split(P, seed, together):
    lab = Lab(P, seats=320, seed=seed, stake=22_000_000)
    a, b, c = lab.open_account("a", 9_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay([{"payee": b.account, "amount": 10_000}])
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 10_000}], [], epoch=r.current())
    y = a.build([{"payee": c.account, "amount": 20_000}], [], epoch=r.current())
    for q in (x, y):
        q.owner = a.owner_sign(owner_msg(body_digest(q.body)))
    pl = signer_places(P, r, a.head)[:P.m]
    k = 2 * P.n - P.m
    bad = random.Random(seed).sample(pl, k)
    for s in bad:
        lab.net.checkers[s].behavior = "rotten"
    hon = [s for s in pl if s not in bad]
    early, late = hon[:len(hon) // 2], hon[len(hon) // 2:]
    got, lock = {"x": 0, "y": 0}, threading.Lock()

    def go(tag, q, s):
        try:
            lab.net.checkers[s].sign(q)
            with lock:
                got[tag] += 1
        except (Refused, Silent):
            pass

    jobs = [("x", x, s) for s in bad + late] + [("y", y, s) for s in bad + early]
    if together:
        th = [threading.Thread(target=go, args=j) for j in jobs]
        for t in th:
            t.start()
        for t in th:
            t.join()
    else:
        for j in jobs:
            go(*j)
    return got, a.head["account"] in r.convicted

def t_split():
    P0 = D("v3933")
    got, _ = split(P0, 42, False)
    check("split.v3933_both_reach_86", got["x"] >= 86 and got["y"] >= 86, f"x {got['x']}, y {got['y']} (as found)")
    P = D()
    got, conv = split(P, 43, True)
    check("split.v3950_together_neither_and_convicted", got["x"] < 86 and got["y"] < 86 and conv,
          f"x {got['x']}, y {got['y']}; convicted {conv}")
    got, conv = split(P, 44, False)
    check("split.v3950_x_first_only_x", got["x"] >= 86 and got["y"] < 86, f"x {got['x']}, y {got['y']}")

def main():
    for t in (t_params, t_honest, t_split):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
