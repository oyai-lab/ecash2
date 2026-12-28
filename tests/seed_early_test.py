import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, Silent, seed_preset, verifier_places,
                         owner_msg, body_digest, deser, ser)
from seed_sampled_test import corrupt

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_early_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(early=True, **more):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                early_check=early, **more))

def vals_of(cert):
    return [d["c"] if d["kind"] == "credit" else d["amount"] for d in cert.body["folds"]]

def t_params():
    check("params.off_by_default", Params().early_check is False)
    try:
        Params(early_check=True, **seed_preset("c32", hidden_amounts=True, profile="coin"))
        ok = False
    except ValueError:
        ok = True
    check("params.needs_signer_no_proof", ok)
    check("params.on", P_of().early_check is True)

def used(lab):
    return sum(getattr(c, "early_used", 0) for c in lab.checkers), sum(getattr(c, "early_done", 0) for c in lab.checkers)

def t_lab():
    P = P_of()
    lab = Lab(P, seats=120, seed=7, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    R = lab.roster
    req = a.build([{"payee": b.account, "amount": 1}], [], epoch=R.current())
    req.owner = a.owner_sign(owner_msg(body_digest(req.body)))
    ok = all(lab.net.checkers[s].precheck(req) == 0 for s in verifier_places(P, R, req.spent_head()))
    check("lab.precheck_on_the_unsigned_body_whole_proof", ok)
    for c in lab.checkers:
        c.__dict__.pop("early_kept", None)
        c.early_used = c.early_done = 0
    t = time.time()
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    secs = time.time() - t
    vps = [s for s in verifier_places(P, R, c.spent_head()) if s in c.accept]
    check("lab.pays", len(vps) >= P.u and all("prt" not in (v or {}) for v in c.accept.values()
                                              if isinstance(v, dict)), f"{len(vps)} acceptances; pay {secs:.1f} s")
    u, d = used(lab)
    check("lab.checkers_used_their_early_results", u >= P.u and d >= u, f"used {u}, prechecks {d}")
    t = time.time()
    b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("lab.fold_goes_through", True, f"fold {time.time() - t:.1f} s")

def spoiled(P, seed, j=29):
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    good = deser(ser(x))
    good.owner = a.owner_sign(owner_msg(body_digest(good.body)))
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], j)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    for c in lab.checkers:
        c.early_used = c.early_done = 0
    return lab, a, x, good

def refusals(lab, P, cert):
    out = {}
    for s in verifier_places(P, lab.roster, cert.spent_head()):
        try:
            lab.net.checkers[s].accept(cert)
            out[s] = None
        except (Refused, Silent) as e:
            ev = getattr(e, "evidence", None)
            out[s] = (getattr(e, "why", str(e)), isinstance(ev, tuple) and ev[:1] == ("false-proof",))
    return out

def t_catch():
    got = {}
    for arm in ("off", "on"):
        P = P_of(early=(arm == "on"))
        lab, a, x, _ = spoiled(P, 11)
        if arm == "on":
            for s in verifier_places(P, lab.roster, x.spent_head()):
                lab.net.checkers[s].precheck(x)
        cert = a.collect(x, (), False)
        r = refusals(lab, P, cert)
        every = all(r[s] is not None and "proof" in r[s][0] and r[s][1] for s in r)
        got[arm] = sorted(s for s in r if r[s] is not None)
        if arm == "on":
            u, _ = used(lab)
            check("catch.on_every_checker_refuses_with_evidence", every and len(r) == P.v,
                  f"{len(got[arm])} refuse of {len(r)}; early results used {u}")
            check("catch.on_used_early_results", u == len(r), u)
        else:
            check("catch.off_every_checker_refuses_with_evidence", every and len(r) == P.v,
                  f"{len(got[arm])} refuse of {len(r)}")

def t_stale():
    P = P_of()
    lab, a, x, good = spoiled(P, 13)
    for s in verifier_places(P, lab.roster, x.spent_head()):
        lab.net.checkers[s].precheck(good)
    cert = a.collect(x, (), False)
    r = refusals(lab, P, cert)
    want = sorted(r)
    u, _ = used(lab)
    check("stale.other_body_not_used_spoiled_still_refused", sorted(s for s in r if r[s] is not None) == want
          and len(want) == P.v and u == 0, f"{len(want)} refuse; used {u}")
    lab2, a2, x2, good2 = spoiled(P, 17)
    s = verifier_places(P, lab2.roster, good2.spent_head())[0]
    ch = lab2.net.checkers[s]
    ch.precheck(good2)
    other = deser(ser(good2))
    other.folds = [{"kind": "none"}]
    check("stale.other_folds_not_used", ch._early_take(other, 0) is None)

def t_rotten():
    P = P_of()
    lab = Lab(P, seats=120, seed=7, stake=22_000_000, rotten=0.3)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    req = a.build([{"payee": b.account, "amount": 1}], [], epoch=lab.roster.current())
    rot = [s for s in verifier_places(P, lab.roster, req.spent_head()) if lab.net.checkers[s].behavior == "rotten"]
    check("rotten.no_precheck", rot and all(lab.net.checkers[s].precheck(req) is None for s in rot), len(rot))

def main():
    for t in (t_params, t_lab, t_catch, t_stale, t_rotten):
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
