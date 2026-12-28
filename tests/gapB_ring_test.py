import copy
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import ring as rg
from ecash2 import wirejury as WJ
from ecash2.core import (H, Lab, Params, Refused, Silent, Wallet, canon, default_params, lapse_cert_ok,
                         ring_cert_ok, ring_need, ring_places, signer_places)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "ring_test.json")
D = 1_000_000
RING_ON = ("ring_settle", "ring_expiry", "ring_convict_ok", "ring_wire_jury")
OFF = dict(ring_settle=False, ring_expiry=False, ring_convict_ok=False, ring_wire_jury=False)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(f, tag=None):
    try:
        f()
    except (Refused, Silent, ValueError) as e:
        return (tag is None or tag in str(e)), str(e)[:160]
    return False, "no refusal"

def t_default():
    D_ = default_params()
    check("default.on_in_intro126", all(getattr(D_, k) is True for k in RING_ON), [getattr(D_, k) for k in RING_ON])
    check("default.off_in_Params", all(getattr(Params(), k) is False for k in RING_ON))
    check("default.need_171", ring_need(D_) == 171 and ring_need(default_params(**OFF)) == 86)
    check("default.wire_jury_needs_wire_jury",
          *refuses(lambda: default_params(wire_jury=0, wire_canon=False, wire_cap_stakes=False, wire_stake_count=False,
                                          wire_cap_86=False, wire_echo=False, wire_redraw=False), "ring_wire_jury"))
    check("default.convict_needs_ring_convict_ok",
          *refuses(lambda: default_params(ring_convict_ok=False, ring_wire_jury=False, ring_expiry=False), "ring_convict_ok"))
    check("default.earlier_intro126_reproduces", default_params(**OFF).ring_settle is False)

def lab(seed=17, **kw):
    P = default_params(**kw)
    return P, Lab(P, seats=300, seed=seed, stake=2_000 * D)

def build(P, L, heads, owners, amounts, deadline=10 ** 6):
    k = len(heads)
    wires = [rg.post_pending_open(heads[i], [(heads[(i + 1) % k]["account"], amounts[i])], deadline) for i in range(k)]
    ring = {"wires": wires, "links": [[[i, 0], (i + 1) % k, ""] for i in range(k)]}
    bodies, vals = [], []
    for i, h in enumerate(heads):
        places = signer_places(P, L.roster, h)
        extra = {"epoch": h["epoch"], "roster": L.roster.digest(h["epoch"]), "places": H("places", canon(places)).hex()}
        b, v = rg.ring_body_open(P, ring, i, h, extra=extra)
        bodies.append(b)
        vals.append(v)
    ring["auth"] = [rg.authorize(o, b, P) for o, b in zip(owners, bodies)]
    return ring, bodies, vals

def commit(P, L, ring, bodies, vals, prevs, i, seats=None):
    got, errs = {}, []
    for s in (seats if seats is not None else ring_places(P, L.roster, bodies[i]["old_head"])):
        try:
            got[s] = L.net.checkers[s].sign_ring(ring, bodies, vals, i, prev=prevs[i])
        except (Refused, Silent) as e:
            errs.append((s, str(e)[:80]))
    return got, errs

def t_ring():
    P, L = lab()
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], ws, [w.last for w in ws]
    h0 = heads[0]
    js = ring_places(P, L.roster, h0)
    wrec = {"rail": "ACH", "ext_id": "X-1", "amount": 1 * D, "payee": h0["account"], "epoch": L.roster.current(),
            "at": WJ.head_ref(h0)}
    same = sorted(js) == sorted(WJ.jury(L.roster, wrec))
    check("jury.256_drawn_as_a_wire_into_the_head", len(js) == 256 and len(set(js)) == 256 and same,
          f"{len(js)} seats; same as the head's wire jury {same}")
    sp = signer_places(P, L.roster, h0)
    off = [s for s in sp if s not in js]
    ring, bodies, vals = build(P, L, heads, owners, [500 * D] * 3)
    check("ring.holds_K1_to_K6", rg.check_ring(P, ring, bodies, vals, L.roster.current()) is None)

    check("ring.k6_hash_signature_from_100", all(a.get("ots") == 1 for a in ring["auth"]), [a.get("ots") for a in ring["auth"]])
    r_ed = dict(ring, auth=[Wallet.owner_sign(ws[0], rg.body_auth_msg(bodies[0]), None)] + ring["auth"][1:])
    check("ring.k6_ed25519_from_100_refused",
          *refuses(lambda: (_ for _ in ()).throw(Refused(rg.check_ring(P, r_ed, bodies, vals, L.roster.current())))
                   if rg.check_ring(P, r_ed, bodies, vals, L.roster.current()) else None, "hash signature"))
    if off:
        check("jury.signer_place_off_the_wire_jury_refuses",
              *refuses(lambda: L.net.checkers[off[0]].sign_ring(ring, bodies, vals, 0, prev=prevs[0]), "assigned"))
    t = time.perf_counter()
    sigs = [commit(P, L, ring, bodies, vals, prevs, i) for i in range(3)]
    ms = (time.perf_counter() - t) * 1000 / (3 * 256)
    check("ring.every_jury_seat_commits", all(len(g) == 256 and not e for g, e in sigs),
          [(len(g), e[:1]) for g, e in sigs])
    full = [g for g, _ in sigs]
    cut = [dict(list(g.items())[:171]) for g in full]
    check("ring.171_of_256_make_the_certificate", ring_cert_ok(P, L.roster, ring, bodies, cut, prevs) is None)
    short = copy.deepcopy(cut)
    short[1] = dict(list(short[1].items())[:170])
    why = ring_cert_ok(P, L.roster, ring, bodies, short, prevs)
    check("ring.170_refused", why is not None and "170" in why, why)
    why = L.roster.record_ring(P, ring, bodies, vals, cut, prevs)
    check("ring.consortium_records_it", why is None and len(L.roster.ring_consumed) == 3, why)
    check("timing.sign_ring_ms_a_seat", True, round(ms, 2))
    return P, L

def t_lapse_and_expiry():
    P, L = lab(seed=19)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], ws, [w.last for w in ws]
    dl = L.roster.current()
    ring, bodies, vals = build(P, L, heads, owners, [500 * D] * 3, deadline=dl)
    g0, _ = commit(P, L, ring, bodies, vals, prevs, 0)
    check("lapse.partial_commit", len(g0) == 256)
    L.tick(1 + P.ring_grace)
    now = L.roster.current()
    js1 = ring_places(P, L.roster, bodies[1]["old_head"])
    w1 = dict(copy.deepcopy(ring["wires"][1]), head=copy.deepcopy(bodies[1]["old_head"]))
    s1 = {}
    for s in js1:
        try:
            s1[s] = L.net.checkers[s].sign_lapse(copy.deepcopy(w1), now)
        except (Refused, Silent):
            pass
    check("lapse.uncommitted_wire_lapses_on_its_own_jury",
          len(s1) == 256 and lapse_cert_ok(P, L.roster, w1, w1["head"], dict(list(s1.items())[:171])) is None,
          f"{len(s1)} signed")
    why = lapse_cert_ok(P, L.roster, w1, w1["head"], dict(list(s1.items())[:170]))
    check("lapse.170_refused", why is not None, why)
    w0 = dict(copy.deepcopy(ring["wires"][0]), head=copy.deepcopy(bodies[0]["old_head"]))
    s = next(iter(g0))
    check("expiry.committed_place_keeps_its_commit_before_the_record",
          *refuses(lambda: L.net.checkers[s].sign_lapse(copy.deepcopy(w0), now), "already spent"))
    why = L.roster.expire_ring(P, ring, bodies, vals, now)
    check("expiry.committee_records_the_expiry", why is None, why)
    s0 = {}
    for x in ring_places(P, L.roster, bodies[0]["old_head"]):
        try:
            s0[x] = L.net.checkers[x].sign_lapse(copy.deepcopy(w0), now)
        except (Refused, Silent):
            pass
    check("expiry.committed_places_drop_the_commit_and_sign_the_lapse",
          len(s0) == 256 and lapse_cert_ok(P, L.roster, w0, w0["head"], s0) is None, f"{len(s0)} signed")
    why = L.roster.record_ring(P, ring, bodies, vals, [g0, {}, {}], prevs)
    check("expiry.ring_never_recorded_after", why is not None, why)

def t_convict():
    P, L = lab(seed=23)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], ws, [w.last for w in ws]
    ring, bodies, vals = build(P, L, heads, owners, [500 * D] * 3)
    g0, _ = commit(P, L, ring, bodies, vals, prevs, 0)
    sp = signer_places(P, L.roster, heads[0])
    both = [s for s in sp if s in g0]

    try:
        ws[0].pay([{"payee": ws[1].account, "amount": 1 * D}])
        went = True
    except Exception as e:
        went, err = False, f"{type(e).__name__}: {str(e)[:100]}"
    check("convict.ordinary_body_on_a_committed_slot_does_not_go_through", not went,
          err if not went else f"went through; {len(both)} signer places also on the wire jury")
    check("convict.nobody_convicted", heads[0]["account"] not in L.roster.convicted, list(L.roster.convicted)[:1])

def bench(arms=4):
    out = {"on": {"pay": [], "fold": []}, "off": {"pay": [], "fold": []}}
    labs = {}
    for name, kw in (("on", {}), ("off", OFF)):
        P, L = lab(seed=31, **kw)
        a, b = L.open_account("a", 200 * D), L.open_account("b", 0)
        labs[name] = (L, a, b)
    for _ in range(arms):
        for name in ("on", "off"):
            L, a, b = labs[name]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1 * D}])
            out[name]["pay"].append(time.perf_counter() - t)
            t = time.perf_counter()
            b.pay([], [L.credit(c, 0)])
            out[name]["fold"].append(time.perf_counter() - t)
    med = {k: {x: round(statistics.median(v[x]), 3) for x in v} for k, v in out.items()}
    r = {x: round(med["on"][x] / med["off"][x], 3) for x in ("pay", "fold")}
    check("latency.within_10_percent", all(v <= 1.10 for v in r.values()), f"on/off {r}; medians s {med}")
    return {"medians_s": med, "ratio_on_off": r, "arms": arms}

def main():
    t_default()
    t_ring()
    t_lapse_and_expiry()
    t_convict()
    lat = bench(int(os.environ.get("GAPB_ARMS", "4")))
    npass = sum(r["pass"] for r in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "latency": lat, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
