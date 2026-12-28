import copy
import os
import sys
import time

R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import ring as rg
from ecash2.core import Certificate, H, Lab, Params, Refused, Stall, canon, check_fold, signer_places

RESULTS, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {str(detail)[:240]}", flush=True)

def build(P, L, heads, owners, outside, deadline=10 ** 6):
    k = len(heads)
    wires = [rg.post_pending_open(heads[i], [(heads[(i + 1) % k]["account"], 500 * D), (outside, 2 * D)], deadline)
             for i in range(k)]
    ring = {"wires": wires, "links": [[[i, 0], (i + 1) % k, ""] for i in range(k)]}
    bodies, vals = [], []
    for i, h in enumerate(heads):
        places = signer_places(P, L.roster, h)
        extra = {"epoch": h["epoch"], "roster": L.roster.digest(h["epoch"]), "places": H("places", canon(places)).hex()}
        b, v = rg.ring_body_open(P, ring, i, h, extra=extra)
        bodies.append(b)
        vals.append(v)
    ring["auth"] = [rg.authorize(o, b) for o, b in zip(owners, bodies)]
    return ring, bodies, vals

def sign_wire(P, L, ring, bodies, vals, i, prev):
    return {s: L.net.checkers[s].sign_ring(ring, bodies, vals, i, prev=prev)
            for s in signer_places(P, L.roster, bodies[i]["old_head"])}

def world(on, record=True):
    P = Params(n=5, m=7, v=5, u=4)
    P.ring_settle = True
    P.ring_out_fold = on
    L = Lab(P, seats=30, seed=17, stake=200_000 * D)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    dave = L.open_account("dave", 10 * D)
    heads, owners, prevs = [w.head for w in ws], [w.owner for w in ws], [w.last for w in ws]
    ring, bodies, vals = build(P, L, heads, owners, dave.account)
    sigs = [sign_wire(P, L, ring, bodies, vals, i, prevs[i]) for i in range(3)]
    why = L.roster.record_ring(P, ring, bodies, vals, sigs, prevs) if record else "not recorded"
    return P, L, ws, dave, ring, bodies, sigs, prevs, why

def ring_fold(ring, bodies, sigs, prevs, i, out, blob=None):
    cert = Certificate(bodies[i], {s: {"serial": x["serial"], "sig": x["sig"]} for s, x in sigs[i].items()}, [], prevs[i])
    return {"kind": "credit", "cert_obj": cert, "out": out,
            "ring": blob if blob is not None else {"ring": ring, "bodies": bodies}}

def pays(w, fold):
    try:
        return w.pay([], [fold]), None
    except (Refused, Stall) as x:
        return None, getattr(x, "why", str(x))
    except Exception as x:
        return None, f"{type(x).__name__}: {x}"

def why_of(P, L, w, fold):

    return check_fold(P, L.roster, fold, w.account, w.head, b"")[0]

def main():

    P, L, ws, dave, ring, bodies, sigs, prevs, why = world(True)
    check("on: the ring is recorded (its $2 outputs to Dave left unlinked)", why is None, why)
    before = dave.head["balance"] + dave.head["fee_credit"]
    cert, err = pays(dave, ring_fold(ring, bodies, sigs, prevs, 0, 1))
    check("on: Dave folds the $2 output of Alice's ring body; the payment is certified", cert is not None, err)
    after = dave.head["balance"] + dave.head["fee_credit"]
    check("on: Dave's value (balance and fee credit) rises by $2 less the fee", cert is not None and
          after == before + 2 * D - cert.body["fee"], f"{before} -> {after}, fee {cert.body['fee'] if cert else None}")
    _, err2 = pays(dave, ring_fold(ring, bodies, sigs, prevs, 0, 1))
    check("on: the same output folded again into Dave's next head -> refused", err2 is not None, err2)
    cert3, err3 = pays(dave, ring_fold(ring, bodies, sigs, prevs, 2, 1))
    check("on: Carol's $2 output to Dave folds too (another wire of the ring)", cert3 is not None, err3)

    bob = ws[1]
    w = why_of(P, L, bob, ring_fold(ring, bodies, sigs, prevs, 0, 0))
    check("on: a linked output (Alice's $500 to Bob) shown this way -> refused, consumed with its ring",
          w is not None and "consumed with its ring" in w, w)
    w = why_of(P, L, ws[0], ring_fold(ring, bodies, sigs, prevs, 1, 1))
    check("on: Bob's $2 output folded by Alice (not its payee) -> refused", w is not None, w)
    bad = copy.deepcopy({"ring": ring, "bodies": bodies})
    bad["ring"]["links"] = bad["ring"]["links"][:2]
    w = why_of(P, L, dave, ring_fold(ring, bodies, sigs, prevs, 1, 1, blob=bad))
    check("on: the ring shown with a link dropped -> refused, not the recorded ring",
          w is not None and "not the one the consortium recorded" in w, w)
    few = [dict(list(sigs[1].items())[:P.n - 1])] * 3
    w = why_of(P, L, dave, ring_fold(ring, bodies, few, prevs, 1, 1))
    check(f"on: only {P.n - 1} ring signatures of the paying wire -> refused", w is not None and "only 4 valid" in w, w)
    other = copy.deepcopy(sigs)
    sd = list(other[1])[0]
    other[1] = {s: (dict(x, sig=other[1][sd]["sig"]) if s != sd else x) for s, x in other[1].items()}
    w = why_of(P, L, dave, ring_fold(ring, bodies, other, prevs, 1, 1))
    check("on: signatures copied from one place to the others count once -> refused", w is not None and "valid" in w, w)
    w = why_of(P, L, dave, ring_fold(ring, bodies, sigs, prevs, 1, 7))
    check("on: an output index the body does not have -> refused", w is not None, w)
    w = why_of(P, L, dave, ring_fold(ring, bodies, sigs, prevs, 1, 1, blob="x"))
    check("on: a malformed ring blob -> refused", w is not None, w)

    P2, L2, ws2, dave2, ring2, bodies2, sigs2, prevs2, _ = world(True, record=False)
    w = why_of(P2, L2, dave2, ring_fold(ring2, bodies2, sigs2, prevs2, 0, 1))
    check("on: a ring with all its signatures but never recorded -> refused",
          w is not None and "recorded" in w, w)
    _, err = pays(dave2, ring_fold(ring2, bodies2, sigs2, prevs2, 0, 1))
    check("on: Dave cannot fold from it either (the consume places refuse)", err is not None, err)

    P3, L3, ws3, dave3, ring3, bodies3, sigs3, prevs3, why3 = world(False)
    check("off: the ring is recorded as before", why3 is None, why3)
    _, err = pays(dave3, ring_fold(ring3, bodies3, sigs3, prevs3, 0, 1))
    check("off: Dave's fold of the $2 output is refused", err is not None, err)
    w = why_of(P3, L3, dave3, ring_fold(ring3, bodies3, sigs3, prevs3, 0, 1))
    check("off: check_fold judges it as an ordinary credit (no ring reasons)",
          w is not None and "ring" not in w, w)

    P4 = Params(n=5, m=7, v=5, u=4)
    P4.ring_settle = True
    L4 = Lab(P4, seats=30, seed=17, stake=200_000 * D)
    a, b = L4.open_account("alice", 10 * D), L4.open_account("bob", 10 * D)
    c = a.pay([{"payee": b.account, "amount": 3 * D}])
    f = b.approvals(L4.credit(c, 0), None)
    binding = b.bind([], [f])
    times = {False: 1e9, True: 1e9}
    for _ in range(7):
        for on in (False, True):
            P4.ring_out_fold = on
            why = check_fold(P4, L4.roster, f, b.account, b.head, binding)[0]
            if why:
                times[on] = -1
            t = time.perf_counter()
            for _ in range(30):
                check_fold(P4, L4.roster, f, b.account, b.head, binding)
            times[on] = min(times[on], (time.perf_counter() - t) / 30) if times[on] >= 0 else -1
    P4.ring_out_fold = True
    cb, err = pays(b, f)
    check("on: an ordinary credit checks and folds as before", times[True] > 0 and times[False] > 0 and cb is not None, err)
    print(f"INFO check_fold of an ordinary credit: {times[False] * 1e3:.3f} ms off, {times[True] * 1e3:.3f} ms on "
          f"(MEASURED, best of 7 x 30, same lab and fold)")
    check("on: an ordinary credit's check_fold costs the same within 5 per cent (MEASURED)",
          times[True] <= times[False] * 1.05, f"{times[False] * 1e3:.3f} / {times[True] * 1e3:.3f} ms")
    P, L, ws, dave, ring, bodies, sigs, prevs, _ = world(True)
    f = ring_fold(ring, bodies, sigs, prevs, 1, 1)
    t = time.perf_counter()
    for _ in range(30):
        check_fold(P, L.roster, f, dave.account, dave.head, b"")
    print(f"INFO ring origin check at a seat, up to the approvals: {(time.perf_counter() - t) / 30 * 1e3:.2f} ms "
          f"(MEASURED, 30 runs; a new kind of fold, on only)")

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass, {time.time() - T0:.0f} s")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
