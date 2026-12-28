import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import chainseed
from ecash2.core import (Lab, Params, seed_preset, signer_places, verifier_places, Certificate)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_canonical_test.json")
SEATS = 200

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PC(**more):
    return Params(**seed_preset("c32", chain_seed=True, canonical_jury=True, **more))

def lab_of(P, seed=7):
    lab = Lab(P, seats=SEATS, seed=seed)
    return lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def table(P, r, head):
    r._ranked.clear()
    return signer_places(P, r, head), verifier_places(P, r, head)

def t_params():
    check("params.off_by_default", Params().canonical_jury is False)
    try:
        Params(**seed_preset("c32", canonical_jury=True))
        check("params.needs_chain_seed", False)
    except ValueError as e:
        check("params.needs_chain_seed", True, e)

def t_pays():
    P = PC()
    lab, a, b = lab_of(P)
    t = time.time()
    c1 = a.pay(out(b))
    c2 = a.pay(out(b))
    b.pay([], [lab.credit(c1, 0), lab.credit(c2, 0)])
    rounds = len(lab.roster.__dict__.get("slot_rounds", []))
    ok = a.head["index"] == 3 and "round" not in a.head and getattr(a, "accept_error", None) is None and \
        b.head["balance"] > 0
    check("pays.two_payments_and_a_fold", ok, f"a at index {a.head['index']}, b balance {b.head['balance']}; "
          f"{time.time() - t:.2f} s (MEASURED)")
    links = sum(1 for c in (c1, c2) for v in c.sigs.values() if isinstance(v, dict) and "link" in v)
    check("pays.no_chain_signature", links == 0 and not lab.roster.__dict__.get("chain_links"),
          f"link fields {links}; links stored {len(lab.roster.__dict__.get('chain_links', {}))}")
    check("pays.no_round_published_after_openings", rounds <= 1, f"slot rounds published {rounds}")

def t_known_one_table_spend_time():
    P = PC()
    lab, a, b = lab_of(P, seed=8)
    a.pay(out(b))
    r = lab.roster
    req = a.build(out(b), [], epoch=r.current())
    nh = req.body["new_head"]
    before = table(P, r, nh)
    check("known.at_build", len(before[0]) == P.m and len(before[1]) == P.v, f"{len(before[0])} signers, "
          f"{len(before[1])} checkers worked out from the body alone")
    cert = a.collect(req)
    places = signer_places(P, r, cert.spent_head())
    counted = [s for s in places if s in cert.sigs]
    tables = set()
    for j in range(len(counted)):
        for keep in (counted[j:], counted[:len(counted) - j]):
            if len(keep) < P.n:
                continue
            cj = Certificate(cert.body, {s: cert.sigs[s] for s in keep}, cert.skips, cert.prev, cert.folds,
                             cert.accept, cert.owner, cert.releases)
            got = table(P, r, cj.body["new_head"])
            tables.add((tuple(got[0]), tuple(got[1])))
    check("one_table.whatever_signatures", tables == {(tuple(before[0]), tuple(before[1]))},
          f"{len(tables)} table(s) over {len(counted)} signatures held, threshold {P.n} (chain seed bound "
          f"{P.m - P.n + 1}, DERIVED)")
    a.advance(cert)
    a.acceptance(cert)
    after = table(P, r, a.head)
    check("known.same_after_signing", after == before and getattr(a, "accept_error", None) is None)
    for _ in range(2):
        lab.tick(1)
    later = table(P, r, a.head)
    check("spend_time.same_after_epoch_changes", later == before, f"head epoch {a.head['epoch']}, now {r.current()}")
    c3 = a.pay(out(b))
    check("spend_time.pays_later", c3 is not None and a.head["index"] == 4 and getattr(a, "accept_error", None) is None,
          f"a at index {a.head['index']}; acceptance {getattr(a, 'accept_error', None)}")
    return lab, a, b

def t_distinct(lab, a, b):
    P, r = lab.P, lab.roster
    ta = table(P, r, a.head)[0]
    hb = dict(a.head, account=b.account)
    other_acct = table(P, r, hb)[0]
    hn = dict(a.head, index=a.head["index"] + 1)
    other_idx = table(P, r, hn)[0]
    check("distinct.accounts_and_heads", ta != other_acct and ta != other_idx,
          f"overlap with another account {len(set(ta) & set(other_acct))} of {P.m}; with the next head number "
          f"{len(set(ta) & set(other_idx))} of {P.m}")

def t_v3933():

    P = Params(**seed_preset("c32", signers="v3933", chain_seed=True, canonical_jury=True))
    lab, a, b = lab_of(P, seed=12)
    a.pay(out(b))
    r = lab.roster
    req = a.build(out(b), [], epoch=r.current())
    want = table(P, r, req.body["new_head"])
    cert = a.collect(req)
    counted = [s for s in signer_places(P, r, cert.spent_head()) if s in cert.sigs]
    tables, tried = set(), 0
    for j in range(0, len(counted) - P.n + 1):
        keep = counted[j:j + P.n]
        cj = Certificate(cert.body, {s: cert.sigs[s] for s in keep}, cert.skips, cert.prev, cert.folds, cert.accept,
                         cert.owner, cert.releases)
        got = table(P, r, cj.body["new_head"])
        tables.add((tuple(got[0]), tuple(got[1])))
        tried += 1
    check("one_table.v3933_128_of_86", P.m == 128 and P.n == 86 and tables == {(tuple(want[0]), tuple(want[1]))},
          f"{len(tables)} table(s) over {tried} signature sets of {P.n} from {len(counted)} held (chain seed bound "
          f"{P.m - P.n + 1}, DERIVED)")

def t_offbytes():
    P = Params(**seed_preset("c32", chain_seed=True))
    lab, a, b = lab_of(P, seed=11)
    a.pay(out(b))
    c = a.collect(a.build(out(b), [], epoch=lab.roster.current()))
    links = sum(1 for v in c.sigs.values() if isinstance(v, dict) and "link" in v)
    check("offbytes.chain_seed_alone_unchanged", links >= P.n and not chainseed.canonical(P),
          f"{links} link signatures on {len(c.sigs)} signatures")

if __name__ == "__main__":
    t_params()
    t_pays()
    lab, a, b = t_known_one_table_spend_time()
    t_distinct(lab, a, b)
    t_v3933()
    t_offbytes()
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "seed_canonical_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)
