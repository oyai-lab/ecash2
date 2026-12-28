import os
import sys
import time

R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ring_prev_test import build, sign_wire
from ecash2 import ring as rg
from ecash2.core import Certificate, Lab, Params, check_fold

RESULTS, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def world(guard):
    P = Params(n=5, m=7, v=5, u=4)
    P.ring_settle = True
    P.ring_fold_guard = guard
    L = Lab(P, seats=30, seed=17, stake=200_000 * D)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], [w.owner for w in ws], [w.last for w in ws]
    ring, bodies, vals = build(P, L, heads, owners, [500 * D] * 3)
    sigs = [sign_wire(P, L, ring, bodies, vals, i, prevs[i]) for i in range(3)]
    why = L.roster.record_ring(P, ring, bodies, vals, sigs, prevs)
    return P, L, ws, ring, bodies, sigs, why

def fold_of(cert, out):
    return {"kind": "credit", "cert_obj": cert, "out": out, "approvals": [], "consume": None}

def main():
    for guard in (False, True):
        tag = "on" if guard else "off"
        P, L, ws, ring, bodies, sigs, why = world(guard)
        check(f"{tag}: the ring is recorded", why is None, why)
        R = L.roster
        check(f"{tag}: each ring body's wire is kept by the consortium",
              all(R.ring_bodies.get(Certificate(b, {}, [], None).digest().hex()) == rg.wire_id(ring["wires"][i])
                  for i, b in enumerate(bodies)))

        cert = Certificate(bodies[0], {s: {"serial": x["serial"], "sig": x["sig"]} for s, x in sigs[0].items()}, [], None)
        bob = ws[1]
        why, val, _ = check_fold(P, R, fold_of(cert, 0), bob.account, bob.head, b"")
        if guard:
            check("on: the ring credit shown as an ordinary credit -> refused by the guard, before any signature",
                  why is not None and "consumed with its ring" in why, why)
        else:
            check("off: refused all the same, for another reason (no credit certificate; the guard adds a second one)",
                  why is not None and "consumed with its ring" not in why, why)
        check(f"{tag}: it moves nothing", val == 0)

        other = Certificate(dict(bodies[0], fee=bodies[0].get("fee", 0) + 1), {}, [], None)
        why2, _, _ = check_fold(P, R, fold_of(other, 0), bob.account, bob.head, b"")
        check(f"{tag}: a certificate of a body no ring recorded is judged as before (not by the guard)",
              why2 is not None and "consumed with its ring" not in why2, why2)

    P, L, ws, ring, bodies, sigs, _ = world(True)
    cert = Certificate(bodies[1], {}, [], None)
    t = time.perf_counter()
    for _ in range(2000):
        wid = L.roster.ring_bodies.get(cert.digest().hex())
        _ = wid is not None and rg.ring_nul(wid, 0) in L.roster.ring_consumed
    us = (time.perf_counter() - t) / 2000 * 1e6
    print(f"INFO the guard's own work per fold: {us:.1f} us (MEASURED, 2000 runs), on only; off it is not run")
    check("the guard's own work per fold is under 100 us (MEASURED)", us < 100, f"{us:.1f} us")

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass, {time.time() - T0:.0f} s")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
