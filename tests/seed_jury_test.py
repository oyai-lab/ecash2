import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset, signer_places,
                         verifier_places, SIGNER_JURIES, node_key)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_jury_test.json")
SEATS = 320

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def lab_of(P, seed=7, **kw):
    lab = Lab(P, seats=SEATS, seed=seed, **kw)
    return lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

_CT = os.environ.get("ECASH2_CALL_TIMEOUT")

def J(name, **more):
    if _CT and "call_timeout" not in more:
        more["call_timeout"] = float(_CT)
    return Params(**seed_preset(name, signers="v3933", **more))

def t_juries():

    check("juries.table", SIGNER_JURIES == {"v3791": {"m": 35, "n": 31}, "v3933": {"m": 128, "n": 86},
                                            "v3950": {"m": 128, "n": 86, "echo_wait": True, "echo_overlap": True,
                                                      "payer_convict": True, "head_convict": True}},
          SIGNER_JURIES)
    P0 = Params(**seed_preset("c128"))
    check("juries.default_unchanged", (P0.m, P0.n) == (35, 31), f"m {P0.m} n {P0.n}")
    ok = all((J(nm).m, J(nm).n, J(nm).v, J(nm).u) == (128, 86, v, u)
             for nm, (v, u) in (("c128", (128, 86)), ("c64", (64, 52)), ("c32", (32, 26))))
    check("juries.v3933_on_presets", ok)
    try:
        seed_preset("c64", signers="x")
        check("juries.unknown_refused", False)
    except ValueError as e:
        check("juries.unknown_refused", True, e)
    P = Params()
    check("juries.params_default_unchanged", (P.m, P.n, P.seed_table) == (81, 75, False), f"m {P.m} n {P.n}")

def t_overlap():
    P = J("c128")
    lab, a, b = lab_of(P)
    a.pay(out(b))
    lab.roster.slot_wait(a.head["round"] + 1)
    sp = signer_places(P, lab.roster, a.head)
    s1, s2 = set(sp[:86]), set(sp[-86:])
    check("overlap.min_44", 2 * P.n - P.m == 44 and len(s1 & s2) == 44 and len(set(sp)) == 128,
          f"2n - m = {2 * P.n - P.m}; two 86-sets of the drawn 128 share {len(s1 & s2)} (DERIVED)")

def t_pays():
    for name in ("c128", "c64", "c32"):
        P = J(name)
        lab, a, b = lab_of(P)
        t = time.time()
        a.pay(out(b))
        c = a.pay(out(b))
        sp, vp = signer_places(P, lab.roster, c.spent_head()), verifier_places(P, lab.roster, c.spent_head())
        ok = len(sp) == 128 and len(vp) == P.v and not set(sp) & set(vp) and len(c.sigs) >= 86 \
            and getattr(a, "accept_error", None) is None and a.head["index"] == 3
        check(f"pays.{name}", ok, f"signers {len(sp)}, sigs {len(c.sigs)}, checkers {len(vp)}; two payments "
              f"{time.time() - t:.2f} s (MEASURED)")

def t_unknown():
    P = J("c64")
    lab, a, b = lab_of(P, seed=9)
    a.pay(out(b))
    r = lab.roster
    why = refuses(lambda: signer_places(P, r, a.head))
    r.slot_wait(a.head["round"] + 1)
    after = refuses(lambda: signer_places(P, r, a.head))
    check("unknown.not_before_fee", why is not None and after is None, f"before: {why}; after: {after}")

def t_fixed():
    P = J("c64")
    lab, a, b = lab_of(P)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    sp0, vp0 = signer_places(P, r, a.head), verifier_places(P, r, a.head)
    r.new_epoch(dict(r.epochs[-1]), {c.seat: (c.bpk, c.bpop) for c in lab.checkers})
    check("fixed.same_table_next_epoch", (sp0, vp0) == (signer_places(P, r, a.head), verifier_places(P, r, a.head)))
    lab, a, b = lab_of(P, seed=11)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    sp = signer_places(P, r, a.head)
    for s in sp[:P.m - P.n]:
        lab.net.checkers[s].behavior = "silent"
    c = a.pay(out(b))
    check("fixed.pays_at_skip_limit_42", getattr(a, "accept_error", None) is None and len(c.sigs) >= 86,
          f"sigs {len(c.sigs)}")
    for s in sp[:P.m - P.n]:
        lab.net.checkers[s].behavior = "honest"
    r.slot_wait(a.head["round"] + 1)
    sp = signer_places(P, r, a.head)
    quiet = sp[:P.m - P.n + 1]
    for s in quiet:
        lab.net.checkers[s].behavior = "silent"
    h0 = dict(a.head)
    w1 = refuses(lambda: a.pay(out(b)))
    w2 = refuses(lambda: a.pay(out(b)))
    check("fixed.stall_past_skip_limit_43", w1 is not None and w2 is not None and a.head == h0 and
          signer_places(P, r, a.head) == sp, f"{w1} | {w2}")
    for s in quiet:
        lab.net.checkers[s].behavior = "honest"
    c = a.pay(out(b))
    check("fixed.pays_on_same_table_after", getattr(a, "accept_error", None) is None and
          set(c.sigs) <= set(sp), f"sigs {len(c.sigs)}")

def t_distinct():
    P = J("c64", distinct_nodes=True)
    lab, a, b = lab_of(P, seed=5)
    a.pay(out(b))
    c = a.pay(out(b))
    r, h = lab.roster, c.spent_head()
    seats = signer_places(P, r, h) + verifier_places(P, r, h)
    e = h["epoch"]
    keys = {(node_key(r, e, s) or "").lower() for s in seats}
    check("distinct.one_key_a_seat", len(seats) == 128 + 64 and len(keys) == len(seats)
          and getattr(a, "accept_error", None) is None, f"{len(seats)} seats, {len(keys)} keys")

def t_double_spend():
    P = J("c32")
    lab, a, b = lab_of(P, seed=12)
    c = lab.open_account("c", 0)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    for s in signer_places(P, r, a.head) + verifier_places(P, r, a.head):
        lab.net.checkers[s].behavior = "rotten"
    x = a.collect(a.build(out(b), [], epoch=r.current()))
    a.acceptance(x)
    y = a.collect(a.build(out(c, 2_000_000), [], epoch=r.current()))
    a.acceptance(y)
    b.pay([], [lab.credit(x, 0)])
    why = refuses(lambda: c.pay([], [lab.credit(y, 0)]))
    conf = r.__dict__.get("seed_conflicts", {}).get((a.head["account"], a.head["index"]), {})
    named = set(conf.get("named", []))
    both = (set(x.sigs) & set(y.sigs)) | (set(x.accept or {}) & set(y.accept or {}))
    burned = lab.burn_seed_conflicts()
    check("double_spend.second_credit_refused_at_fold", why is not None and "double spend" in str(why), why)
    check("double_spend.overlap_named_and_burned", named and named == both and len(set(x.sigs) & set(y.sigs)) >= 44
          and all(s in r.tombstoned for s in named) and len(burned) == 1,
          f"named {len(named)}; signed both {len(set(x.sigs) & set(y.sigs))} (at least 44)")
    lab2, a2, b2 = lab_of(P, seed=13)
    c2 = lab2.open_account("c", 0)
    a2.pay(out(b2))
    a2.collect(a2.build(out(b2), [], epoch=lab2.roster.current()))
    why2 = refuses(lambda: a2.collect(a2.build(out(c2, 2_000_000), [], epoch=lab2.roster.current())))
    check("double_spend.honest_table_refuses_second_body", why2 is not None, why2)

def main():
    for t in (t_juries, t_overlap, t_pays, t_unknown, t_fixed, t_distinct, t_double_spend):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
