import copy, json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import ring as rg
from ecash2.core import Checker, H, Params, Refused, Roster, Silent, ring_cert_ok, signer_places
from ring_test import Party, build, funded

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f, tag=None, kind=Refused):
    try:
        f()
    except kind as e:
        return (tag is None or tag in str(e)), str(e)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    return False, "no refusal"

def world(on=True, seats=12):
    P = Params(n=4, m=5, v=2)
    P.ring_settle = on
    P.ring_hidden = True
    P.fixes["ring_prev"] = False

    R = Roster()
    cs = {f"s{i:02d}": Checker(f"s{i:02d}", P, R, None, None) for i in range(seats)}
    keys = {s: c.vk.hex() for s, c in cs.items()}
    R.new_epoch(keys, require_pop=False)
    R.new_epoch(keys, require_pop=False)
    return P, R, cs

def sign_all(P, R, cs, ring, bodies, proofs):
    sigs = []
    for i, b in enumerate(bodies):
        places = signer_places(P, R, b["old_head"])
        sigs.append({s: cs[s].sign_ring(ring, bodies, proofs, i) for s in places})
    return sigs

def main():
    ps = [Party("alice"), Party("bob"), Party("carol")]
    state = [funded(p, 10_000_000) for p in ps]
    ring, bodies, proofs, opens, news = build(ps, state, [500_000_000] * 3)

    P, R, cs = world()
    t0 = time.time()
    sigs = sign_all(P, R, cs, ring, bodies, proofs)
    t_sign = time.time() - t0
    check("every place of every wire's draw signs the ring", all(len(x) == P.m for x in sigs),
          [len(x) for x in sigs])
    check("the ring certificate checks (n of m on each wire's slot)", ring_cert_ok(P, R, ring, bodies, sigs) is None)
    why = R.record_ring(P, ring, bodies, proofs, sigs)
    check("the consortium records the ring and consumes its three ring credits",
          why is None and len(R.ring_consumed) == 3, why)
    check("recording the same ring again is fine", R.record_ring(P, ring, bodies, proofs, sigs) is None)
    dg = rg.ring_digest(ring, bodies)
    acct, idx = bodies[0]["old_head"]["account"], bodies[0]["old_head"]["index"]
    place0 = signer_places(P, R, bodies[0]["old_head"])[0]
    row = cs[place0].mem.lookup(H("claim", acct, idx))
    check("the seat's durable claim on the head holds the ring digest", row is not None and row[0] == dg)
    check("slot: another body on that head is a conflict at that seat",
          cs[place0].mem.claim(H("claim", acct, idx), b"x" * 32, lambda s: b"")[0] == "conflict")

    Poff, Roff, csoff = world(on=False)
    p0 = signer_places(Poff, Roff, bodies[0]["old_head"])[0]
    check("switch off: a seat refuses the ring", *refuses(lambda: csoff[p0].sign_ring(ring, bodies, proofs, 0), "off"))
    P2, R2, cs2 = world()
    places = signer_places(P2, R2, bodies[0]["old_head"])
    out = next(s for s in cs2 if s not in places)
    check("a seat that is no place of the wire's head refuses",
          *refuses(lambda: cs2[out].sign_ring(ring, bodies, proofs, 0), "not an assigned place"))
    bad = copy.deepcopy(bodies)
    bad[1]["folds"].append({"kind": "credit", "nul": "00" * 32, "c": bodies[2]["outputs"][0]["c"]})
    check("a ring that fails K2 is refused at the seat",
          *refuses(lambda: cs2[places[0]].sign_ring(ring, bad, proofs, 0), "ring refused"))
    late = copy.deepcopy(ring)
    for w in late["wires"]:
        w["deadline"] = 0
    check("K5 at the seat: past the deadline is refused",
          *refuses(lambda: cs2[places[0]].sign_ring(late, bodies, proofs, 0), "deadline"))
    check("no such wire", *refuses(lambda: cs2[places[0]].sign_ring(ring, bodies, proofs, 7), "malformed"))
    cs2[places[1]].behavior = "rotten"
    check("a seat that is not honest stays silent", *refuses(lambda: cs2[places[1]].sign_ring(ring, bodies, proofs, 0),
                                                             kind=Silent))

    few = copy.deepcopy(sigs)
    for s in list(few[1])[:P.m - P.n + 1]:
        del few[1][s]
    check("too few signatures on one wire is refused", *refuses(
        lambda: (_ for _ in ()).throw(Refused(R.record_ring(P, ring, bodies, proofs, few) or "accepted")),
        "only 3 valid"))
    moved = copy.deepcopy(sigs)
    moved[1], moved[2] = sigs[2], sigs[1]
    w = ring_cert_ok(P, R, ring, bodies, moved)
    check("signatures moved to another wire's slot do not count there", w is not None, w)
    forged = copy.deepcopy(sigs)
    s0 = next(iter(forged[0]))
    forged[0][s0] = dict(forged[0][s0], sig="00" * 64)
    for s in list(forged[0])[1:P.m - P.n + 1]:
        del forged[0][s]
    w = ring_cert_ok(P, R, ring, bodies, forged)
    check("a forged signature does not count", w is not None and "only" in w, w)
    R3 = R
    n0 = next(iter(R3.ring_consumed))
    R3.ring_consumed[n0] = "ff" * 32
    w = R3.record_ring(P, ring, bodies, proofs, sigs)
    check("a ring credit already consumed by another ring is refused", w is not None and "already" in w, w)
    Roff.ring_consumed.clear()
    check("switch off: the consortium refuses the ring", Roff.record_ring(Poff, ring, bodies, proofs, sigs) is not None)
    w = R.record_ring(P, ring, bad, proofs, sigs)
    check("the consortium checks the ring itself (K2)", w is not None and "does not hold" in w, w)

    pw = dict(ring["wires"][0], head=state[0][0])
    P4, R4, cs4 = world()
    pl = signer_places(P4, R4, bodies[0]["old_head"])
    check("the lapse before the deadline is refused",
          *refuses(lambda: cs4[pl[0]].sign_lapse(pw, pw["deadline"]), "deadline"))
    check("the lapse must name the wire's own head",
          *refuses(lambda: cs4[pl[0]].sign_lapse(dict(pw, head=state[1][0]), 101), "head"))
    check("after the deadline a place signs the lapse", "sig" in cs4[pl[0]].sign_lapse(pw, 101))
    check("slot: a place that signed the lapse refuses the ring",
          *refuses(lambda: cs4[pl[0]].sign_ring(ring, bodies, proofs, 0), "already spent"))
    check("slot: a place that signed the ring refuses the lapse",
          *refuses(lambda: cs[place0].sign_lapse(pw, 101), "already spent"))
    check("slot: the same ring again gives the same signature",
          cs[place0].sign_ring(ring, bodies, proofs, 0) == sigs[0][place0])

    check("timing", True, f"{sum(len(x) for x in sigs)} ring signatures (each checks the whole ring) {t_sign:.1f} s")
    npass = sum(r["pass"] for r in OUT)
    print(f"\n{npass} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"pass": npass, "of": len(OUT), "checks": OUT, "sign_s": t_sign},
              open(os.path.join(R0, "results", "ring_core_test.json"), "w"), indent=1)
    return npass == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
