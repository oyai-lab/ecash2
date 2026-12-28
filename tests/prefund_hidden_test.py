import json
import os
import sys
import time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Book
from ecash2.prefund_zk import HiddenFunds
from ecash2 import zk

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "prefund_hidden_test.json")

def check(name, ok, d=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(d)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(d) if d != "" else ""), flush=True)

f = HiddenFunds({"a": [5_000_000, 0, 0], "b": [0, 4_000_000, 0], "z": [1_000, 0, 0]}, penalty=0.01)
bk = Book(funds=f)
t = time.perf_counter()
ca, oa = bk.commit("a", 0, 1, 2_000_000)
t_lock = time.perf_counter() - t
plain = [v for x in f.locks.values() for v in x if isinstance(v, int) and v > 2] + \
        [v for xs in f.ledger.values() for v in xs if isinstance(v, int)]
check("lock.amount_hidden_from_ledger_and_book", not plain and all(v is None for v in bk.commits.values()),
      "ledger and locks hold commitments only")
check("lock.wallet_figures_open_the_ledger", f.bal["a"][0] == 3_000_000 and f.ledger_opens("a"))
check("lock.proof_kept", len(f.proofs[ca]) > 0, f"proof {len(f.proofs[ca])} bytes; lock (prove and check) "
      f"{t_lock * 1000:.0f} ms (MEASURED under load, 2-core lab)")
try:
    bk.commit("z", 0, 1, 2_000_000)
    check("lock.unfunded_refused", False)
except ValueError as e:
    check("lock.unfunded_refused", "not funded" in str(e), e)

L_big, s_big = zk.commit(2_000_000)
_, _, p_small = f.prove_lock("forge1", "z", 0, 1_000)
for name, (c, L, p) in {"other_amount": ("forge1", L_big, p_small),
                        "moved_to_other_bid": ("forge2", zk.commit(1_000)[0], p_small)}.items():
    try:
        f.accept_lock(c, "z", 0, L, p)
        check("forge." + name + "_refused", False, "accepted")
    except ValueError as e:
        check("forge." + name + "_refused", "no proof" in str(e), e)
check("forge.ledger_unchanged", f.ledger_opens("z") and "forge1" not in f.locks and "forge2" not in f.locks)
try:
    f.accept_lock(ca, "a", 0, f.locks[ca][2], f.proofs[ca])
    check("forge.replayed_lock_refused", False)
except ValueError as e:
    check("forge.replayed_lock_refused", "already" in str(e), e)

cb, ob = bk.commit("b", 1, 0, 1_000_000)
bk.close()
bad = list(oa)
bad[3] = 1_999_999
try:
    bk.open(ca, tuple(bad))
    check("open.wrong_amount_refused", False)
except ValueError as e:
    check("open.wrong_amount_refused", True, e)
check("open.lock_refuses_wrong_amount", not f.matches(ca, tuple(bad)) and f.matches(ca, oa))
bk.open(ca, oa)
check("open.matching_opening_taken", len(bk.opened) == 1 and bk.opened[0][3] == 2_000_000)
pens = bk.penalize_unopened()
check("penalty.unopened_lock_held", pens == [cb] and cb in f.held and f.bal["b"][1] == 3_000_000, (pens, f.bal["b"]))
amt, s = f._open[cb]
fine = f.open_late(cb, amt, s)
check("penalty.late_opening_burns_share", fine == 10_000 and f.burned[1] == 10_000 and f.bal["b"][1] == 3_990_000
      and f.ledger_opens("b"), (fine, f.burned, f.bal["b"]))
f.release(ca)
check("release.after_settlement", f.bal["a"][0] == 5_000_000 and not f.locks and f.ledger_opens("a"))

tp, tv = [], []
g = HiddenFunds({"w": [10 ** 12, 0, 0]})
for i in range(20):
    t = time.perf_counter()
    L, s, p = g.prove_lock(f"c{i}", "w", 0, 1_000 + i)
    tp.append(time.perf_counter() - t)
    t = time.perf_counter()
    g.accept_lock(f"c{i}", "w", 0, L, p)
    tv.append(time.perf_counter() - t)
    g.bal["w"][0] -= 1_000 + i
    g._r["w"][0] = g._r["w"][0] - s
tp.sort()
tv.sort()
check("cost.measured", g.ledger_opens("w"), f"per lock: prove median {tp[10] * 1000:.1f} ms, check median "
      f"{tv[10] * 1000:.1f} ms, proof {len(p)} bytes (MEASURED under load: an attack pass ran on the same 2 cores; Python with arkworks)")
n = sum(x["pass"] for x in RES)
print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
with open(OUT, "w") as fo:
    json.dump({"test": "prefund_hidden_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
               "prove_ms_median": round(tp[10] * 1000, 1), "check_ms_median": round(tv[10] * 1000, 1),
               "proof_bytes": len(p), "results": RES}, fo, indent=1)
sys.exit(0 if n == len(RES) else 1)
