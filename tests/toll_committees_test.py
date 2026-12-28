import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2.core import Lab, Params, Proof, toll_committee, toll_share, toll_rule, Refused
from ecash2 import tollagg as ta, zk, hidden

R = []

def check(name, cond):
    R.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, flush=True)

t0 = time.time()
K = 3
check("off by default: one committee, sums checked one by one",
      Params().toll_committees == 1 and Params().toll_sum_batch is False)
for bad in (dict(toll_committees=0), dict(toll_committees=2.0), dict(toll_sum_batch=1)):
    try:
        Params(**bad)
        check(f"refused: {bad}", False)
    except ValueError:
        check(f"refused: {bad}", True)
kw = dict(hidden_amounts=True, profile="coin", call_timeout=120.0, hidden_toll=True, hidden_toll_agg=True)
P1 = Params(**kw)
P = Params(**kw, toll_committees=K, toll_sum_batch=True)
lab = Lab(P, seats=300, seed=31, stake=10 ** 12)
e = lab.roster.current()
one = toll_committee(P1, lab.roster, e)
coms = [toll_committee(P, lab.roster, e, i) for i in range(K)]
check(f"{K} committees of 32, no seat on two (300-seat roster)",
      all(len(c) == 32 for c in coms) and len(set().union(*map(set, coms))) == 32 * K)
lab.roster.__dict__.pop("_toll_committees", None)
check("committee 0 is the one committee drawn with the switch off (same seeded order)", coms[0] == one == toll_committee(P1, lab.roster, e))
check("a fresh draw gives the same committees (no payer chooses one)",
      [toll_committee(P, lab.roster, e, i) for i in range(K)] == coms)
try:
    toll_committee(P, lab.roster, e, K)
    check("no committee past the count", False)
except Refused:
    check("no committee past the count", True)
check("with the switch off every account is share 0", all(toll_share(P1, f"acct{i}") == 0 for i in range(20)))

names, by_share = [], {}
i = 0
while len(by_share) < 2 and i < 40:
    nm = f"p{i}"
    w = lab.open_account(nm, 30_000_000)
    by_share.setdefault(toll_share(P, w.account), []).append(w)
    i += 1
payee = lab.open_account("payee", 0)
check(f"payers fall in {len(by_share)} shares", len(by_share) >= 2)
payers = [v[0] for v in by_share.values()]
bodies, tolls = [], []
fl, num, den, _ = toll_rule(P, (1, 1))
for w, amt in zip(payers, (2_500_000, 1_234_567)):
    c = w.pay([{"payee": payee.account, "amount": amt}])
    bodies.append(c.body)
    tolls.append(fl - (-num * amt // den))
    vals = [d["c"] if d["kind"] == "credit" else d["amount"] for d in c.body["folds"]]
    check(f"share {toll_share(P, w.account)}: payment certified, its deal to that share's committee checks",
          "toll_deal" in c.body and Proof.check_hidden(P, c.body, vals, lab.roster) is None)
tot, left = lab.toll_total(e, bodies)
check(f"the epoch's total is the committees' totals summed: {tot} = {sum(tolls)}", tot == sum(tolls) and left == [])

loads = {i: sum(1 for b in bodies if toll_share(P, b["new_head"]["account"]) == i) for i in range(K)}
check(f"each committee opens only its share's deals: {loads}", sum(loads.values()) == len(bodies) and max(loads.values()) < len(bodies))

swapped = dict(bodies[1], toll_deal=bodies[0]["toll_deal"])
tot3, left3 = lab.toll_total(e, [bodies[0], swapped])
check(f"a deal not made to its share's committee (another payment's deal) is left out, payer named: {left3}",
      tot3 == tolls[0] and left3 == [(swapped["new_head"]["account"], swapped["new_head"]["index"])])

import dataclasses as _dc
P_strict = lab.P
badb = json.loads(json.dumps(bodies[1]))
raw = bytearray(bytes.fromhex(badb["toll_deal"]["enc"][4]))
raw[3] ^= 0x10
badb["toll_deal"]["enc"][4] = raw.hex()
strict = [lab.toll_total(e, bodies), lab.toll_total(e, [bodies[0], badb]), lab.toll_total(e, [bodies[0], swapped])]
lab.P = _dc.replace(P_strict, toll_open_lazy=True)
lazy = [lab.toll_total(e, bodies), lab.toll_total(e, [bodies[0], badb]), lab.toll_total(e, [bodies[0], swapped])]
lab.P = _dc.replace(P_strict, toll_open_lazy=True, toll_sum_batch=False)
lazy1 = [lab.toll_total(e, bodies), lab.toll_total(e, [bodies[0], badb])]
lab.P = P_strict
check(f"lazy opening: same totals and payers named as strict, honest, one bad share, a swapped deal: {lazy}",
      lazy == strict and strict[1][0] == tolls[0] and len(strict[1][1]) == 1 and lazy1 == strict[:2])

keys = [ta.keygen() for _ in range(32)]
X = [k[1] for k in keys]
deals = []
for f in (11, 22, 33, 44):
    r = zk.rand_scalar()
    C = hidden.pc(zk.pt_bytes(ta.ak.G1Point.multiexp_unchecked([zk.G, zk.H], [zk.sc(f), r])).hex())
    ctxf = bytes([f]) * 32
    deals.append((C, ta.deal(ctxf, f, r, X, 17), ctxf))
good = [(C, d) for C, d, _ in deals]
shares = {j: [ta.open_share(c, d, C, j, keys[j - 1][0]) for C, d, c in deals] for j in range(1, 33)}
sums = {j: ta.member_sum(v) for j, v in shares.items()}
one_by_one = {j: v for j, v in sums.items() if ta.sum_ok(good, j, *v)}
check("all 32 shares open; batched check keeps the same 32 sums as one by one",
      all(all(x is not None for x in v) for v in shares.values()) and ta.sums_ok(good, sums) == one_by_one and len(one_by_one) == 32)
bad = dict(sums)
bad[5] = (bad[5][0] + zk.ONE, bad[5][1])
bad[20] = (bad[20][0], bad[20][1] + zk.ONE)
kept = ta.sums_ok(good, bad)
check("two wrong sums are found and dropped, the other 30 kept", sorted(set(bad) - set(kept)) == [5, 20] and len(kept) == 30)
check("the kept sums open the total 110", ta.total(good, kept, 17) == 110)
tb = time.perf_counter()
for _ in range(5):
    ta.sums_ok(good, sums)
tb = (time.perf_counter() - tb) / 5
ts = time.perf_counter()
for _ in range(5):
    {j: v for j, v in sums.items() if ta.sum_ok(good, j, *v)}
ts = (time.perf_counter() - ts) / 5
print(f"sum check, 32 sums over 4 deals: batched {tb * 1e3:.2f} ms, one by one {ts * 1e3:.2f} ms (MEASURED, one run)")
out = {"passed": sum(R), "total": len(R), "seconds": round(time.time() - t0, 1),
       "sum_check_ms": {"batched": round(tb * 1e3, 2), "one_by_one": round(ts * 1e3, 2), "sums": 32, "deals": 4},
       "basis": "MEASURED, 2-core lab"}
print(json.dumps(out))
json.dump(out, open("results/seed/toll_committees_test.json", "w"), indent=1)
sys.exit(0 if all(R) else 1)
