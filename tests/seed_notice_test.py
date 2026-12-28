import dataclasses
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import seed_l50_test as T
from ecash2 import spread
from ecash2.core import (Certificate, Params, accept_msg, canon, key_epoch, read_notice, seed_preset, ser,
                         verifier_places)

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "notice", "seed_notice_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def off(P):
    return dataclasses.replace(P, seed_resign=False)

def t_partial():
    lab, a, b, sp, req, w, held = T.partly(None, 23, 10, seed_resign=True)
    first = ser(req)
    c = a.collect(req)
    named = read_notice(lab.P, lab.roster, first, ser(c))
    passes = spread.notice_check(lab.P, lab.roster)(first, ser(c))
    check("partial.names_nobody", held == 10 and named == [] and not passes,
          f"first copy {held} signatures (round {req.body['new_head']['round']}), second {len(c.sigs)} (round "
          f"{c.body['new_head']['round']}); named {named}; passed on {passes}")
    was = read_notice(off(lab.P), lab.roster, first, ser(c))
    check("off_reads.partial_as_before", was is not None and len(was) == 10,
          f"read with seed_resign off: {len(was or [])} named (1559 code check: 10 of 10)")

def t_full():
    P = Params(**seed_preset("c64", seed_resign=True))
    lab, a, b, sp = T.ready(P, 31)
    req = a.build(T.out(b), [], epoch=lab.roster.current())
    c1 = a.collect(req)
    lab.roster.slot_wait(lab.roster.slot_round() + 1)
    body = json.loads(canon(c1.body))
    body["new_head"]["round"] = lab.roster.slot_round()
    c2 = a._collect_once(Certificate(body, {}, [], c1.prev, c1.folds))
    named = read_notice(P, lab.roster, ser(c1), ser(c2))
    check("full.names_nobody", len(c1.sigs) >= P.n and len(c2.sigs) >= P.n and named == [],
          f"{len(c1.sigs)} and {len(c2.sigs)} signatures; named {named}")
    was = read_notice(off(P), lab.roster, ser(c1), ser(c2))
    check("off_reads.full_as_before", was is not None and len(was) >= P.n,
          f"read with seed_resign off: {len(was or [])} named (1559 code check: 31 of 31)")
    ta, tb, sa, sb = [], [], ser(c1), ser(c2)
    for _ in range(20):
        t = time.perf_counter(); read_notice(P, lab.roster, sa, sb); ta.append(time.perf_counter() - t)
        t = time.perf_counter(); read_notice(off(P), lab.roster, sa, sb); tb.append(time.perf_counter() - t)
    ta.sort(); tb.sort()
    check("time.read_notice", True, f"median {ta[10] * 1e3:.1f} ms with the exception (on) against {tb[10] * 1e3:.1f} ms "
          f"off (off checks every signature of both copies); 20 calls an arm; not on a payment's or fold's path")
    return P, lab, a, b, sp, c1, c2

def t_content():
    P = Params(**seed_preset("c64", seed_resign=True))
    lab, a, b, sp = T.ready(P, 43)
    bad = sp[:10]
    for s in bad:
        lab.net.checkers[s].behavior = "rotten"
    x = a.build(T.out(b, 1_000_000), [], epoch=lab.roster.current())
    cx = a._collect_once(x)
    y = a.build(T.out(b, 2_000_000), [], epoch=lab.roster.current())
    T.refuses(lambda: a._collect_once(y))
    named = read_notice(P, lab.roster, ser(cx), ser(y))
    check("content.colluders_named_only", sorted(named or []) == sorted(bad),
          f"different content at one head: {len(named or [])} named, {len(set(named or []) & set(bad))} of the 10 "
          f"colluders, {len(set(named or []) - set(bad))} others; y held {len(y.sigs)} signatures")

def t_verifier(P, lab, a, b, sp, c1, c2):
    a.advance(c1)
    a.acceptance(c1)
    vp = verifier_places(P, lab.roster, c1.spent_head())
    refused = [v for v in vp if T.refuses(lambda: lab.net.checkers[v].accept(c2)) is not None]
    check("verifier.honest_refuses_second_copy", len(refused) == len(vp),
          f"{len(refused)} of {len(vp)} verifier places refused the same content in another round")
    named = read_notice(P, lab.roster, ser(c1), ser(c2))
    check("verifier.one_acceptance_names_nobody", named == [], named)
    v = vp[0]
    ke = key_epoch(P, lab.roster, c2.body)
    sig = lab.net.checkers[v]._sk(ke).sign(accept_msg(c2.digest())).signature.hex()
    c2b = Certificate(c2.body, c2.sigs, c2.skips, c2.prev, c2.folds, c2.accept, c2.owner)
    c2b.accept = {v: sig}
    named = read_notice(P, lab.roster, ser(c1), ser(c2b))
    check("verifier.accepting_both_named", named == [v], f"named {named}; the verifier that accepted both: {v}")
    return lab

def t_fold():

    T.RES.clear()
    T.t_fold()
    for r in T.RES:
        RES.append(dict(r, check="seed_l50." + r["check"]))

if __name__ == "__main__":
    for t in (t_partial, t_content):
        try:
            t()
        except Exception as e:
            check(t.__name__ + ".ran", False, f"{type(e).__name__}: {e}")
    try:
        t_verifier(*t_full())
    except Exception as e:
        check("t_full_verifier.ran", False, f"{type(e).__name__}: {e}")
    try:
        t_fold()
    except Exception as e:
        check("t_fold.ran", False, f"{type(e).__name__}: {e}")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    ok = sum(r["pass"] for r in RES)
    json.dump({"checks": RES, "passed": ok, "of": len(RES), "seconds": round(time.time() - T0, 1)}, open(OUT, "w"), indent=1)
    print(f"{ok} of {len(RES)} ({time.time() - T0:.1f} s)")
    sys.exit(0 if ok == len(RES) else 1)
