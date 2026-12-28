import json
import os
import sys
import time

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import onepass_test as T
from ecash2 import onepass as op

RES, M, T0 = [], {}, time.time()

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail != "" else ""), flush=True)

def counted(w, f):

    before = dict(w.net.calls)
    f()
    return {k: w.net.calls.get(k, 0) - before.get(k, 0) for k in set(w.net.calls) | set(before)
            if w.net.calls.get(k, 0) - before.get(k, 0)}

def cr_head(w, cr):

    return cr.ref if isinstance(getattr(cr, "ref", None), dict) else w.w[0].head

def one(q, stop, silent=None, seed=3, seats=60):

    kw = dict(stop_at_quorum=True, stop_checkers=True) if stop else {}
    w = T.World(seed=seed, q=q, seats=seats, **kw)
    pk, _ = w.pay(0, 1, runner=w.outsider(w.w[0].head))
    cr = w.credit(pk, 1)
    first = counted(w, lambda: w.pay(0, 1, runner=w.outsider(w.w[0].head)))
    if silent:
        act, k = silent
        head = w.w[1].head
        pl = w.seats(head, act)
        w.lab.net.checkers[pl[k]].behavior = "silent"
    last = counted(w, lambda: w.pay(1, 0, w.unit // 2, cr, runner=w.outsider(w.w[1].head, cr_head(w, cr))))
    return first, last

def main():
    for q in ((10, 12, 5, 4), (31, 35, 20, 16)):
        n, m, v, u = q
        seats = 60 if n < 20 else 160
        tag = f"{n} of {m}, {u} of {v}"
        try:
            off = one(q, False, seats=seats)
            on = one(q, True, seats=seats)
        except Exception as x:
            check(f"{tag}: payments go through", False, repr(x))
            continue
        M[tag] = {"off": off, "on": on}
        f_off, l_off = off
        check(f"{tag}: a payment asks exactly n signers and u verifiers (no place past the quorum)",
              f_off.get("sign") == n and f_off.get("accept") == u, f_off)
        check(f"{tag}: a payment with a credit also asks exactly n consumers and u approvers in round 1",
              l_off.get("sign") == n and l_off.get("accept") == u and l_off.get("use") == n + u, l_off)
        work = lambda r: [{k: d.get(k, 0) for k in ("sign", "accept", "use")} for d in r]
        check(f"{tag}: stop_at_quorum and stop_checkers change no count of signing requests (sign, accept, use)",
              work(on) == work(off), (work(on), work(off)))
        for act, need in (("accept", u), ("sign", n)):
            try:
                _, ls = one(q, False, silent=(act, 0), seats=seats)
            except Exception as x:
                check(f"{tag}: one silent {act} place: the payment goes through", False, repr(x))
                continue
            M[f"{tag} silent {act}"] = ls
            check(f"{tag}: one silent {act} place: still no place past the quorum is left working (asked {ls.get(act)}, "
                  f"quorum {need}; the look round puts a silent place last)", need <= ls.get(act, 0) <= need + 1, ls)
    n_pass = sum(r["pass"] for r in RES)
    print(f"{n_pass} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
    with open(os.path.join(R, "results", "stop_onepass_test.json"), "w") as f:
        json.dump({"results": RES, "counts": M, "basis": "lab counts, MEASURED"}, f, indent=1, default=str)
    sys.exit(0 if n_pass == len(RES) else 1)

if __name__ == "__main__":
    main()
