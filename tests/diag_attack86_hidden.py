import os, sys, json, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, ".."))
import attacks as A
from ecash2.core import binding_digest as bdg
K = int(sys.argv[1])
P = A.Params(**A.PROFILE)
lab = A.lab_for(P)
alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
t=time.time()
def step(n, f):
    try:
        r = f(); print(n, "ok", round(time.time()-t,1), getattr(bob,"accept_error",None), flush=True); return r
    except Exception as e:
        print(n, "ERR", type(e).__name__, getattr(e,"why",e), flush=True); traceback.print_exc(limit=6); sys.exit(0)
deep = step("forwarded", lambda: A._forwarded(lab, K, bob.account))
c = step("c", lambda: alice.pay([{"payee": bob.account, "amount": 1_000_000}]))
cr = bob.claimed(lab.credit(c, 0))
b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
qa = step("qa", lambda: bob.approvals(cr, A.fold_binding(P, bob.head, bdg(b0)))["consume"])
rel = step("rel", lambda: bob.abandon(b0))
b1 = step("b1", lambda: bob.pay([{"payee": alice.account, "amount": 20_000}], [lab.credit(deep, 0)]))
nw = step("nw", lambda: bob.pay([], [dict(cr, releases=[rel], spent_by=b1)]))
