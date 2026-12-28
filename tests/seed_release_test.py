import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import DoubleSpendCaught, Lab, Params, Refused, Silent, Stall, seed_preset

PRESET = sys.argv[1] if len(sys.argv) > 1 else "c64"
RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   "seed_release_test.json" if PRESET == "c64" else f"seed_release_test_{PRESET}.json")
SEATS = 200
N_TIME = int(os.environ.get("N_TIME", "12"))

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def P_of(on):
    return Params(**seed_preset(PRESET, fold_release=on))

def setup(on, seed=7):
    lab = Lab(P_of(on), seats=SEATS, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    return lab, a, b, lab.credit(c, 0)

def move_after_bind(w, times):

    orig, left = w.bind, [times]

    def bind(outputs, folds, **kw):
        x = orig(outputs, folds, **kw)
        if left[0] > 0 and any(isinstance(f, dict) and f.get("kind") == "credit" for f in folds):
            left[0] -= 1
            w.roster.slot_wait(w.roster.slot_round() + 1)
        return x
    w.bind = bind

def t_params():
    check("params.default_off", Params().fold_release is False and P_of(False).fold_release is False)
    check("params.needs_seed_table", _raises(lambda: Params(fold_release=True)))
    check("params.bool_only", _raises(lambda: Params(**seed_preset(PRESET, fold_release=1))))

def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False

def t_off():
    lab, a, b, cr = setup(False)
    move_after_bind(b, 1)
    w1 = refuses(lambda: b.pay([{"payee": a.account, "amount": 500_000}], [cr]))
    w2 = refuses(lambda: b.pay([{"payee": a.account, "amount": 500_000}], [cr]))
    check("off.refused_then_retry_refused", w1 is not None and w2 is not None, f"{w1} | {w2}")

def t_on():
    lab, a, b, cr = setup(True)
    h0 = dict(b.head)
    move_after_bind(b, 1)
    t = time.perf_counter()
    c = b.pay([{"payee": a.account, "amount": 500_000}], [cr])
    dt = time.perf_counter() - t
    rel = getattr(b, "fold_releases", 0)
    check("on.paid_with_one_release", c is not None and rel == 1 and c.spent_head() == h0 and
          getattr(b, "accept_error", None) is None, f"releases {rel}, {dt:.2f} s")
    check("on.balance_once", b.head["balance"] == h0["balance"] + 1_000_000 - 500_000,
          f"before {h0['balance']}, after {b.head['balance']}")
    w = refuses(lambda: b.pay([{"payee": a.account, "amount": 1}], [cr]))
    check("on.credit_not_twice", w is not None, w)
    return dt

def fee_of(c):
    return c.body.get("fee", 0) if isinstance(c.body.get("fee", 0), int) else 0

def t_bound_never_signed():
    lab, a, b, cr = setup(True, seed=9)
    move_after_bind(b, 1)
    kept = []
    orig_abandon = b.abandon

    def abandon(body, force=False):
        kept.append((body, core.body_digest(body) in getattr(b, "sent", set()), force))
        return orig_abandon(body, force)
    b.abandon = abandon
    b.pay([{"payee": a.account, "amount": 500_000}], [cr])
    bound, was_sent, forced = kept[0]
    check("on.abandoned_only_unsent", not was_sent and not forced and len(kept) == 1, f"sent {was_sent}, force {forced}")
    why = refuses(lambda: b.collect(core.Certificate(bound, {}, [])))
    check("on.bound_body_never_signed", why is not None, why)

def t_twice():
    lab, a, b, cr = setup(True, seed=10)
    move_after_bind(b, 2)
    c = b.pay([{"payee": a.account, "amount": 500_000}], [cr])
    check("twice.paid_with_two_releases", c is not None and getattr(b, "fold_releases", 0) == 2,
          f"releases {getattr(b, 'fold_releases', 0)}")

def t_limit():
    lab, a, b, cr = setup(True, seed=11)
    move_after_bind(b, core.FOLD_RELEASE_TRIES + 1)
    w = refuses(lambda: b.pay([{"payee": a.account, "amount": 500_000}], [cr]))
    check("limit.stall_after_tries", w is not None and "round moved" in str(w), w)
    h = b.head["balance"]
    c = b.pay([{"payee": a.account, "amount": 500_000}], [cr])
    check("limit.credit_not_lost", c is not None and b.head["balance"] > h, f"{h} -> {b.head['balance']}")

def t_sent():
    lab, a, b, cr = setup(True, seed=12)
    orig = b.collect

    def collect(req, avoid=(), skip_refusers=False):
        b.roster.slot_wait(b.roster.slot_round() + 1)
        return orig(req, avoid, skip_refusers)
    b.collect = collect
    w = refuses(lambda: b.pay([{"payee": a.account, "amount": 500_000}], [cr]))
    check("sent.no_release_for_a_sent_body", w is not None and getattr(b, "fold_releases", 0) == 0, w)

def t_still():
    out = {}
    for on in (False, True):
        lab, a, b, cr = setup(on, seed=13)
        c = b.pay([{"payee": a.account, "amount": 500_000}], [cr])
        out[on] = (b.head["balance"], getattr(b, "fold_releases", 0), c.spent_head()["seq"] if "seq" in
                   c.spent_head() else None)
    check("still.same_as_off", out[True][0] == out[False][0] and out[True][1] == 0, out)

def t_time():
    rows = {}
    for on in (False, True, False, True):
        lab, a, b, cr = setup(on, seed=20)
        pay, fold = [], []
        for k in range(N_TIME):
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1000 + k}])
            pay.append(time.perf_counter() - t)
            t = time.perf_counter()
            b.pay([{"payee": a.account, "amount": 500}], [lab.credit(c, 0)])
            fold.append(time.perf_counter() - t)
        r = rows.setdefault("on" if on else "off", {"pay": [], "fold": []})
        r["pay"] += pay
        r["fold"] += fold
    summ = {}
    for k, r in rows.items():
        summ[k] = {x: {"median": round(statistics.median(v), 4),
                       "p90": round(sorted(v)[int(0.9 * (len(v) - 1))], 4), "n": len(v)} for x, v in r.items()}
    for x in ("pay", "fold"):
        for q in ("median", "p90"):
            d = 100 * (summ["on"][x][q] / summ["off"][x][q] - 1)
            summ.setdefault("pct", {})[f"{x}_{q}"] = round(d, 1)
    check("time.on_within_10_percent_median", all(abs(summ["pct"][f"{x}_median"]) <= 10 for x in ("pay", "fold")),
          summ["pct"])
    return summ

def main():
    timing, rel_s = None, None
    for t in (t_params, t_off, t_on, t_bound_never_signed, t_twice, t_limit, t_sent, t_still, t_time):
        try:
            x = t()
            if t is t_time:
                timing = x
            if t is t_on:
                rel_s = x
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    print("timing", json.dumps(timing), "release path s", rel_s)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"preset": PRESET, "pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "timing": timing, "release_path_fold_s": rel_s, "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
