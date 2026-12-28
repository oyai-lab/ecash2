import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import chainseed
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset, signer_places,
                         verifier_places, head_digest, Certificate)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_chain_test.json")
SEATS = 200

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def PC(**more):
    return Params(**seed_preset("c32", chain_seed=True, **more))

def lab_of(P, seed=7):
    lab = Lab(P, seats=SEATS, seed=seed)
    return lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def t_params():
    check("params.off_by_default", Params().chain_seed is False)
    try:
        Params(chain_seed=True)
        check("params.needs_seed_table", False)
    except ValueError as e:
        check("params.needs_seed_table", True, e)

def t_pays():
    P = PC()
    lab, a, b = lab_of(P)
    t = time.time()
    c1 = a.pay(out(b))
    c2 = a.pay(out(b))
    b.pay([], [lab.credit(c1, 0), lab.credit(c2, 0)])
    rounds = len(lab.roster.__dict__.get("slot_rounds", []))
    ok = a.head["index"] == 3 and "round" not in a.head and "round" not in b.head and \
        getattr(a, "accept_error", None) is None and b.head["balance"] > 0
    check("pays.two_payments_and_a_fold", ok, f"a at index {a.head['index']}, b balance {b.head['balance']}; "
          f"{time.time() - t:.2f} s (MEASURED)")
    check("pays.no_round_published_after_openings", rounds <= 1, f"slot rounds published {rounds}")
    return lab, a, b

def t_unknown():
    P = PC()
    lab, a, b = lab_of(P, seed=8)
    a.pay(out(b))
    r = lab.roster
    req = a.build(out(b), [], epoch=r.current())
    nh = req.body["new_head"]
    check("unknown.while_buying", refuses(lambda: signer_places(P, r, nh)) is not None)
    cert = a.collect(req)
    check("unknown.signed_not_seen", refuses(lambda: signer_places(P, r, nh)) is not None,
          "certificate made, not yet shown to anyone")
    full = Certificate(cert.body, {k: dict(v) for k, v in cert.sigs.items()}, cert.skips, cert.prev, cert.folds,
                       cert.accept, cert.owner, cert.releases)
    a.advance(cert)
    a.acceptance(cert)
    sp = signer_places(P, r, a.head)
    check("unknown.known_once_signed", len(sp) == P.m and getattr(a, "accept_error", None) is None, len(sp))
    kept = [k for k, v in cert.sigs.items() if "link" in v]
    check("trim.one_chain_signature_kept", len(kept) == 1 and chainseed.link_from_cert(P, r, cert)[0] ==
          chainseed.head_link(P, r, a.head), f"chain signatures kept {len(kept)} of {len(cert.sigs)} signatures")
    return lab, a, b, full

def t_fixed(lab, a, b, cert):
    P, r = lab.P, lab.roster
    s1 = signer_places(P, r, a.head)
    v1 = verifier_places(P, r, a.head)
    r._ranked.clear()
    again = chainseed.record(P, r, cert)
    s2, v2 = signer_places(P, r, a.head), verifier_places(P, r, a.head)
    check("fixed.same_table", s1 == s2 and v1 == v2 and again == chainseed.head_link(P, r, a.head))
    lab.tick(1)
    r._ranked.clear()
    check("fixed.across_epoch_change", signer_places(P, r, a.head) == s1 and verifier_places(P, r, a.head) == v1,
          f"head epoch {a.head['epoch']}, now {r.current()}")

    first = chainseed.link_from_cert(P, r, cert)[1]
    c2 = Certificate(cert.body, {k: v for k, v in cert.sigs.items() if k != first}, cert.skips, cert.prev, cert.folds,
                     cert.accept, cert.owner, cert.releases)
    other = chainseed.link_from_cert(P, r, c2)[0]
    before = r.__dict__.get("chain_conflicts", 0)
    kept = chainseed.record(P, r, c2)
    check("unique.first_stands", other != again and kept == again and r.__dict__.get("chain_conflicts", 0) == before + 1)

def t_forged_and_choice():
    P = PC()
    lab, a, b = lab_of(P, seed=9)
    a.pay(out(b))
    r = lab.roster
    cert = a.collect(a.build(out(b), [], epoch=r.current()))
    places = signer_places(P, r, cert.spent_head())
    link0, seat0 = chainseed.link_from_cert(P, r, cert)
    sigs = {k: dict(v) for k, v in cert.sigs.items()}
    other = next(s for s in places if s in sigs and s != seat0 and "link" in sigs[s])
    sigs[seat0]["link"] = sigs[other]["link"]
    c2 = Certificate(cert.body, sigs, cert.skips, cert.prev, cert.folds, cert.accept, cert.owner, cert.releases)
    l2, s2 = chainseed.link_from_cert(P, r, c2)
    check("forged.passed_over", s2 != seat0 and l2 != link0, f"first place {seat0}, link now from {s2}")

    counted = [s for s in places if s in cert.sigs]
    links = set()
    for j in range(len(counted)):
        keep = counted[j:]
        if len(keep) < P.n:
            break
        cj = Certificate(cert.body, {s: cert.sigs[s] for s in keep}, cert.skips, cert.prev, cert.folds, cert.accept,
                         cert.owner, cert.releases)
        got = chainseed.link_from_cert(P, r, cj)
        links.add(got[0] if got else None)
    check("choice.at_most_m_minus_n_plus_1", len(links) <= P.m - P.n + 1,
          f"{len(links)} links open to the payer with {len(counted)} signatures held; bound {P.m - P.n + 1} (DERIVED)")

def t_rotten():
    P = PC()
    lab, a, b = lab_of(P, seed=10)
    a.pay(out(b))
    r = lab.roster
    sp = signer_places(P, r, a.head)
    lab.set_behavior([sp[0]], "rotten")
    c1 = a.collect(a.build(out(b), [], epoch=r.current()))
    l1, s1 = chainseed.link_from_cert(P, r, c1)

    from ecash2 import bls
    node = lab.net.checkers[sp[0]]
    sig2 = chainseed.sign_link(P, r, node.bsk, c1.body)
    ok = s1 == sp[0] and sig2 == c1.sigs[sp[0]]["link"] and \
        bls.verify(r.bls_key(c1.spent_head()["epoch"], sp[0]), chainseed.chain_msg(
            a.account, c1.spent_head()["index"], chainseed.head_link(P, r, c1.spent_head()), c1.digest()),
            bytes.fromhex(sig2))
    check("rotten.one_link_per_body", ok, f"link from {s1}; first place {sp[0]}")

def t_offbytes():
    P = Params(**seed_preset("c32"))
    lab, a, b = lab_of(P, seed=11)
    a.pay(out(b))
    c = a.pay(out(b))
    ok = "round" in c.body["new_head"] and all("link" not in v for v in c.sigs.values())
    check("offbytes.seed_table_alone_unchanged", ok)

if __name__ == "__main__":
    t_params()
    t_pays()
    lab, a, b, cert = t_unknown()
    t_fixed(lab, a, b, cert)
    t_forged_and_choice()
    t_rotten()
    t_offbytes()
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "seed_chain_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)
