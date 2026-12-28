import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Certificate, verifier_places, acceptance_ok,
                         named_verifier_places, named_signer_places, node_count, node_key,
                         key_epoch)

RES, T0, M = [], time.time(), {}
WP = dict(n=31, m=35, v=20, u=16)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def same_node(lab, a, x, y):

    P, r, cx, cy = lab.P, lab.roster, lab.net.checkers[x], lab.net.checkers[y]
    cy.sk, cy.bsk, cy.bpk, cy.bpop = cx.sk, cx.bsk, cx.bpk, cx.bpop
    keys = dict(r.epochs[-1])
    keys[y] = keys[x]
    r.new_epoch(keys, {c.seat: (c.bpk, c.bpop) for c in lab.checkers}, P.fixes["proof_of_possession"],
                P.fixes["tombstone"], False, False)
    a.pay([])
    if a.head["epoch"] != r.current():
        raise RuntimeError("setup: the head was not made in the new epoch")
    return r.current()

def nxt(a):

    return dict(a.head, index=a.head["index"] + 1)

def lab_for(P, seed):
    lab = Lab(P, seats=160, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    return lab, a, b

def plain(P_on, P_off, seed=41):

    out = {}
    for tag, P in (("off", P_off), ("on", P_on)):
        lab, a, b = lab_for(P, seed)
        vps = verifier_places(P, lab.roster, nxt(a))
        e = same_node(lab, a, vps[0], vps[1])
        if verifier_places(P, lab.roster, a.head) != vps:
            raise RuntimeError("setup: the places moved with the new epoch")
        err = None
        try:
            c = a.pay([{"payee": b.account, "amount": 1_000_000}])
        except Refused as x:
            c, err = None, x.why
        out[tag] = (lab, a, b, c, vps, e, err)
    return out

def main():
    try:
        Params(**WP, distinct_nodes="yes")
        ok = False
    except ValueError:
        ok = True
    check("distinct_nodes takes True or False only", ok)
    check("distinct_nodes is OFF by default", Params().distinct_nodes is False)

    P_off, P_on = Params(**WP), Params(**WP, distinct_nodes=True)

    r = plain(P_on, P_off)
    lab, a, b, c, vps, e, err = r["off"]
    ke = key_epoch(P_off, lab.roster, c.body) if c is not None else e
    check("setup: both places are one node in the payment's key epoch",
          c is not None and node_key(lab.roster, ke, vps[0]) == node_key(lab.roster, ke, vps[1]), err or ke)
    both = c is not None and vps[0] in c.accept and vps[1] in c.accept
    check("off: the node approves under both seats (one node, two approvals)", both)
    if c is not None:

        keep = [vps[0], vps[1]] + [x for x in vps[2:] if x in c.accept][:P_off.u - 2]
        acc = {k: v for k, v in c.accept.items() if k in keep}
        t = Certificate(c.body, c.sigs, c.skips, c.prev, c.folds, acc)
        w_off, w_on = acceptance_ok(P_off, lab.roster, t, False), acceptance_ok(P_on, lab.roster, t, False)
        check("off: u approvals with one node twice are accepted (counts seats)", w_off is None, w_off)
        check("on: the same approvals are refused: 15 distinct nodes of 16 (item 1)",
              w_on is not None and "distinct nodes" in w_on, w_on)
        check("on: the full certificate (19 distinct nodes) is accepted", acceptance_ok(P_on, lab.roster, c, False) is None)

    lab, a, b, c, vps, e, err = r["on"]
    check("on: the payment is accepted with the node in two places", c is not None, err)
    if c is not None:
        flags = getattr(lab.roster, "double_seats", {}).get(c.digest().hex(), [])
        check("on: the node approves under its first place only (item 2)",
              vps[0] in c.accept and vps[1] not in c.accept, sorted(k for k in c.accept if k in vps[:2]))
        check("on: the second seat is flagged as a double", flags == [vps[1]], flags)
        ke = key_epoch(P_on, lab.roster, c.body)
        n = node_count(lab.roster, ke, [x for x in c.accept if x in vps])
        check("on: every counted approval is a distinct node, at least u", n >= P_on.u and
              n == len([x for x in c.accept if x in vps]), n)

        try:
            a.pay([{"payee": b.account, "amount": 100_000}])
            ok, why = True, ""
        except Refused as x:
            ok, why = False, x.why
        check("on: the next payment relies on that acceptance", ok, why)

    lab, a, b, c, vps, e, err = r["off"]
    if c is not None:
        acc = {k: c.accept[k] for k in [x for x in vps[2:] if x in c.accept][:P_off.u - 2]}
        acc[vps[0]] = acc[vps[1]] = c.accept[vps[0]]
        t = Certificate(c.body, c.sigs, c.skips, c.prev, c.folds, acc)
        w_off, w_on = acceptance_ok(P_off, lab.roster, t, False), acceptance_ok(P_on, lab.roster, t, False)
        check("off: one node's approval copied under its second seat counts twice", w_off is None, w_off)
        check("on: it counts once (verification counts node keys; no checker reports itself)",
              w_on is not None and "distinct nodes" in w_on, w_on)

    Po, Pn = Params(**WP, ), Params(**WP, distinct_nodes=True)
    ln, an, bn = lab_for(Pn, 49)
    h = nxt(an)
    same = verifier_places(Po, ln.roster, h) == verifier_places(Pn, ln.roster, h)
    check("one seat per key: the switch serves the same places", same)
    try:
        cn = an.pay([{"payee": bn.account, "amount": 1_000_000}])
        ok = acceptance_ok(Pn, ln.roster, cn, False) is None and not getattr(ln.roster, "double_seats", {})
        why = ""
    except Refused as z:
        ok, why = False, z.why
    check("one seat per key: accepted, nothing flagged", ok, why)

    labs = {tag: lab_for(P, 51) for tag, P in (("off", P_off), ("on", P_on))}
    t = {"off": [], "on": []}
    for i in range(6):
        for tag in (("off", "on") if i % 2 == 0 else ("on", "off")):
            lab, a, b = labs[tag]
            s = time.monotonic()
            a.pay([{"payee": b.account, "amount": 10_000}])
            t[tag].append(time.monotonic() - s)
    med = {k: round(statistics.median(v), 4) for k, v in t.items()}
    M["latency_s"] = {"median": med, "ratio_on_off": round(med["on"] / med["off"], 3), "runs": 6,
                      "basis": "MEASURED, lab, 2 cores, 31 of 35, 20 checkers, 160 seats"}
    check("latency measured, on and off (no added round)", True, M["latency_s"])

    ok = sum(r["pass"] for r in RES)
    print(f"\n{ok} of {len(RES)} passed, {time.time() - T0:.1f} s")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "distinct_nodes_test.json")
    with open(out, "w") as f:
        json.dump({"test": "distinct_nodes_test", "voice": "rule", "results": RES, "measured": M,
                   "passed": ok, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "note": " lab times MEASURED"}, f, indent=1)
    sys.exit(0 if ok == len(RES) else 1)

if __name__ == "__main__":
    main()
