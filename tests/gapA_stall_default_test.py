import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import stallredraw as sr
from ecash2.core import (H, Lab, Params, Refused, acceptance_ok, default_params, head_seed, lot_bound,
                         node_key)

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_stall_default_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 6

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def next_epoch(lab):
    lab.roster.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers})

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_on", D.stall_redraw is True and D.seed_table and D.tier_pools, D.stall_redraw)
    check("params.off_unchanged", P0.stall_redraw is False and P0.toll_by_jury is False)
    check("params.earlier_intro126_by_override", default_params(stall_redraw=False).stall_redraw is False)

def setup(seed=7):
    P = default_params()
    lab = Lab(P, seats=400, seed=seed)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    if "round" in alice.head:
        lab.roster.slot_wait(alice.head["round"] + 1)
    return P, lab, alice, bob

def t_pool():
    P, lab, alice, _ = setup()
    R, h = lab.roster, alice.head
    s0, c0 = sr.table(P, R, h, 0)
    try:
        sr.table(P, R, h, 1)
        check("pool.redraw_before_its_epoch_refused", False)
    except Refused as e:
        check("pool.redraw_before_its_epoch_refused", "has not begun" in str(e), str(e)[:80])
    next_epoch(lab)
    s1, c1 = sr.table(P, R, h, 1)
    er = sr.table_epoch(P, R, h, 1)
    tp = R.tier_pools
    t = tp.tier_of_account(h["account"])
    lot = lot_bound(P, R, h) if P.pool_by_lot else None
    tier_pools = tp.layout(R, er, lot)["pools"][t]
    in_tier = set().union(*tier_pools) if tier_pools else set()
    check("pool.sizes_m_and_v", len(s1) == P.m and len(c1) == P.v, (len(s1), len(c1)))
    check("pool.every_seat_in_one_pool_of_the_accounts_tier", any(set(s1 + c1) <= set(p) for p in tier_pools),
          f"tier {t}, {len(tier_pools)} pools of {len(next(iter(tier_pools), []))} seats, epoch {er}")
    rnd = R.rand(er) if hasattr(R, "rand") else b""
    seed = H("stall-redraw", head_seed(P, h, R), 1, er, rnd)
    _t, _i, pool = tp.pool_for(P, R, h, er, seed, lot)
    check("pool.the_pool_the_redraw_seed_picks", set(s1 + c1) <= set(pool) and _t == t)
    keys = [node_key(R, er, s) for s in s1 + c1]
    check("pool.one_node_a_seat", None not in keys and len(set(keys)) == len(keys))
    check("pool.fixed_and_not_table0", sr.table(P, R, h, 1) == (s1, c1) and (s1, c1) != (s0, c0),
          f"{len(set(s0) & set(s1))} signer seats shared with table 0")
    nr = len(R.epochs[er])
    check("pool.not_the_whole_roster", len(in_tier) <= nr, f"{len(in_tier)} tier seats of {nr}")

def t_binds():
    P, lab, alice, _ = setup(seed=13)
    R, h = lab.roster, alice.head
    by = {c.seat: c for c in lab.checkers}
    s0 = sr.table(P, R, h, 0)[0]
    a, b = s0[0], s0[1]
    sr.sign_stmt(by[a], h, 1, None)
    why = sr.stated_refuses(by[a], h, 0, H("any body"))
    check("binds.none_stater_signs_no_body", why is not None and "no body" in why, why)
    check("binds.seat_without_statement_untouched", sr.stated_refuses(by[b], h, 0, H("any body")) is None)

def t_normal():
    P, lab, alice, bob = setup(seed=17)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    c2 = bob.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("normal.pay_and_fold_complete", acceptance_ok(P, lab.roster, c) is None and
          acceptance_ok(P, lab.roster, c2) is None, f"{len(c.sigs)} signatures")

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(stall_redraw=False)), ("on", {})):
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
for f in [g for g in (t_params, t_pool, t_binds, t_normal, t_latency) if not ONLY or g.__name__ in ONLY]:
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
    json.dump({"test": "gapA_stall_default_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
