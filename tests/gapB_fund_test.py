import copy, json, os, statistics, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import fund
from ecash2.core import Lab, Params, Refused, default_params, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "gapB_fund_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(f):
    try:
        f()
        return False
    except (Refused, ValueError):
        return True

D = default_params()
check("params.on_in_intro126", D.withdrawal_fund is True and D.fund_seed == 10 ** 12 and D.toll_net is True,
      (D.withdrawal_fund, D.fund_seed, D.toll_net))
check("params.off_in_Params", Params().withdrawal_fund is False and Params().fund_seed == 0)
check("params.off_in_intro126_when_asked", Params(**seed_preset("intro126", withdrawal_fund=False)).withdrawal_fund
      is False)
check("params.bad_seed_refused", refused(lambda: Params(withdrawal_fund=True, fund_seed=-1)) and
      refused(lambda: Params(withdrawal_fund=True, fund_seed=1.5)))

f = fund.WithdrawalFund(1000)
check("fund.seeded", f.balance == 1000 and len(f.record) == 1 and f.record[0]["kind"] == "seed")
f.credit(0, 250)
check("fund.credit", f.balance == 1250)
check("fund.credit_once_an_epoch", refused(lambda: f.credit(0, 1)) and f.balance == 1250)
r = f.draw("w1", 500, 800)
check("fund.covered_withdrawal_draws_nothing", r == {"from_reserve": 500, "from_fund": 0, "unpaid": 0, "line": None}
      and len(f.record) == 2, r)
check("fund.covered_withdrawal_may_come_again", f.draw("w1", 10, 10)["from_fund"] == 0)
r = f.draw("w2", 900, 600)
check("fund.draws_the_shortfall_only", r["from_reserve"] == 600 and r["from_fund"] == 300 and r["unpaid"] == 0
      and f.balance == 950, r)
check("fund.each_withdrawal_drawn_once", refused(lambda: f.draw("w2", 900, 600)) and f.balance == 950)
r = f.draw("w3", 2000, 0)
check("fund.short_fund_pays_what_it_holds", r["from_fund"] == 950 and r["unpaid"] == 1050 and f.balance == 0, r)
r = f.draw("w4", 5, 0)
check("fund.empty_fund_records_unpaid", r["from_fund"] == 0 and r["unpaid"] == 5 and f.balance == 0, r)
f.credit(1, 40)
check("fund.never_below_zero", min(x["balance"] for x in f.record) >= 0 and f.balance == 40)
check("fund.bad_inputs_refused", refused(lambda: f.draw("w5", -1, 0)) and refused(lambda: f.draw("", 1, 0)) and
      refused(lambda: f.credit(2, -3)) and refused(lambda: f.draw("w6", 1.5, 0)))

rec = f.record
check("check.record_holds", fund.check(rec, 1000) is None, fund.check(rec, 1000))
check("check.head_is_last_link", f.head() == fund.link(bytes.fromhex(rec[-1]["prev"]), rec[-1]))
check("check.wrong_seed", fund.check(rec, 999) is not None)

def tampered(i, k, v):
    t = copy.deepcopy(rec)
    t[i][k] = v
    return fund.check(t, 1000)

cases = {
    "seed_amount": tampered(0, "amount", 2000),
    "credit_amount": tampered(1, "amount", 251),
    "credit_balance": tampered(1, "balance", 1),
    "draw_over_shortfall": tampered(2, "amount", 301),
    "draw_held_changed": tampered(2, "held", 900),
    "unpaid_hidden": tampered(3, "unpaid", 0),
    "link_broken": tampered(4, "prev", "00" * 32),
}
check("check.every_tampering_caught", all(v is not None for v in cases.values()), cases)
t = copy.deepcopy(rec)
del t[2]
check("check.dropped_line_caught", fund.check(t, 1000) is not None)
t = copy.deepcopy(rec) + [copy.deepcopy(rec[1])]
check("check.repeated_credit_caught", fund.check(t, 1000) is not None)
g = fund.WithdrawalFund(10)
g.credit(0, 0)
g.record.append(dict(kind="draw", ref="x", owed=5, held=5, amount=0, unpaid=0, prev=fund.link(
    bytes.fromhex(g.record[-1]["prev"]), g.record[-1]).hex(), balance=10))
check("check.draw_on_covered_withdrawal_caught", fund.check(g.record, 10) is not None, fund.check(g.record, 10))

check("lab.off_refused", refused(lambda: Lab(Params(**seed_preset("c32", toll_net=True)), seats=40, seed=1).fund))
P = Params(**seed_preset("c32", toll_net=True, withdrawal_fund=True, fund_seed=5_000_000))
lab = Lab(P, seats=160, seed=43)
payer, payee = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
bodies = [payer.pay([{"payee": payee.account, "amount": a}]).body for a in (1_000_000, 2_345_678, 3_000_000)]
e = lab.roster.current()
check("lab.credit_needs_netting_first", refused(lambda: lab.fund_credit(e)))
net = lab.toll_net_epoch(e, bodies)
line = lab.fund_credit(e)
check("lab.credit_is_the_netted_fund_part", line["amount"] == net["fund"] and lab.fund.balance == 5_000_000 + net["fund"]
      and net["fund"] > 0, (net["fund"], line))
check("lab.credit_once", refused(lambda: lab.fund_credit(e)))
b0 = lab.fund.balance
r = lab.withdraw("payee-out-1", 4_000_000, 1_000_000)
check("lab.withdraw_draws_shortfall", r["from_fund"] == 3_000_000 and lab.fund.balance == b0 - 3_000_000, r)
check("lab.withdraw_twice_refused", refused(lambda: lab.withdraw("payee-out-1", 1, 0)))
check("lab.record_rechecks", fund.check(lab.fund.record, P.fund_seed) is None)
check("lab.payments_unchanged", all("fund" not in b for b in bodies))

arms = {}
for on in (False, True):
    Q = Params(**seed_preset("c32", toll_net=True, withdrawal_fund=on, fund_seed=5_000_000 if on else 0))
    L = Lab(Q, seats=160, seed=43)
    a, b = L.open_account("a", 50_000_000), L.open_account("b", 0)
    arms[on] = (L, a, b)
ts = {False: [], True: []}
N = int(os.environ.get("GAPB_FUND_N", "8"))
for i in range(N):
    for on in ((False, True) if i % 2 == 0 else (True, False)):
        L, a, b = arms[on]
        t = time.perf_counter()
        a.pay([{"payee": b.account, "amount": 1_000 + i}])
        ts[on].append(time.perf_counter() - t)
ratio = statistics.median(ts[True]) / statistics.median(ts[False])
check("timing.pay_within_10_percent", ratio <= 1.10, f"on over off {ratio:.3f} ({N} an arm, interleaved, medians "
      f"{statistics.median(ts[True]) * 1e3:.1f} against {statistics.median(ts[False]) * 1e3:.1f} ms)")
h = fund.WithdrawalFund(10 ** 12)
t = time.perf_counter()
for k in range(10_000):
    h.credit(k, 1000)
    h.draw(f"w{k}", 2000, 1500)
step = (time.perf_counter() - t) / 20_000
t = time.perf_counter()
ok = fund.check(h.record, 10 ** 12) is None
chk = time.perf_counter() - t
check("timing.fund_steps", ok, f"one credit or draw {step * 1e6:.1f} us; recheck of 20,001 lines {chk * 1e3:.0f} ms")

n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS in {time.time() - T0:.1f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "gapB_fund_test", "pass": n_ok == len(RES), "checks": RES, "pay_ratio_on_over_off": ratio,
           "basis": "MEASURED, this machine"}, open(OUT, "w"), indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
