import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Book, Funds, clear, settle
from ecash2.prefund_zk import HiddenFunds

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "prefund_net_test.json")

def check(name, ok, d=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(d)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(d) if d != "" else ""), flush=True)

START = {"a": [5_000_000, 0, 0], "b": [0, 4_000_000, 0], "z": [99, 0, 0], "y": [100, 0, 0]}

def run(kind, F):
    f = F(START, penalty=0.01, net_release=True, min_fine=1)
    bk = Book(funds=f)
    ca, oa = bk.commit("a", 0, 1, 2_000_000)
    cb, ob = bk.commit("b", 1, 0, 1_500_000)
    cz, _ = bk.commit("z", 0, 1, 99)
    cy, _ = bk.commit("y", 0, 1, 100)
    bk.close()
    bk.open(ca, oa)
    bk.open(cb, ob)
    held = bk.penalize_unopened()
    if kind == "hidden":
        fz = f.open_late(cz, 99, f._open[cz][1])
        fy = f.open_late(cy, 100, f._open[cy][1])
    else:
        fz, fy = 99 - f.bal["z"][0], 100 - f.bal["y"][0]
    check(f"{kind}.fine_at_least_one_unit", held == [cz, cy] and (fz, fy) == (1, 1), (fz, fy))
    b, s, t, a, L = bk.arrays()
    p, e, ex = clear(s, t, a, L)
    nets, counter = settle(b, s, t, a, p, ex)
    try:
        f.release(ca)
        check(f"{kind}.whole_lock_release_refused", False)
    except ValueError as x:
        check(f"{kind}.whole_lock_release_refused", "net_release" in str(x), x)
    done = bk.settle_funds(p, ex)
    want = {k: [v0 + nets.get(k, [0, 0, 0])[i] for i, v0 in enumerate(START[k])] for k in ("a", "b")}
    check(f"{kind}.balances_are_start_plus_nets", all(f.bal[k] == want[k] for k in want) and not f.locks,
          {"bal": {k: f.bal[k] for k in want}, "want": want, "sold_bought": list(done.values())})
    sold_a = done[ca][0]
    check(f"{kind}.something_sold", sold_a > 0, done)
    total = [sum(f.bal[k][i] for k in f.bal) + counter[i] + f.burned[i] for i in range(3)]
    check(f"{kind}.money_conserved", total == [sum(v[i] for v in START.values()) for i in range(3)],
          (total, f.burned, counter))
    if kind == "hidden":
        check(f"{kind}.ledger_opens_after_settlement", all(f.ledger_opens(k) for k in f.bal))
    bk2 = Book(funds=f)
    try:
        bk2.commit("a", 0, 1, 5_000_000 - sold_a + 1)
        check(f"{kind}.sold_sum_cannot_back_next_bid", False)
    except ValueError as x:
        check(f"{kind}.sold_sum_cannot_back_next_bid", "not funded" in str(x), x)
    c2, _ = bk2.commit("a", 0, 1, 5_000_000 - sold_a)
    check(f"{kind}.what_is_left_can_back_next_bid", c2 in bk2.commits)

def control():
    f = Funds(START, penalty=0.01)
    bk = Book(funds=f)
    ca, oa = bk.commit("a", 0, 1, 2_000_000)
    cb, ob = bk.commit("b", 1, 0, 1_500_000)
    cz, _ = bk.commit("z", 0, 1, 99)
    bk.close()
    bk.open(ca, oa)
    bk.open(cb, ob)
    bk.penalize_unopened()
    check("off.small_bid_fined_zero_as_before", f.bal["z"][0] == 99 and f.burned[0] == 0, f.bal["z"])
    f.release(ca)
    check("off.whole_lock_released_as_before", f.bal["a"][0] == 5_000_000)

for kind, F in (("plain", Funds), ("hidden", HiddenFunds)):
    run(kind, F)
control()
n = sum(x["pass"] for x in RES)
print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
json.dump({"test": "prefund_net_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
           "results": RES}, open(OUT, "w"), indent=1)
sys.exit(0 if n == len(RES) else 1)
