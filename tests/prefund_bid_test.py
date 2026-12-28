import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Book, Funds

RES = []

def check(name, ok, d=""):
    RES.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (": " + str(d) if d else ""), flush=True)

off = Book()
c, o = off.commit("x", 0, 1, 1_000_000)
check("off.unfunded_bid_taken_as_before", c in off.commits)
f = Funds({"a": [5_000_000, 0, 0], "b": [0, 4_000_000, 0], "z": [1_000, 0, 0]}, penalty=0.01)
bk = Book(funds=f)
ca, oa = bk.commit("a", 0, 1, 2_000_000)
check("lock.full_sum_locked", f.bal["a"][0] == 3_000_000 and f.locks[ca] == ("a", 0, 2_000_000))
try:
    bk.commit("z", 0, 1, 2_000_000)
    check("lock.unfunded_refused", False)
except ValueError as e:
    check("lock.unfunded_refused", "not funded" in str(e), e)
cb, ob = bk.commit("b", 1, 0, 1_000_000)
check("sealed.amount_not_in_book", all(v is None for v in bk.commits.values()))
bk.close()
bk.open(ca, oa)
check("open.matching_opening_taken", len(bk.opened) == 1)
pens = bk.penalize_unopened()
check("penalty.unopened_bid_penalized", pens == [cb] and f.burned[1] == 10_000 and f.bal["b"][1] == 3_990_000,
      (pens, f.burned, f.bal["b"]))
f.release(ca)
check("release.after_settlement", f.bal["a"][0] == 5_000_000 and not f.locks)
print(f"{sum(RES)} of {len(RES)}")
sys.exit(0 if all(RES) else 1)
