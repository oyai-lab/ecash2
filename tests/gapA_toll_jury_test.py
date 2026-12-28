import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, acceptance_ok, default_params, node_key, valid_approvers,
                         valid_signers)

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_toll_jury_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 6

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_on_with_toll_net", D.toll_by_jury is True and D.toll_net and D.tier_pools)
    check("params.off_unchanged", P0.toll_by_jury is False)
    check("params.earlier_intro126_by_override", default_params(toll_by_jury=False).toll_by_jury is False)
    check("params.without_toll_net_builds_off", default_params(toll_net=False).toll_by_jury is False)

def run(**kw):
    P = default_params(**kw)
    lab = Lab(P, seats=400, seed=23)
    alice, bob = lab.open_account("alice", 50_000_000), lab.open_account("bob", 0)
    certs = [alice.pay([{"payee": bob.account, "amount": a}]) for a in (1_000_000, 2_000_000)]
    for c in certs:
        bob.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    late = alice.pay([{"payee": bob.account, "amount": 500_000}])
    return P, lab, certs, late

def t_split():
    P, lab, certs, late = run()
    R = lab.roster
    e = R.current()
    try:
        lab.toll_net_epoch(e, [c.body for c in certs] + [late.body])
        check("unfolded.refused", False)
    except Refused as x:
        check("unfolded.refused", "no folded certificate" in str(x), str(x)[:100])
    R.__dict__.get("toll_netted", {}).pop(e, None)
    jur = lab.toll_juries([c.body for c in certs])
    want = {(c.body["new_head"]["account"], c.body["new_head"]["index"]):
            set(valid_signers(P, R, c)) | set(valid_approvers(P, R, c)) for c in certs}
    check("juries.signers_and_approvers_of_the_recorded_certificate", jur == want and
          all(len(v) >= P.n + P.u for v in jur.values()), [len(v) for v in jur.values()])
    res = lab.toll_net_epoch(e, [c.body for c in certs])
    units = lambda ss: {node_key(R, e, s) if P.distinct_nodes else s for s in ss}
    paid, inj = set(res["shares"]), units(set().union(*jur.values()))
    outside = units(set(R.epochs[e])) - inj
    check("split.only_jury_seats_paid", paid and paid <= inj, f"{len(paid)} paid of {len(inj)} on juries")
    check("split.seats_outside_the_juries_get_nothing", outside and not (paid & outside), f"{len(outside)} outside")
    tp = R.tier_pools
    t = tp.tier_of_account(certs[0].body["old_head"]["account"])
    pools = tp.layout(R, e)["pools"][t]
    check("split.all_in_the_accounts_tier", all(any(s in p for p in pools) for s in set().union(*jur.values())), t)
    tot = sum(c.body["fee"] for c in certs)
    check("split.total_and_fund_add_up", res["total"] == tot and res["fund"] + sum(res["shares"].values()) == tot,
          (res["total"], res["fund"], sum(res["shares"].values())))
    TIMES["split"] = {"paid_units": len(paid), "jury_units": len(inj), "outside_units": len(outside), "total": tot}

def t_earlier():
    P, lab, certs, _ = run(toll_by_jury=False)
    R = lab.roster
    e = R.current()
    res = lab.toll_net_epoch(e, [c.body for c in certs])
    inj = {node_key(R, e, s) for c in certs for s in set(valid_signers(P, R, c)) | set(valid_approvers(P, R, c))}
    check("earlier.even_split_pays_seats_outside_the_juries", set(res["shares"]) - inj,
          f"{len(set(res['shares']) - inj)} paid outside the juries")

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(toll_by_jury=False)), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=51)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = {"off": [], "on": []}, {"off": [], "on": []}
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_split, t_earlier, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
if not ONLY:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"test": "gapA_toll_jury_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
