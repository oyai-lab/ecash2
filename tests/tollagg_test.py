import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2 import hidden as hd, tollagg as ta, zk
sys.path.insert(0, os.path.dirname(__file__))
from hidden_test import Party, genesis, Z

N, T = 32, 17
RULE = (10, 20, 10_000, 30)
R = []

def check(name, cond):
    R.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, flush=True)

keys = [ta.keygen() for _ in range(N)]
X = [k[1] for k in keys]

alice, bob = Party("alice"), Party("bob")
b0, p0, bal, fc, _ = hd.make_payment(hd.COIN, genesis(alice), Z, Z, [], [("wire-1", 9_000_000)], [])
head, tolls, deals, bodies = b0["new_head"], [], [], []
t_deal = 0.0
for i, amt in enumerate((2_500_000, 1_234_567, 777_777)):
    fee = RULE[0] - (-RULE[1] * amt // RULE[2]) + i * 3
    t0 = time.perf_counter()
    body, pr, nbal, nfc, _ = hd.make_payment(hd.COIN, head, bal, fc, [], [], [(bob.vk, bob.acct, amt)],
                                             toll_rule=RULE, fee=fee, toll_deal=(X, T))
    t_deal = time.perf_counter() - t0
    check(f"private payment {i + 1} with its toll deal holds", hd.check(body, pr, toll_rule=RULE, toll_deal=(N, T)) is None)
    C = hd.pc(body["fee_c"])
    deals.append((C, body["toll_deal"], ta.ctx_of(body["new_head"]["account"], body["new_head"]["index"], body["fee_c"])))
    tolls.append(fee)
    bodies.append((body, pr))
    head, bal, fc = body["new_head"], nbal, nfc
body, pr = bodies[0]
check("the deal field without the deal rule is refused", hd.check(body, pr, toll_rule=RULE) is not None)
check("the deal rule without the hidden toll is refused", hd.check(body, pr, toll_deal=(N, T)) is not None)
nodeal = dict(body)
del nodeal["toll_deal"]
check("the deal rule and no deal: refused", hd.check(nodeal, pr, toll_rule=RULE, toll_deal=(N, T)) is not None)
swapped = dict(body, toll_deal=bodies[1][0]["toll_deal"])
check("another payment's deal swapped in: the proofs no longer hold", hd.check(swapped, pr, toll_rule=RULE, toll_deal=(N, T)) is not None)
check("a deal for a committee of another size is refused", hd.check(body, pr, toll_rule=RULE, toll_deal=(N + 1, T)) is not None)
try:
    hd.make_payment(hd.COIN, head, bal, fc, [], [], [(bob.vk, bob.acct, 1000)], toll_deal=(X, T))
    check("a deal without the hidden toll cannot be made", False)
except zk.ZkError:
    check("a deal without the hidden toll cannot be made", True)

shares = {j: [] for j in range(1, N + 1)}
ok = True
t0 = time.perf_counter()
for C, d, ctx in deals:
    for j in range(1, N + 1):
        sh = ta.open_share(ctx, d, C, j, keys[j - 1][0])
        ok &= sh is not None
        shares[j].append(sh)
t_open = (time.perf_counter() - t0) / (len(deals) * N)
check("every honest share opens and matches the commitments", ok)

pub = [(C, d) for C, d, _ in deals]
sums = {j: ta.member_sum(shares[j]) for j in shares}
check("every member's published sum checks against the summed commitments", all(ta.sum_ok(pub, j, *sums[j]) for j in sums))
tot = ta.total(pub, {j: sums[j] for j in range(5, 5 + T)}, T)
check(f"t members open the epoch's total toll only: {tot} = {sum(tolls)}", tot == sum(tolls))
tot2 = ta.total(pub, {j: sums[j] for j in range(N - T + 1, N + 1)}, T)
check("any other t members open the same total", tot2 == sum(tolls))
check("fewer than t members open nothing", ta.total(pub, {j: sums[j] for j in range(1, T)}, T) is None)

F, S = sums[3]
bad = (F + zk.ONE, S)
check("a member's wrong sum is caught by anyone", not ta.sum_ok(pub, 3, *bad))
mixed = {j: sums[j] for j in range(1, T + 1)}
mixed[3] = bad
check("a wrong sum let through opens no total (the summed fee_c refuses it)", ta.total(pub, mixed, T) is None)

f_pts = [(j, shares[j][0][0]) for j in range(1, T)]
anyv = zk.sc(123456)

def interp0(pts, extra):
    allp = pts + [extra]
    acc = zk.ZERO
    for j, f in allp:
        num, den = 1, 1
        for m, _ in allp:
            if m != j:
                num, den = num * (m % ta.Q) % ta.Q, den * ((m - j) % ta.Q) % ta.Q
        acc = acc + f * ta._sc(num * pow(den, -1, ta.Q))
    return acc

check("t-1 shares are consistent with any toll (here 123456): a point at 0 can be chosen freely",
      interp0(f_pts, (0, anyv)).to_le_bytes() == anyv.to_le_bytes())

C, d, ctx = deals[1]
d_bad = json.loads(json.dumps(d))
raw = bytearray(bytes.fromhex(d_bad["enc"][6]))
raw[0] ^= 1
d_bad["enc"][6] = raw.hex()
check("member 7 finds its bad share", ta.open_share(ctx, d_bad, C, 7, keys[6][0]) is None)
comp = ta.complain(ctx, d_bad, 7, keys[6][0])
check("member 7's complaint holds for anyone", ta.complaint_holds(ctx, d_bad, C, X[6], comp))
check("a complaint against a good share fails", not ta.complaint_holds(ctx, d, C, X[6], ta.complain(ctx, d, 7, keys[6][0])))
forged = dict(comp, K=zk.pt_bytes(zk.G * zk.rand_scalar()).hex())
check("a complaint with a made-up key fails", not ta.complaint_holds(ctx, d_bad, C, X[6], forged))
other = ta.complain(ctx, d_bad, 7, keys[7][0])
check("a complaint by another member's key fails", not ta.complaint_holds(ctx, d_bad, C, X[6], other))
check("a complaint on another payment's context fails", not ta.complaint_holds(b"x" * 32, d_bad, C, X[6], comp))

d2 = dict(d, C=d["C"][:-1])
check("a deal with too few commitments is refused", not ta.well_formed(d2, N, T))
d3 = dict(d, E="00" * 48)
check("a deal with a point off the curve is refused", not ta.well_formed(d3, N, T))
d4 = dict(d, enc=d["enc"][:-1])
check("a deal with a share missing is refused", not ta.well_formed(d4, N, T))
check("a deal with an extra field is refused", not ta.well_formed(dict(d, x=1), N, T))

C5, r5 = zk.commit(999)
d5 = ta.deal(ctx, 1000, r5, X, T)
check("a deal of another toll than fee_c: every member's share fails", all(
    ta.open_share(ctx, d5, C5, j, keys[j - 1][0]) is None for j in range(1, N + 1)))

out = {"passed": sum(R), "of": len(R), "n": N, "t": T, "deal_bytes": ta.deal_bytes(d),
       "make_with_deal_s": round(t_deal, 4), "open_share_s": round(t_open, 5),
       "basis": "MEASURED, one process, 2-core cloud container, module only"}
print(json.dumps(out))
os.makedirs("results/seed", exist_ok=True)
json.dump(out, open("results/seed/tollagg_test.json", "w"), indent=1)
sys.exit(0 if all(R) else 1)
