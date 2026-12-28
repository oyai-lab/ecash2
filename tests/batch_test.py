import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import compact as cp, hidden, zk
from ecash2.core import Checker, Lab, Params

COIN = [24, 63, 63, 63, 63, 63]
R = []

def check(name, ok, detail=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def make(i):
    ctx, vals, rs = b"p%d" % i, [5 + i] * 6, [zk.rand_scalar() for _ in COIN]
    return ctx, [zk.G * zk.sc(v) + zk.H * r for v, r in zip(vals, rs)], COIN, cp.prove(ctx, vals, rs, COIN)

def at_once(b, items, gap=0.0):

    out, took = [None] * len(items), [0.0] * len(items)

    def go(i):
        t = time.perf_counter()
        try:
            out[i] = b.verify(*items[i])
        except BaseException as e:
            out[i] = type(e).__name__
        took[i] = time.perf_counter() - t
    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(items))]
    for t in ts:
        t.start()
        if gap:
            time.sleep(gap)
    for t in ts:
        t.join(120)
    return out, took

def main():
    good = [make(i) for i in range(64)]
    bad = [(b"other", *g[1:]) for g in good]
    b = cp.Batcher(64)
    check("one check alone: taken, in a batch of one", b.verify(*good[0]) and b.largest == 1 and b.checked == 1)
    check("one false proof alone: refused", b.verify(*bad[0]) is False)
    b = cp.Batcher(64)
    out, _ = at_once(b, good)
    check("64 at once: all taken, each checked once", out == [True] * 64 and b.checked == 64,
          f"{b.batches} batches, largest {b.largest}")
    check("they really went together", b.largest > 1)
    for where in ([0], [63], [7, 8], list(range(0, 64, 2)), list(range(64))):
        mix = [bad[i] if i in where else good[i] for i in range(64)]
        check(f"{len(where)} false among 64, first at {where[0]}: each caller gets its own answer",
              cp.Batcher(64)._judge(mix) == [i not in where for i in range(64)])
        out, _ = at_once(cp.Batcher(64), mix)
        check("   the same from 64 threads", out == [i not in where for i in range(64)])
    ctx, Vs, w, pf = good[1]
    junk = {"short": (ctx, Vs, w, pf[:-1]), "empty": (ctx, Vs, w, b""), "not bytes": (ctx, Vs, w, "x"),
            "no points": (ctx, [], [], pf), "points not on the curve": (ctx, Vs, w, b"\xff" * len(pf)),
            "bad width": (ctx, Vs, [0] + w[1:], pf), "context not bytes": (None, Vs, w, pf)}
    for nm, j in junk.items():
        check(f"a malformed proof ({nm}) among honest ones: only it is refused",
              cp.Batcher(64)._judge([good[2], j, good[3]]) == [True, False, True])

    tx = pf[192:224]
    up = (zk.scal(tx) + zk.ONE).to_le_bytes()
    c2, V2, w2, p2 = good[2]
    dn = (zk.scal(p2[192:224]) - zk.ONE).to_le_bytes()
    pair = [(ctx, Vs, w, pf[:192] + up + pf[224:]), (c2, V2, w2, p2[:192] + dn + p2[224:])]
    check("two false proofs whose errors add up to zero: both refused", cp.Batcher(64)._judge(pair) == [False, False])

    b = cp.Batcher(8)
    for _ in range(5):
        with b.cv:
            b.busy = True
        ts = [threading.Thread(target=b.verify, args=g) for g in (good[0], bad[1], good[2], good[3])]
        [t.start() for t in ts]
        while len(b.queue) < 4:
            time.sleep(0.001)
        with b.cv:
            b.busy = False
            b.cv.notify_all()
        [t.join(60) for t in ts]
    low = b.size
    for _ in range(3):
        at_once(b, good[:16])
    check("the largest batch falls while false proofs come", low < 8, f"8 to {low}")
    for _ in range(6):
        b.verify(*good[0])
    at_once(b, good[:32])
    check("and grows again once they stop", b.size > low, f"{low} to {b.size}")

    b, real, hit = cp.Batcher(64), cp.Batcher._judge, []

    def fails(items, known_bad=False):
        if len(items) > 1 and not hit:
            hit.append(len(items))
            raise MemoryError
        return real(b, items, known_bad)
    b._judge = fails
    out, _ = at_once(b, good[:15] + [bad[15]])
    check("one caller fails mid-batch: it alone raises, the rest still get the right answer",
          hit and out.count("MemoryError") == 1 and out.count(True) + out.count(False) == 15 and out[15] is not True,
          f"batch of {hit}")
    check("and the queue still works", b.verify(*good[0]) and not b.busy and not b.queue)
    for n in (0, -1, 1.0, True):
        try:
            cp.Batcher(n)
            check(f"a largest batch of {n!r} refused", False)
        except ValueError:
            check(f"a largest batch of {n!r} refused", True)

    prof = hidden.PROFILES["coin"]
    check("each checker has its own queue, at Params.compact_batch", Params().compact_batch == 16 and
          Checker("s", Params(compact_batch=3), None, None, None).batch.most == 3, prof.name)
    check("a queue of one never batches", (lambda q: at_once(q, good[:8])[0] == [True] * 8 and q.largest == 1)(cp.Batcher(1)))

    for most in (64, 1):
        P = Params(n=5, m=7, v=5, u=4, hidden_amounts=True, profile="coin", compact_proofs=True, compact_batch=most,
                   call_timeout=60.0)
        lab = Lab(P, seats=12, seed=5, stake=2_000_000_000)
        ws = [lab.open_account(f"p{i}", 1_000_000) for i in range(8)]
        for c in lab.net.checkers.values():
            c.batch.largest = 0
        went = [None] * 8

        def pay(i):
            try:
                went[i] = ws[i].pay([{"payee": ws[(i + 1) % 8].account, "amount": 1000 + i}]) is not None
            except Exception as e:
                went[i] = f"{type(e).__name__}: {getattr(e, 'why', e)}"
        ts = [threading.Thread(target=pay, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join(180) for t in ts]
        top = max(c.batch.largest for c in lab.net.checkers.values())
        check(f"eight payments at once on the network, largest batch {most}: all certified", went == [True] * 8, str(set(went)))
        check("   seats " + ("checked several payers' proofs together" if most > 1 else "checked each alone"),
              top > 1 if most > 1 else top == 1, f"largest {top}")

    bench = {}

    def rate(most, items, k=3):
        res = []
        for _ in range(k):
            q = cp.Batcher(most)
            t = time.perf_counter()
            c = time.process_time()
            _, took = at_once(q, items)
            res.append(((time.perf_counter() - t) * 1e3 / len(items), (time.process_time() - c) * 1e3 / len(items),
                        statistics.median(took) * 1e3, max(took) * 1e3))
        return [round(statistics.median(x), 1) for x in zip(*res)]
    for nm, most, items in (("alone", 1, good), ("batched", 64, good),
                            ("batched_1_false", 64, good[:40] + [bad[40]] + good[41:]),
                            ("batched_half_false", 64, [bad[i] if i % 2 else good[i] for i in range(64)]),
                            ("alone_half_false", 1, [bad[i] if i % 2 else good[i] for i in range(64)])):
        bench[nm] = dict(zip(("wall_ms_each", "cpu_ms_each", "median_wait_ms", "longest_wait_ms"), rate(most, items)))
    print(json.dumps(bench, indent=1))
    ok = all(R)
    print(f"{sum(R)} of {len(R)} PASS\n" + ("ALL PASS" if ok else "FAILURES"))
    json.dump({"what": "tests/batch_test.py, MEASURED, 64 checks arriving at once at one checker, this container "
                       "(2 cores, shared with other jobs)", "passed": sum(R), "of": len(R), "all_pass": ok,
               "bench": bench}, open("results/batch_test.json", "w"), indent=1)
    return ok

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
