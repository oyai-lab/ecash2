import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core, sigbatch
from ecash2.core import Lab, Params, Refused, Stall, deser, ser

SMALL = dict(n=5, m=7, v=5, u=4, batch_signatures=True)
N = [0, 0]

def ok(name, cond, d=""):
    N[0] += 1
    N[1] += bool(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" ({d})" if d != "" else ""), flush=True)

def at_once(fns):
    out, gate = [None] * len(fns), threading.Barrier(len(fns))

    def go(i):
        gate.wait()
        try:
            out[i] = fns[i]()
        except Exception as e:
            out[i] = e
    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(fns))]
    [t.start() for t in ts]
    [t.join(120) for t in ts]
    return out

def lab(q):
    return Lab(Params(**SMALL, signature_queue=q), seats=40, seed=11)

def counts(lb):
    qs = [c.sigs for c in lb.checkers if c.sigs]
    return sum(q.batches for q in qs), sum(q.checked for q in qs), max([q.largest for q in qs] + [0])

ok("off by default, and no queue is made", Params().signature_queue == 0 and all(c.sigs is None for c in lab(0).checkers))
plain = dict(SMALL, batch_signatures=False)
ok("without batch_signatures no queue is made", all(c.sigs is None for c in Lab(Params(**plain, signature_queue=4096),
                                                                               seats=40, seed=11).checkers))

bal = {}
for q in (0, 4096):
    lb = lab(q)
    pay = [lb.open_account(f"p{i}", 5_000_000) for i in range(8)]
    get = [lb.open_account(f"g{i}", 0) for i in range(8)]
    certs = at_once([lambda i=i: pay[i].pay([{"payee": get[i].account, "amount": 1_000_000 + i}]) for i in range(8)])
    folds = at_once([lambda i=i: get[i].pay([], [lb.credit(certs[i], 0)]) for i in range(8)])
    err = [str(x) for x in certs + folds if isinstance(x, Exception)]
    ok(f"queue {q}: eight payments and eight folds at once, none fails", not err, err[:1] or "")
    bal[q] = [w.balance() for w in pay + get]
    if q:
        ok("the checkers' own queues did the checking", counts(lb)[1] > 0, "batches, signatures, largest: %s" % (counts(lb),))
ok("the same balances on and off", bal[0] == bal[4096])
ok("nothing stays set in this thread", not hasattr(core._queue, "judge") or core._queue.judge is sigbatch.judge)

real = sigbatch.check_all

def slow(items):
    time.sleep(0.05)
    return real(items)

for q in (0, 4096):
    lb = lab(q)
    pay = [lb.open_account(f"p{i}", 5_000_000) for i in range(8)]
    b = lb.open_account("bob", 0)
    certs = [w.pay([{"payee": b.account, "amount": 1_000_000}]) for w in pay]
    for i in (2, 6):
        certs[i] = deser(ser(certs[i]))
        s = sorted(certs[i].sigs)
        for x in s[:len(s) - lb.P.n + 1]:
            certs[i].sigs[x]["sig"] = "00" * 64
    c = lb.checkers[0]
    judge = core.own_queue(lambda self, cert: core.sigs_ok(lb.P, lb.roster, cert))
    sigbatch.check_all = slow
    before = c.sigs.batches if c.sigs else 0
    out = at_once([lambda x=x: judge(c, x) for x in certs])
    sigbatch.check_all = real
    ok(f"queue {q}: only the two bad certificates are refused",
       [o is None for o in out] == [i not in (2, 6) for i in range(8)], [str(o)[:40] for o in out if o is not None][:1])
    if q:
        ok("requests were joined", c.sigs.batches - before < 8 and c.sigs.largest > len(certs[0].sigs),
           f"{c.sigs.batches - before} batches for 8 requests, the largest {c.sigs.largest}")

lb = lab(4096)
c1, c2 = lb.checkers[:2]
seen = []
inner = core.own_queue(lambda self: seen.append(core._queue.judge.__self__ is self.sigs))

def outer(self):
    inner(c2)
    seen.append(core._queue.judge.__self__ is self.sigs)
    raise Refused(self.seat, "on purpose")

try:
    core.own_queue(outer)(c1)
except (Refused, TypeError, Stall):
    pass
ok("a checker called from another uses its own queue, and the first gets its own back", seen == [True, True])
ok("after a refusal nothing stays set", core._queue.judge is sigbatch.judge)
for f in ("sign", "consume", "approve", "accept", "abandon"):
    ok(f"entry point {f} uses the checker's queue", hasattr(getattr(core.Checker, f), "__wrapped__"))
print(f"{N[1]} of {N[0]} pass")
sys.exit(N[0] != N[1])
