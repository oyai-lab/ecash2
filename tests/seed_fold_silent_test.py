import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset, signer_places,
                         verifier_places)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "fold_silent",
                   "seed_fold_silent_test.json")
SEATS = 200
PRESETS = sys.argv[1:] or ["c32", "c64", "c130"]

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return f"{type(e).__name__}: " + (getattr(e, "why", str(e)) or "")
    return None

def setup(name, seed, release=True, parallel=True):

    P = Params(**seed_preset(name, fold_release=release, fold_parallel=parallel, call_timeout=120.0))
    lab = Lab(P, seats=SEATS, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    certs = [a.pay([{"payee": b.account, "amount": 1_000_000}]) for _ in range(3)]
    lab.roster.slot_wait(b.head.get("round", -1) + 1)
    return P, lab, a, b, [lab.credit(c, 0) for c in certs]

def quiet(lab, seats, how="silent"):
    for s in seats:
        lab.net.checkers[s].behavior = how

def count_consume(lab):

    st = {"calls": 0, "now": 0, "most": 0}
    lock = threading.Lock()
    for c in lab.net.checkers.values():
        orig = c.consume

        def wrapped(*a, _o=orig, **k):
            with lock:
                st["calls"] += 1
                st["now"] += 1
                st["most"] = max(st["most"], st["now"])
            try:
                time.sleep(0.01)
                return _o(*a, **k)
            finally:
                with lock:
                    st["now"] -= 1
        c.consume = wrapped
    return st

def t_silent(name, k, parallel, seed):
    P, lab, a, b, folds = setup(name, seed, parallel=parallel)
    sp = signer_places(P, lab.roster, b.head)
    quiet(lab, sp[:k])
    arm = "parallel" if parallel else "plain"
    t = time.time()
    why = refuses(lambda: b.pay([], folds))
    dt = time.time() - t
    check(f"{name}.{arm}.silent_{k}_fold_pays", why is None and b.balance() == 3_000_000 and
          getattr(b, "accept_error", None) is None and b.last.spent_head() is not None and
          signer_places(P, lab.roster, b.last.spent_head()) == sp,
          f"{why or 'paid'}; skips {len(b.last.skips) if b.last else '-'}; {dt:.1f} s (MEASURED)")

def t_five(name, seed, moved):
    P, lab, a, b, folds = setup(name, seed)
    r = lab.roster
    sp = signer_places(P, r, b.head)
    h0 = dict(b.head)
    late = sp[-(P.m - P.n + 1):]
    quiet(lab, late)
    w = refuses(lambda: b.pay([], folds))
    held = getattr(b, "held_req", None)
    carried = len(held[0].sigs) if held else 0
    if moved:
        r.slot_wait(r.slot_round() + 1)
    quiet(lab, late, "honest")
    c = None
    why = refuses(lambda: b.pay([], folds))
    if why is None:
        c = b.last
    tag = "moved" if moved else "same_round"
    check(f"{name}.five.stall_then_same_request_{tag}",
          w is not None and "Stall" in w and held is not None and why is None and c is not None and
          c.spent_head() == h0 and b.head["index"] == h0["index"] + 1 and b.balance() == 3_000_000 and
          getattr(b, "accept_error", None) is None and getattr(b, "waits", 0) == 1,
          f"stall: {w}; carried {carried} signatures; retry: {why or 'paid on the same table, same request'}")

def t_five_plain(name, seed):

    P, lab, a, b, folds = setup(name, seed, release=False, parallel=False)
    r = lab.roster
    late = signer_places(P, r, b.head)[-(P.m - P.n + 1):]
    quiet(lab, late)
    w = refuses(lambda: b.pay([], folds))
    r.slot_wait(r.slot_round() + 1)
    quiet(lab, late, "honest")
    why = refuses(lambda: b.pay([], folds))
    check(f"{name}.five.plain_new_body_refused", w is not None and why is not None, f"stall: {w}; then: {why}")

def t_accept(name, seed, release):
    P, lab, a, b, folds = setup(name, seed, release=release, parallel=release)
    r = lab.roster
    vp = verifier_places(P, r, b.head)
    sp = set(signer_places(P, r, b.head))
    mute = [s for s in vp if s not in sp][:P.v - P.u + 1]
    kept = {s: lab.net.checkers[s].accept for s in mute}

    def no_reply(*_a, **_k):
        raise Silent("silent at acceptance")
    for s in mute:
        lab.net.checkers[s].accept = no_reply
    c = b.pay([], folds)
    short = getattr(b, "accept_error", None)
    for s in mute:
        lab.net.checkers[s].accept = kept[s]
    i0 = b.head["index"]
    why = refuses(lambda: b.pay([{"payee": a.account, "amount": 500_000}]))
    if release:
        check(f"{name}.accept.retried_then_pays", short is not None and why is None and b.head["index"] == i0 + 1
              and c.accept and getattr(b, "accept_error", None) is None and getattr(b, "accept_retries", 0) == 1,
              f"short: {short}; next: {why or 'paid'}; balance {b.balance()}")
    else:
        check(f"{name}.accept.plain_next_refused", short is not None and why is not None and
              "predecessor not accepted" in why, f"short: {short}; next: {why}")

def t_calls(name, seed):
    out = {}
    for parallel in (False, True):
        P, lab, a, b, folds = setup(name, seed, parallel=parallel)
        st = count_consume(lab)
        t = time.time()
        b.pay([], folds)
        out[parallel] = (st["calls"], st["most"], time.time() - t)
    (c0, m0, t0), (c1, m1, t1) = out[False], out[True]
    check(f"{name}.calls.parallel", c0 == c1 == 3 * 31 and m0 == 1 and m1 >= 31,
          f"plain {c0} calls, at most {m0} at once, {t0:.1f} s; fold_parallel {c1} calls, at most {m1} at once, "
          f"{t1:.1f} s (MEASURED, lab, 10 ms added a call)")

def main():
    seed = 21
    for name in PRESETS:
        for k in (1, 4):
            for parallel in (False, True):
                t_silent(name, k, parallel, seed)
                seed += 1
        for moved in (False, True):
            t_five(name, seed, moved)
            seed += 1
        t_five_plain(name, seed)
        seed += 1
        for release in (True, False):
            t_accept(name, seed, release)
            seed += 1
        t_calls(name, seed)
        seed += 1
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} pass in {time.time() - T0:.0f} s (MEASURED, 2-core lab)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tag = "" if PRESETS == ["c32", "c64", "c130"] else "_" + "_".join(PRESETS)
    with open(OUT.replace(".json", tag + ".json"), "w") as f:
        json.dump({"checks": RES, "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1)}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
