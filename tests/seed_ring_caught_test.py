import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import core
from ecash2.core import (Checker, Params, Roster, Refused, Silent, signer_places, ring_cert_ok,
                         head_digest, caught_closed)
from ring_test import Party, build, funded

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "ring_caught", "RESULT.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def world(caught=True, ret=False, seats=12):
    P = Params(n=4, m=5, v=2)
    P.ring_settle, P.ring_hidden, P.payer_convict = True, True, True
    P.caught_close, P.caught_return = caught, ret
    P.fixes["ring_prev"] = False
    R = Roster()
    cs = {f"s{i:02d}": Checker(f"s{i:02d}", P, R, None, None) for i in range(seats)}
    keys = {s: c.vk.hex() for s, c in cs.items()}
    R.new_epoch(keys, require_pop=False)
    R.new_epoch(keys, require_pop=False)
    return P, R, cs

def sign_all(P, R, cs, ring, bodies, proofs):
    sigs, refused, ms = [], [], []
    for i, b in enumerate(bodies):
        got = {}
        for s in signer_places(P, R, b["old_head"]):
            t = time.perf_counter()
            try:
                got[s] = cs[s].sign_ring(ring, bodies, proofs, i)
            except (Refused, Silent) as e:
                refused.append((i, s, str(e)[:80]))
            ms.append((time.perf_counter() - t) * 1000)
        sigs.append(got)
    return sigs, refused, ms

def main():
    ps = [Party("alice"), Party("bob"), Party("carol")]
    state = [funded(p, 10_000_000) for p in ps]
    ring, bodies, proofs, _opens, _news = build(ps, state, [500_000_000] * 3)
    head0 = bodies[0]["old_head"]
    times = {}

    P, R, cs = world()
    sigs, refused, ms = sign_all(P, R, cs, ring, bodies, proofs)
    times["on_clean"] = ms
    check("on, nothing caught: every place of every wire signs", all(len(g) == P.m for g in sigs) and not refused,
          refused[:2])
    check("on, nothing caught: the ring certificate checks and is recorded",
          ring_cert_ok(P, R, ring, bodies, sigs) is None and R.record_ring(P, ring, bodies, proofs, sigs) is None)

    P, R, cs = world()
    R.convicted[head0["account"]] = "bb" * 32
    sigs, refused, ms = sign_all(P, R, cs, ring, bodies, proofs)
    times["on_convicted"] = ms
    r0 = [r for r in refused if r[0] == 0]
    check("on, payer convicted: no place of the convicted account's wire signs",
          len(sigs[0]) == 0 and len(r0) == P.m and all("convicted" in r[2] for r in r0), f"{len(sigs[0])} signed; {r0[:1]}")
    check("on, payer convicted: the other wires are still signed (their payers are not convicted)",
          all(len(sigs[i]) == P.m for i in (1, 2)))
    check("on, payer convicted: the ring certificate fails, so the consortium records nothing",
          ring_cert_ok(P, R, ring, bodies, sigs) is not None and R.record_ring(P, ring, bodies, proofs, sigs) is not None
          and not R.ring_consumed)

    P, R, cs = world()
    places = signer_places(P, R, head0)
    shut = places[:2]
    for s in shut:
        cs[s].__dict__.setdefault("closed_slots", {})[head_digest(head0)] = b"\x01" * 32
    sigs, refused, _ = sign_all(P, R, cs, ring, bodies, proofs)
    r0 = [r for r in refused if r[0] == 0]
    check("on, slot closed at two places: those two refuse, citing the closed slot",
          sorted(r[1] for r in r0) == sorted(shut) and all("closed" in r[2] for r in r0), r0)
    check("on, slot closed at two places: the open places still sign (each seat holds its own record)",
          len(sigs[0]) == P.m - 2)

    P, R, cs = world(ret=True)

    class Fake:
        body = {"old_head": head0}
    saved = core.bad_proof_payer
    core.bad_proof_payer = lambda P_, R_, cert: head0["account"] if cert is Fake else None
    try:
        R.caught_log = [Fake]
        sigs, refused, _ = sign_all(P, R, cs, ring, bodies, proofs)
    finally:
        core.bad_proof_payer = saved
    r0 = [r for r in refused if r[0] == 0]
    check("on with caught_return: every place reads the stream first, closes the slot and refuses",
          len(sigs[0]) == 0 and len(r0) == P.m and all("closed" in r[2] for r in r0) and
          all(caught_closed(P, cs[s], head0) for s in signer_places(P, R, head0)), r0[:1])

    P, R, cs = world(caught=False)
    R.convicted[head0["account"]] = "bb" * 32
    for s in signer_places(P, R, head0):
        cs[s].__dict__.setdefault("closed_slots", {})[head_digest(head0)] = b"\x01" * 32
    sigs, refused, ms = sign_all(P, R, cs, ring, bodies, proofs)
    times["off_convicted"] = ms
    check("off: unchanged, every place still signs a convicted account's ring (OPEN for payer_convict alone)",
          all(len(g) == P.m for g in sigs) and not refused)

    def med(x):
        x = sorted(x)
        return round(x[len(x) // 2], 2) if x else None
    t = {k: {"median_ms": med(v), "max_ms": round(max(v), 2), "calls": len(v)} for k, v in times.items()}
    check("timing (one sign_ring call, MEASURED)", True, t)
    npass = sum(r["pass"] for r in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "times": t, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
