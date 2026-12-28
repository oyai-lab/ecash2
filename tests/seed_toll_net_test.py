import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, Refused, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_toll_net_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(f):
    try:
        f()
        return False
    except (Refused, ValueError):
        return True

def units(P, roster, e):
    nodes = getattr(P, "distinct_nodes", False)
    return {(misstally.node_key(roster, e, s) if nodes else s) for s in roster.epochs[e]} - {None}

check("params.off_by_default", Params().toll_net is False and Params().toll_fund_share == 0.1)
check("params.fund_share_out_of_range_refused", refused(lambda: Params(toll_net=True, toll_fund_share=1.5)))
check("off.no_netting_with_the_switch_off",
      refused(lambda: Lab(Params(**seed_preset("c32")), seats=40, seed=1).toll_net_epoch(0, [])))

P = Params(**seed_preset("c32", miss_tally=True, toll_net=True))
lab = Lab(P, seats=160, seed=43)
payer, payee = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
bodies = [payer.pay([{"payee": payee.account, "amount": amt}]).body for amt in (1_000_000, 2_345_678, 777_777, 3_000_000)]
heads = []
for i in range(6):
    w = lab.open_account(f"s{i}", 2_000_000)
    lab.roster.slot_wait(w.head["round"] + 1)
    heads.append(w.head)
e = lab.roster.current()
seats = sorted(c.seat for c in lab.checkers)
cnt = {s: sum(1 for h in heads if misstally.jury_of(P, lab.roster, h, s) is not None) for s in seats}
quiet = sorted(seats, key=lambda s: (-cnt[s], s))[:1]
lab.set_behavior(quiet, "silent")
for h in heads:
    lab.tally_send(h)
lab.set_behavior(quiet, "honest")
lab.tally_close(e)
pen = misstally.penalized(P, lab.roster, e)
fees = sum(b["fee"] for b in bodies)
t = time.perf_counter()
r = lab.toll_net_epoch(e, bodies)
tn = time.perf_counter() - t
sh = r["shares"]
good = units(P, lab.roster, e) - pen
check("clear.total_is_the_epochs_tolls_summed", r["total"] == fees and fees > 0, f"{r['total']} of {fees}")
check("clear.fund_and_shares_add_to_the_total", r["fund"] + sum(sh.values()) == r["total"] and
      r["fund"] >= int(r["total"] * P.toll_fund_share), f"fund {r['fund']}, {len(sh)} shares of {set(sh.values())}")
check("clear.one_equal_figure_per_node_in_good_standing", set(sh) == good and len(set(sh.values())) == 1, len(sh))
check("clear.a_node_with_two_proven_misses_gets_none", pen and not (set(sh) & pen), sorted(pen))
check("clear.second_netting_of_the_epoch_refused", refused(lambda: lab.toll_net_epoch(e, bodies)))
lab.roster.__dict__["toll_netted"].pop(e)
check("clear.a_body_given_twice_refused", refused(lambda: lab.toll_net_epoch(e, bodies + bodies[:1])))
check("clear.no_epoch_refused", refused(lambda: lab.toll_net_epoch(e + 5, bodies)))
P0 = Params(**seed_preset("c32", miss_tally=True, toll_net=True, toll_fund_share=0.0))
lab.P = P0
r0 = lab.toll_net_epoch(e, bodies)
lab.P = P
check("clear.share_zero_all_to_the_nodes_but_the_remainder", r0["fund"] < len(r0["shares"]) and
      r0["fund"] + sum(r0["shares"].values()) == fees, r0["fund"])

kw = dict(hidden_amounts=True, profile="coin", call_timeout=120.0)
PH = Params(**kw, hidden_toll=True, hidden_toll_agg=True, toll_net=True)
labh = Lab(PH, seats=120, seed=31, stake=10 ** 12)
a, b = labh.open_account("a", 50_000_000), labh.open_account("b", 0)
eh = labh.roster.current()
hb = [a.pay([{"payee": b.account, "amount": amt}]).body for amt in (2_500_000, 1_234_567)]
tot, left = labh.toll_total(eh, hb)
rh = labh.toll_net_epoch(eh, hb)
check("hidden.total_is_the_committees_opened_total", rh["total"] == tot and tot > 0 and rh["left_out"] == left == [],
      f"{rh['total']} = {tot}")
check("hidden.fund_and_shares_add_to_the_total", rh["fund"] + sum(rh["shares"].values()) == tot and
      len(set(rh["shares"].values())) == 1, f"fund {rh['fund']}, {len(rh['shares'])} shares")
check("hidden.bodies_carry_no_clear_toll", all(x.get("fee") == 0 for x in hb))
PC = Params(**kw, hidden_toll=True, toll_net=True)
labc = Lab(PC, seats=60, seed=5, stake=10 ** 12)
check("hidden.without_hidden_toll_agg_a_body_without_clear_toll_refused",
      refused(lambda: labc.toll_net_epoch(labc.roster.current(), [dict(hb[0], fee=None)])))

from ecash2 import pools
PT_ = Params(**seed_preset("c32", tier_pools=True, distinct_nodes=True, toll_net=True))
labt = Lab(PT_, seats=210, seed=47)
tp = pools.lab_tiers(labt, fit=True)
et = labt.roster.current()
names = [lv.name for lv in tp.levels]
fake, want = [], {}
for i, (t, fee) in enumerate([(names[0], 9_000), (names[0], 1_000), (names[-1], 50_000)]):
    acct = f"acct{i}"
    tp.open_in(acct, t)
    fake.append({"new_head": {"account": acct, "index": 1}, "fee": fee})
    want[t] = want.get(t, 0) + fee
rt = labt.toll_net_epoch(et, fake)
tier_seats = {t: [s for s in labt.roster.epochs[et] if tp.tier_of_seat(labt.roster, et, s) == t] for t in names}
tier_units = {t: {misstally.node_key(labt.roster, et, s) for s in ss} for t, ss in tier_seats.items()}
bt = rt["by_tier"]
check("tiers.each_tier_nets_its_own_payers_tolls", all(bt[t]["total"] == want.get(t, 0) for t in names) and
      rt["total"] == sum(want.values()), {t: bt[t]["total"] for t in names})
check("tiers.a_tiers_tolls_pay_only_that_tiers_nodes", all(set(bt[t]["shares"]) <= tier_units[t] for t in names) and
      all(not bt[t]["shares"] or set(bt[t]["shares"]) == tier_units[t] for t in names),
      {t: (len(bt[t]["shares"]), len(tier_units[t])) for t in names})
check("tiers.fund_and_shares_add_to_the_total", rt["fund"] + sum(rt["shares"].values()) == rt["total"] and
      all(bt[t]["fund"] + sum(bt[t]["shares"].values()) == bt[t]["total"] for t in names), rt["fund"])
mid = [t for t in names if t not in want]
check("tiers.a_tier_with_no_payments_pays_nothing", mid and all(bt[t]["total"] == 0 and
      not any(bt[t]["shares"].values()) for t in mid), (names, mid))

out = {"passed": sum(r["pass"] for r in RES), "total": len(RES), "seconds": round(time.time() - T0, 1),
       "net_s_clear": round(tn, 4), "basis": "MEASURED, one process, 2-core cloud container; off the payment path",
       "checks": RES}
print(json.dumps({k: v for k, v in out.items() if k != "checks"}))
json.dump(out, open(OUT, "w"), indent=1)
sys.exit(0 if all(r["pass"] for r in RES) else 1)
