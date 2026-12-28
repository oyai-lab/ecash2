import json
import os
import sys
import time

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
from ecash2.core import Lab, Params, Refused, Stopped, acceptance_ok, verifier_places

RES, T0 = [], time.time()
WP = dict(n=31, m=35, v=20, u=16)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def case(extra, n_garbage, seed=11, wait=0.8):

    P = Params(**WP, **extra)
    for j in range(6):
        try:
            lab = Lab(P, seats=160, seed=seed + 1000 * j)
            a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
            break
        except Refused as e:
            if "vouches" not in str(getattr(e, "why", e)) or j == 5:
                raise
    vps = verifier_places(P, lab.roster, a.head)
    lab.set_behavior(vps[:n_garbage], "garbage")
    c = lab.net.checkers[vps[-1]]
    f = c.accept
    c.accept = lambda cert, *x, _f=f, **k: (time.sleep(wait), _f(cert, *x, **k))[1]
    a.accept_work, a.accept_stopped, a.accept_second = [], 0, 0
    try:
        cert = a.pay([{"payee": b.account, "amount": 1_000_000}])
        ok = cert.accept is not None and acceptance_ok(P, lab.roster, cert) is None
        why = "accepted" if ok else "not accepted"
    except Refused as e:
        ok, why = False, "refused: " + e.why
    return ok, f"{why}; stopped {a.accept_stopped}, second rounds {a.accept_second}", a

def main():
    check("Stopped is a kind of Silent (every handler of a silent place handles it as before)",
          issubclass(Stopped, __import__("ecash2.core", fromlist=["Silent"]).Silent))

    for name, extra in (("plain", {}),):
        off = case(extra, 4)
        on = case(dict(extra, stop_checkers=True), 4)
        check(f"{name}: four garbage and one slow checker place of 20: accepted with the switch off", off[0], off[1])
        check(f"{name}: the same with stop_checkers on: accepted, the stopped place asked once more", on[0] and
              on[2].accept_second >= 1, on[1])

    ok, d, a = case(dict(stop_checkers=True), 0)
    time.sleep(1.0)
    check("plain, no garbage: the slow place is told to stop and does no checks (u to v - 1 began work)", ok and
          WP["u"] <= len(a.accept_work) < WP["v"], f"{d}; work {len(a.accept_work)}")
    n = sum(r["pass"] for r in RES)
    print(f"\n{n} of {len(RES)} passed, {time.time() - T0:.1f} s")
    with open(os.path.join(R, "results", "stop_checkers_stopped_test.json"), "w") as f:
        json.dump({"checks": RES, "basis": "MEASURED, lab, 2 cores, one process, no network"}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
