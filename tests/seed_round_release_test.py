import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset,
                         signer_places)

RES, T0, M = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "round_release", "seed_round_release_test.json")
SEATS = 200

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def P_of(on=True, **kw):
    kw.setdefault("fold_release", True)
    return Params(**seed_preset("c64", round_release=on, **kw))

class MoveRound:

    def __init__(self, lab, times=1):
        self.lab, self.left, self.real, self.moved = lab, times, core.Wallet.collect, 0

    def __enter__(self):
        me = self

        def collect(w, req, *a, **k):
            if me.left > 0 and w.roster is me.lab.roster:
                me.left -= 1
                me.moved += 1
                w.roster.slot_wait(w.roster.slot_round() + 1)
            return me.real(w, req, *a, **k)
        core.Wallet.collect = collect
        return self

    def __exit__(self, *a):
        core.Wallet.collect = self.real

def setup(P, seed):
    lab = Lab(P, seats=SEATS, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 2_000_000}])
    return lab, a, b, c

def t_off():
    lab, a, b, c = setup(P_of(False, fold_release=False), 31)
    cr = b.claimed(lab.credit(c, 0))
    with MoveRound(lab):
        why = refuses(lambda: b.pay([{"payee": a.account, "amount": 100_000}], [cr]))
    check("off_refused", why is not None and "current round" in str(why) and not getattr(b, "round_releases", []),
          why)

def t_fold():
    lab, a, b, c = setup(P_of(), 32)
    cr = b.claimed(lab.credit(c, 0))
    h0 = dict(b.head)
    sp0 = signer_places(lab.P, lab.roster, h0)
    t = time.time()
    with MoveRound(lab) as mv:
        cert = b.pay([{"payee": a.account, "amount": 100_000}], [cr])
    dt = time.time() - t
    rr = getattr(b, "round_releases", [])
    f0 = cert.folds[0] if cert.folds else {}
    ok = (mv.moved == 1 and len(rr) == 1 and rr[0]["sigs"] >= lab.P.n and cert.spent_head() == h0
          and signer_places(lab.P, lab.roster, cert.spent_head()) == sp0 and isinstance(f0, dict)
          and len(f0.get("releases") or []) == 1 and getattr(b, "accept_error", None) is None
          and b.head["index"] == h0["index"] + 1)
    M["fold_released_s"] = round(dt, 2)
    check("fold_released", ok, f"moved {mv.moved}; releases {rr}; head {h0['index']} -> {b.head['index']}; "
                               f"{dt:.1f} s with the release (MEASURED)")
    return lab, a, b, cr

def t_plain():
    lab, a, b, c = setup(P_of(), 33)
    h0 = dict(a.head)
    with MoveRound(lab) as mv:
        cert = a.pay([{"payee": b.account, "amount": 100_000}])
    rr = getattr(a, "round_releases", [])
    check("plain_released", mv.moved == 1 and len(rr) == 1 and cert.spent_head() == h0 and
          getattr(a, "accept_error", None) is None, f"releases {rr}")

def t_twice():
    lab, a, b, c = setup(P_of(), 34)
    cr = b.claimed(lab.credit(c, 0))
    with MoveRound(lab, times=2) as mv:
        cert = b.pay([{"payee": a.account, "amount": 100_000}], [cr])
    rr = getattr(b, "round_releases", [])
    f0 = cert.folds[0]
    check("twice", mv.moved == 2 and len(rr) == 2 and len(f0.get("releases") or []) == 2
          and getattr(b, "accept_error", None) is None, f"releases {rr}")

def t_tries():
    lab, a, b, c = setup(P_of(), 35)
    cr = b.claimed(lab.credit(c, 0))
    k = core.FOLD_RELEASE_TRIES
    with MoveRound(lab, times=k + 1) as mv:
        why = refuses(lambda: b.pay([{"payee": a.account, "amount": 100_000}], [cr]))
    check("tries_used", why is not None and "current round" in str(why) and mv.moved == k + 1
          and len(getattr(b, "round_releases", [])) == k, f"{why}; moved {mv.moved}")

def t_with_resign():
    lab, a, b, c = setup(P_of(seed_resign=True, seed_stale_bound=1), 38)
    with MoveRound(lab) as mv:
        a.pay([{"payee": b.account, "amount": 100_000}])
    plain = (mv.moved, len(getattr(a, "round_releases", [])), getattr(a, "resigns", 0))
    cr = b.claimed(lab.credit(c, 0))
    with MoveRound(lab) as mv:
        cert = b.pay([{"payee": a.account, "amount": 100_000}], [cr])
    fold = (mv.moved, len(getattr(b, "round_releases", [])), len(cert.folds[0].get("releases") or []))
    check("with_resign", plain[0] == 1 and plain[1] == 0 and plain[2] == 1 and fold == (1, 1, 1)
          and getattr(b, "accept_error", None) is None, f"plain (moved, releases, resigns) {plain}; fold {fold}")

def t_fold_release_only():
    lab, a, b, c = setup(P_of(False), 39)
    cr = b.claimed(lab.credit(c, 0))
    with MoveRound(lab):
        why = refuses(lambda: b.pay([{"payee": a.account, "amount": 100_000}], [cr]))
    check("fold_release_only", why is not None and "current round" in str(why)
          and not getattr(b, "round_releases", []) and getattr(b, "fold_releases", 0) == 0, why)

def t_holds_signature():
    lab, a, b, c = setup(P_of(), 36)
    real = core.Wallet.collect
    asked = []

    def collect(w, req, *x, **k):
        req.sigs["seat-x"] = {"sig": "00"}
        raise Refused("seed_table: the new slot must be bought in the beacon's current round")
    real_ab = core.Wallet.abandon

    def abandon(w, *x, **k):
        asked.append(1)
        return real_ab(w, *x, **k)
    core.Wallet.collect, core.Wallet.abandon = collect, abandon
    try:
        why = refuses(lambda: a.pay([{"payee": b.account, "amount": 100_000}]))
    finally:
        core.Wallet.collect, core.Wallet.abandon = real, real_ab
    check("holds_signature", why is not None and not asked, f"{why}; abandonments asked {len(asked)}")

def t_no_second_fold(lab, a, b, cr):
    why = refuses(lambda: b.pay([{"payee": a.account, "amount": 50_000}], [cr]))
    check("no_second_fold", why is not None, why)

def t_old_body_dead():
    lab, a, b, c = setup(P_of(), 37)
    stale = {}
    real = core.Wallet.collect

    def keep(w, req, *x, **k):
        if not stale:
            stale["req"] = req
            w.roster.slot_wait(w.roster.slot_round() + 1)
        return real(w, req, *x, **k)
    core.Wallet.collect = keep
    try:
        a.pay([{"payee": b.account, "amount": 100_000}])
    finally:
        core.Wallet.collect = real
    rel = a.round_releases[-1]
    body = stale["req"].body

    resend = refuses(lambda: real(a, stale["req"]))
    check("old_body_dead", resend is not None and rel["sigs"] >= lab.P.n, f"resending the abandoned body: {resend}")

def t_switch():
    ok = []
    for kw in (dict(round_release=True), dict(round_release=True, seed_table=True),
               dict(round_release=1, seed_table=True, fold_release=True)):
        try:
            Params(**kw)
            ok.append(False)
        except ValueError:
            ok.append(True)
    ok.append(Params().round_release is False)
    check("switch", all(ok), ok)

def main():
    t_switch()
    t_off()
    got = None
    t_fold_release_only()
    for t in (t_fold, t_plain, t_twice, t_tries, t_with_resign, t_holds_signature, t_old_body_dead):
        try:
            r = t()
            if t is t_fold:
                got = r
        except Exception as ex:
            check(t.__name__ + ".error", False, f"{type(ex).__name__}: {ex}")
    if got:
        try:
            t_no_second_fold(*got)
        except Exception as ex:
            check("no_second_fold.error", False, f"{type(ex).__name__}: {ex}")
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"basis": "MEASURED (lab, one process)", "voice": "rule", "switches": "seed_preset c64 + fold_release + round_release", "pass": n, "of": len(RES),
                   "checks": RES, "m": M}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
