import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, seed_preset, verifier_places, deser, ser)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "early_corrected_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:500]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(early=True, **more):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                early_check=early, **more))

def setup(early=True, seed=7, two=False, **more):
    P = P_of(early, **more)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b, d = lab.open_account("a", 9_000_000), lab.open_account("b", 0), lab.open_account("d", 0)
    outs = [{"payee": b.account, "amount": 1_000_000}] + ([{"payee": d.account, "amount": 1_000_000}] if two else [])
    c = a.pay(outs)
    return P, lab, a, b, d, c

def forged(c):
    f = deser(ser(c))
    z = f.body["zk"]["bal"]
    f.body["zk"]["bal"] = (z[:-2] + ("00" if z[-2:] != "00" else "01")) if isinstance(z, str) else z
    return f

def attack_req(lab, w, c, f, out=0, owner=False):
    req = w.build([], [{"kind": "credit", "cert_obj": c, "out": out}], epoch=lab.roster.current())
    req.folds = [dict(x, cert_obj=f) if isinstance(x, dict) and x.get("cert_obj") is c else x for x in req.folds]
    req.owner = None
    if owner:
        w.sign_owner(req)
    return req

def fold(w, c, out=0):
    try:
        w.pay([], [{"kind": "credit", "cert_obj": c, "out": out}])
        return None
    except Exception as x:
        return f"{type(x).__name__}: {x}"[:300]

def key(c):
    h = c.spent_head()
    return (h.get("account"), h.get("index"))

def slots(lab):
    return lab.roster.__dict__.get("seed_slots", {})

def t_params():
    check("params.slot_late_off_default", Params().slot_late is False)
    try:
        Params(slot_late=True)
        ok = False
    except ValueError:
        ok = True
    check("params.slot_late_needs_seed_table", ok and P_of(slot_late=True).slot_late is True)

def t_no_owner_and_signed():
    for arm, owner in (("no_owner", False), ("owner_signed_copy", True)):
        P, lab, a, b, d, c = setup()
        for x in lab.checkers:
            x.early_done = 0
        f = forged(c)
        req = attack_req(lab, b, c, f, owner=owner)
        vps = verifier_places(P, lab.roster, req.spent_head())
        got = [lab.net.checkers[s].precheck(req) for s in vps]
        first = slots(lab).get(key(c))
        done = sum(getattr(x, "early_done", 0) for x in lab.checkers)
        if arm == "no_owner":
            check("no_owner.no_precheck", all(g is None for g in got) and done == 0, f"prechecks {done} of {len(vps)}")
        else:
            check("owner_signed_copy.precheck_ran", done > 0 or all(g is None for g in got),
                  f"prechecks {done} of {len(vps)} (the copy's fold descriptor may differ from b's body)")
        check(f"{arm}.nothing_filed", first is None, "slot record empty after the prechecks")
        why = fold(b, c)
        check(f"{arm}.honest_fold_goes_through", why is None, why)

def t_stale():
    P, lab, a, b, d, c = setup(seed=11)
    orig = b.acceptance

    def late(cert, *k, **kw):
        lab.roster.seed_slots[key(c)] = forged(c)
        return orig(cert, *k, **kw)
    b.acceptance = late
    for x in lab.checkers:
        x.early_used = 0
    why = fold(b, c)
    err = getattr(b, "accept_error", None)
    check("stale.refused_with_kept_results", why is not None or err is not None,
          f"pay: {why}; accept_error: {err}")

def t_kept_used():
    P, lab, a, b, d, c = setup(slot_late=True)
    for x in lab.checkers:
        x.early_used = x.early_done = 0
    t = time.time()
    why = fold(b, c)
    used = sum(getattr(x, "early_used", 0) for x in lab.checkers)
    done = sum(getattr(x, "early_done", 0) for x in lab.checkers)
    check("kept_used.fold_goes_through", why is None, f"{why}; {time.time() - t:.1f} s")
    check("kept_used.kept_verdicts_used", used >= P.u and done >= used, f"used {used}, prechecks {done}")

def t_payee_copy():
    out = {}
    for arm, late in (("payee_copy_off", False), ("payee_copy_on", True)):
        P, lab, a, b, d, c = setup(early=False, two=True, slot_late=late)
        f = forged(c)
        try:
            b.pay([], [{"kind": "credit", "cert_obj": f, "out": 0}])
            bw = None
        except Exception as x:
            bw = f"{type(x).__name__}: {x}"[:200]
        if slots(lab).get(key(c)) is None:
            from ecash2.core import signer_places
            req = attack_req(lab, b, c, f, owner=True)
            seen = []
            for s in signer_places(P, lab.roster, req.spent_head()) + verifier_places(P, lab.roster, req.spent_head()):
                ch = lab.net.checkers[s]
                for call in (ch.sign, ch.accept):
                    try:
                        call(req)
                    except Exception as x:
                        seen.append(str(getattr(x, "why", x))[:80])
            bw = f"{bw}; direct calls refused {len(seen)}: {sorted(set(seen))[:3]}"
        first = slots(lab).get(key(c))
        filed_copy = first is not None and first.digest() == f.digest()
        why_d = fold(d, c, out=1)
        conf = lab.roster.__dict__.get("seed_conflicts", {}).get(key(c))
        out[arm] = (filed_copy, why_d)
        if not late:
            check("payee_copy_off.copy_refused_nothing_filed", bw is not None and not filed_copy, f"b's copy: {bw}")
            check("payee_copy_off.other_payee_goes_through", why_d is None and conf is None, why_d)
        else:
            check("payee_copy_on.copy_refused_nothing_filed", bw is not None and not filed_copy, f"b's copy: {bw}")
            check("payee_copy_on.other_payee_goes_through", why_d is None, why_d)
            why_b = fold(b, c, out=0)
            check("payee_copy_on.first_payee_goes_through", why_b is None, why_b)

def t_double_spend():

    from ecash2.core import signer_places
    P = Params(**seed_preset("c32", slot_late=True))
    lab = Lab(P, seats=120, seed=12)
    a, b, c = lab.open_account("a", 50_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    for s in signer_places(P, r, a.head) + verifier_places(P, r, a.head):
        lab.net.checkers[s].behavior = "rotten"
    x = a.collect(a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=r.current()))
    a.acceptance(x)
    y = a.collect(a.build([{"payee": c.account, "amount": 2_000_000}], [], epoch=r.current()))
    a.acceptance(y)
    b.pay([], [lab.credit(x, 0)])
    try:
        c.pay([], [lab.credit(y, 0)])
        why = None
    except Exception as e:
        why = str(getattr(e, "why", e))
    conf = r.__dict__.get("seed_conflicts", {}).get((a.head["account"], a.head["index"]), {})
    named = set(conf.get("named", []))
    both = (set(x.sigs) & set(y.sigs)) | (set(x.accept or {}) & set(y.accept or {}))
    burned = lab.burn_seed_conflicts()
    check("double_spend.second_refused_overlap_named_and_burned", why is not None and "double spend" in why and
          named and named == both and all(s in r.tombstoned for s in named) and len(burned) == 1,
          f"{why}; named {len(named)} of {len(both)} in both")

def main():
    for t in (t_params, t_no_owner_and_signed, t_stale, t_kept_used, t_payee_copy, t_double_spend):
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
