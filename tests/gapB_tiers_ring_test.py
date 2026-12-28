import copy
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
from gapB_ring_test import build, commit
from ecash2 import ring as rg
from ecash2.core import Lab, Params, default_params, fee_for, ring_cert_ok

D = 1_000_000
RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "gapB", "tiers_ring_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def tiers(**kw):
    return default_params(hidden_amounts=True, hidden_tiers=True, compact_proofs=True, profile="tiers_2800",
                          call_timeout=60.0, epoch_seconds=60.0, **kw)

def t_params():
    try:
        tiers(ring_hidden=True)
        check("params.ring_hidden_with_tiers_refused", False, "no refusal")
    except ValueError as e:
        check("params.ring_hidden_with_tiers_refused", "ring_hidden with hidden_tiers" in str(e), e)
    P = default_params()
    h = {"account": "x", "index": 0, "balance": 10_000 * D, "fee_credit": 0, "epoch": 0, "beacon": 0}
    ring = {"wires": [rg.post_pending_open(h, [("y", 500 * D)], 10)], "links": []}
    b, _ = rg.ring_body_open(P, ring, 0, h)
    check("params.fee_unchanged_without_tiers", b["fee"] == fee_for(P, b["outputs"]), b["fee"])

def t_lab():

    P = tiers(tier_pools=False)
    L = Lab(P, seats=300, seed=7, stake=20_000 * D)
    ws = [L.open_account(n, 10_000 * D, kind="wire") for n in ("a", "b", "c")]
    heads, prevs = [w.head for w in ws], [w.last for w in ws]
    ring, bodies, vals = build(P, L, heads, ws, [500 * D] * 3)
    open_fee = fee_for(P, bodies[0]["outputs"], form=False)
    check("ring.open_form_fee", all(b["fee"] == fee_for(P, b["outputs"], form=False) for b in bodies)
          and open_fee != fee_for(P, bodies[0]["outputs"], form=True), (open_fee, fee_for(P, [], form=True)))
    why = rg.check_ring(P, ring, bodies, vals, L.roster.current())
    check("ring.wire_accounts_ring_holds", why is None, why)
    t = time.perf_counter()
    sigs = [commit(P, L, ring, bodies, vals, prevs, i) for i in range(3)]
    ms = (time.perf_counter() - t) * 1000 / (3 * 256)
    check("ring.every_jury_seat_commits", all(len(g) == 256 and not e for g, e in sigs),
          [(len(g), e[:1]) for g, e in sigs])
    cut = [dict(list(g.items())[:171]) for g, _ in sigs]
    check("ring.171_of_256_certificate", ring_cert_ok(P, L.roster, ring, bodies, cut, prevs) is None)
    why = L.roster.record_ring(P, ring, bodies, vals, cut, prevs)
    check("ring.consortium_records_it", why is None and len(L.roster.ring_consumed) == 3, why)
    check("timing.sign_ring_ms_a_seat", True, round(ms, 2))

    ws2 = [L.open_account(n, 10_000 * D, kind="wire") for n in ("d", "e")]
    c = L.open_account("coin", 10_000 * D)
    try:
        build(P, L, [ws2[0].head, ws2[1].head, c.head], [ws2[0], ws2[1], c], [500 * D] * 3)
        check("coin.no_open_ring_body_from_a_hidden_head", False, "built")
    except (KeyError, ValueError) as e:
        check("coin.no_open_ring_body_from_a_hidden_head", True, type(e).__name__)

    fh = dict(c.head, balance=10_000 * D, fee_credit=0)
    r3, b3, v3 = build(P, L, [ws2[0].head, ws2[1].head, fh], [ws2[0], ws2[1], c], [500 * D] * 3)
    b3[2]["old_head"] = copy.deepcopy(c.head)
    why = rg.check_ring(P, r3, b3, v3, L.roster.current())
    check("coin.forged_open_body_on_hidden_head_refused", why is not None, why)
    g, errs = commit(P, L, r3, b3, v3, [ws2[0].last, ws2[1].last, c.last], 2)
    check("coin.no_seat_commits_it", len(g) == 0 and len(errs) > 0, errs[:1])

def main():
    t_params()
    t_lab()
    ok = all(r["pass"] for r in RES)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "gapB_tiers_ring_test", "pass": ok, "n": len(RES), "passed": sum(r["pass"] for r in RES),
                   "seconds": round(time.time() - T0, 1), "checks": RES,
                   "note": "MEASURED, 2-core lab, beside the full suite"}, f, indent=1)
    print(f"{sum(r['pass'] for r in RES)}/{len(RES)} {'ALL PASS' if ok else 'FAIL'} ({time.time() - T0:.0f} s)")
    return ok

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
