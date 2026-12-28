import copy, json, os, sys, time
sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
from ecash2.core import Checker, Params, Roster, Refused, Silent, signer_places, lapse_cert_ok
from ring_test import Party, build, funded

OUT = []

def check(name, ok, detail=""):
    OUT.append({"check": name, "result": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail)[:160] if detail != "" else ""), flush=True)

def world(expiry=True, seats=12, grace=1):
    P = Params(n=4, m=5, v=2)
    P.ring_settle, P.ring_hidden = True, True
    P.ring_expiry, P.ring_grace = expiry, grace
    P.fixes["ring_prev"] = False
    R = Roster()
    cs = {f"s{i:02d}": Checker(f"s{i:02d}", P, R, None, None) for i in range(seats)}
    keys = {s: c.vk.hex() for s, c in cs.items()}
    R.new_epoch(keys, require_pop=False)
    R.new_epoch(keys, require_pop=False)
    return P, R, cs

def ask(f):
    try:
        f()
        return "signed"
    except (Refused, Silent) as e:
        return "refused: " + str(e)[:90]

RING = None

def ring3():
    global RING
    if RING is None:
        ps = [Party("alice"), Party("bob"), Party("carol")]
        state = [funded(p, 10_000_000) for p in ps]
        RING = build(ps, state, [500_000_000] * 3)
    return copy.deepcopy(RING[:3])

def commit(P, R, cs, ring, bodies, proofs, wires):
    sigs = [{} for _ in bodies]
    for i in wires:
        for s in signer_places(P, R, bodies[i]["old_head"]):
            sigs[i][s] = cs[s].sign_ring(ring, bodies, proofs, i)
    return sigs

LAST = {}

def lapse(P, R, cs, ring, bodies, i, at):
    w = dict(copy.deepcopy(ring["wires"][i]), head=copy.deepcopy(bodies[i]["old_head"]))
    out, LAST["sigs"], LAST["w"] = {}, {}, w
    for s in signer_places(P, R, bodies[i]["old_head"]):
        try:
            LAST["sigs"][s] = cs[s].sign_lapse(copy.deepcopy(w), at)
            out[s] = "signed"
        except (Refused, Silent) as e:
            out[s] = "refused: " + str(e)[:90]
    return out

def main():
    t0 = time.time()
    ring, bodies, proofs = ring3()
    D = min(w["deadline"] for w in ring["wires"])
    late = max(w["deadline"] for w in ring["wires"]) + 1

    for bad, kw in (("ring_expiry without ring_settle", dict(ring_expiry=True)),
                    ("ring_grace below zero", dict(ring_settle=True, ring_expiry=True, ring_grace=-1))):
        try:
            Params(n=4, m=5, v=2, **kw)
            check("Params refuses " + bad, False)
        except ValueError as e:
            check("Params refuses " + bad, True, e)

    P, R, cs = world(expiry=False)
    sigs = commit(P, R, cs, ring, bodies, proofs, (0, 1))
    lapse(P, R, cs, ring, bodies, 2, late)
    check("off: expire_ring refuses", R.expire_ring(P, ring, bodies, proofs, late + 5) == "ring expiry is off")
    l0 = lapse(P, R, cs, ring, bodies, 0, late + 5)
    check("off: wire 0 stays frozen (as built, model 31)", all(v != "signed" for v in l0.values()), list(l0.values())[:1])

    P, R, cs = world()
    sigs = commit(P, R, cs, ring, bodies, proofs, (0, 1))
    l2 = lapse(P, R, cs, ring, bodies, 2, late)
    check("on: wire 2 (walked away) signs its lapse after the deadline", all(v == "signed" for v in l2.values()))
    l0 = lapse(P, R, cs, ring, bodies, 0, late)
    check("on: before any expiry a place keeps its commit (no local timeout)", all(v != "signed" for v in l0.values()),
          list(l0.values())[:1])
    why = R.expire_ring(P, ring, bodies, proofs, D + P.ring_grace)
    check("on: no expiry until the grace has passed", why is not None, why)
    why = R.expire_ring(P, ring, bodies, proofs, D + P.ring_grace + 1)
    check("on: the committee records the expiry", why is None, why)
    check("on: expiry again is a no-op", R.expire_ring(P, ring, bodies, proofs, late + 9) is None)
    for i in (0, 1):
        li = lapse(P, R, cs, ring, bodies, i, late)
        check(f"on: after the recorded expiry wire {i}'s places drop the commit and sign the lapse",
              all(v == "signed" for v in li.values()), li)
        why = lapse_cert_ok(P, R, LAST["w"], LAST["w"]["head"], LAST["sigs"])
        check(f"on: wire {i}'s lapse signatures after the dropped commit make a valid lapse certificate", why is None, why)
        li2 = lapse(P, R, cs, ring, bodies, i, late)
        check(f"on: wire {i}'s lapse again is the same signature", all(v == "signed" for v in li2.values()))
    why = R.record_ring(P, ring, bodies, proofs, sigs)
    check("on: an expired ring is never recorded", why is not None, why)
    again = {s: ask(lambda s=s: cs[s].sign_ring(ring, bodies, proofs, 0)) for s in signer_places(P, R, bodies[0]["old_head"])}
    check("on: a place refuses the expired ring afterwards", all(v != "signed" for v in again.values()),
          list(again.values())[:1])

    P, R, cs = world()
    sigs = commit(P, R, cs, ring, bodies, proofs, (0, 1, 2))
    why = R.expire_ring(P, ring, bodies, proofs, late + 2, sigs=sigs)
    check("on: a full set presented is not expired", why is not None, why)
    check("on: the full set is recorded", R.record_ring(P, ring, bodies, proofs, sigs) is None)
    why = R.expire_ring(P, ring, bodies, proofs, late + 2)
    check("on: a recorded ring is never expired", why == "the ring is recorded", why)
    l1 = lapse(P, R, cs, ring, bodies, 1, late + 2)
    check("on: a recorded ring's places refuse the lapse", all(v != "signed" for v in l1.values()), list(l1.values())[:1])

    P, R, cs = world()
    commit(P, R, cs, ring, bodies, proofs, (0, 1))
    check("on, slow jury: expiry recorded", R.expire_ring(P, ring, bodies, proofs, late + 1) is None)
    ok = all(all(v == "signed" for v in lapse(P, R, cs, ring, bodies, i, late + 1).values()) for i in (0, 1, 2))
    check("on, slow jury: every wire then lapses (no freeze)", ok)

    P, R, cs = world()
    sigs = commit(P, R, cs, ring, bodies, proofs, (0, 1, 2))
    R.expire_ring(P, ring, bodies, proofs, late + 1)
    why = R.record_ring(P, ring, bodies, proofs, sigs)
    check("on: expiry first, then the full set: not recorded (never both)",
          why == "the ring committee recorded this ring's expiry", why)

    fails = sum(1 for r in OUT if not r["result"])
    res = {"rows": OUT, "pass": len(OUT) - fails, "of": len(OUT), "seconds": round(time.time() - t0, 1),
           "basis": "MEASURED, lab, code as checked out"}
    print(f"{len(OUT) - fails} of {len(OUT)} in {res['seconds']} s")
    if len(sys.argv) > 1:
        json.dump(res, open(sys.argv[1], "w"), indent=1)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
