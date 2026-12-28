import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import Params, Refused, Silent, Stall, DoubleSpendCaught
from seed_round_release_test import MoveRound, setup, refuses

RES, T0, M = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "release_wallet",
                   "seed_release_wallet_test.json")
OTHER = "seat-z: I do not like this body"

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(all_=False, keep=False, **kw):
    return Params(**core.seed_preset("c64", fold_release=True, round_release=True, release_all_refusals=all_,
                                     release_keep_sent=keep, **kw))

class CorruptFirst:

    def __init__(self):
        self.real = core._refusal_raise

    def __enter__(self):
        real = self.real

        def rr(refusals):
            if refusals:
                refusals = [Refused(OTHER)] + list(refusals)
            return real(refusals)
        core._refusal_raise = rr
        return self

    def __exit__(self, *a):
        core._refusal_raise = self.real

def t_first_reason(all_):
    lab, a, b, c = setup(P_of(all_=all_), 41 if not all_ else 42)
    cr = b.claimed(lab.credit(c, 0))
    h0 = dict(b.head)
    t = time.time()
    with MoveRound(lab) as mv, CorruptFirst():
        why = cert = None
        try:
            cert = b.pay([{"payee": a.account, "amount": 100_000}], [cr])
        except (Refused, Silent, Stall, DoubleSpendCaught) as e:
            why = getattr(e, "why", str(e))
    dt = time.time() - t
    rr = getattr(b, "round_releases", [])
    if not all_:
        check("first_reason_as_built", why is not None and OTHER in str(why) and not rr and b.head == h0,
              f"{why}; releases {rr}")
    else:
        M["all_refusals_released_s"] = round(dt, 2)
        ok = (cert is not None and mv.moved == 1 and len(rr) == 1 and rr[0]["sigs"] >= lab.P.n
              and cert.spent_head() == h0 and getattr(b, "accept_error", None) is None
              and len(cert.folds[0].get("releases") or []) == 1)
        check("all_refusals_released", ok, f"{why}; releases {rr}; {dt:.1f} s (MEASURED)")

def fake_collect(sig=False, whys=(OTHER,)):
    def collect(w, req, *x, **k):
        if sig:
            req.sigs["seat-x"] = {"sig": "00"}
        e = Refused(whys[0])
        e.whys = list(whys)
        raise e
    return collect

def t_fake(name, collect):
    lab, a, b, c = setup(P_of(all_=True), 43)
    real, real_ab, asked = core.Wallet.collect, core.Wallet.abandon, []

    def abandon(w, *x, **k):
        asked.append(1)
        return real_ab(w, *x, **k)
    core.Wallet.collect, core.Wallet.abandon = collect, abandon
    try:
        why = refuses(lambda: a.pay([{"payee": b.account, "amount": 100_000}]))
    finally:
        core.Wallet.collect, core.Wallet.abandon = real, real_ab
    check(name, why is not None and not asked, f"{why}; abandonments asked {len(asked)}")

def t_keep_off():
    lab, a, b, c = setup(P_of(), 44)
    cr = b.claimed(lab.credit(c, 0))
    k = core.FOLD_RELEASE_TRIES
    with MoveRound(lab, times=k + 1) as mv:
        why = refuses(lambda: b.pay([{"payee": a.account, "amount": 100_000}], [cr]))
    check("keep_off_as_built", why is not None and "current round" in str(why) and mv.moved == k + 1
          and not getattr(b, "held_sent", {}), f"{why}; moved {mv.moved}; kept {len(getattr(b, 'held_sent', {}))}")

def t_kept():
    lab, a, b, c = setup(P_of(keep=True), 45)
    cr = b.claimed(lab.credit(c, 0))
    k = core.FOLD_RELEASE_TRIES
    h0 = dict(b.head)
    stale = {}
    real = core.Wallet.collect
    with MoveRound(lab, times=k + 1) as mv:
        inner = core.Wallet.collect

        def keep_last(w, req, *x, **kw):
            stale["req"] = req
            return inner(w, req, *x, **kw)
        core.Wallet.collect = keep_last
        try:
            try:
                b.pay([{"payee": a.account, "amount": 100_000}], [cr])
                st = None
            except Stall as e:
                st = str(e)
            except (Refused, Silent, DoubleSpendCaught) as e:
                st = "NOT A STALL: " + str(getattr(e, "why", e))
        finally:
            core.Wallet.collect = inner
    kept = dict(getattr(b, "held_sent", {}))
    n_rel = len(getattr(b, "round_releases", []))
    t = time.time()
    cert = b.pay([{"payee": a.account, "amount": 100_000}], [cr])
    dt = time.time() - t
    M["kept_release_payment_s"] = round(dt, 2)
    rr = getattr(b, "round_releases", [])
    ok = (st is not None and "keeps" in st and mv.moved == k + 1 and len(kept) == 1 and n_rel == k
          and len(rr) == k + 1 and rr[-1].get("kept") and cert.spent_head() == h0
          and len(cert.folds[0].get("releases") or []) == k + 1 and getattr(b, "accept_error", None) is None
          and not getattr(b, "held_sent", {}))
    check("kept_then_released", ok, f"{st}; kept {len(kept)}; releases {len(rr)}; head {h0['index']} -> "
                                    f"{b.head['index']}; next payment {dt:.1f} s (MEASURED)")
    resend = refuses(lambda: real(b, stale["req"]))
    check("kept_body_dead", resend is not None, f"resending the kept body after its release: {resend}")

def t_kept_plain():
    lab, a, b, c = setup(P_of(keep=True), 46)
    k = core.FOLD_RELEASE_TRIES
    with MoveRound(lab, times=k + 1):
        why = refuses(lambda: a.pay([{"payee": b.account, "amount": 100_000}]))
    check("kept_plain", why is not None and "current round" in str(why) and not getattr(a, "held_sent", {}), why)

class StallOnce:

    def __init__(self, times=1):
        self.left, self.real = times, core.Wallet.abandon

    def __enter__(self):
        me = self

        def abandon(w, *x, **k):
            if me.left > 0:
                me.left -= 1
                raise Stall("only 30 abandonments of the 31 needed (lab: one place down)")
            return me.real(w, *x, **k)
        core.Wallet.abandon = abandon
        return self

    def __exit__(self, *a):
        core.Wallet.abandon = self.real

def pays(b, a, cr):
    try:
        return b.pay([{"payee": a.account, "amount": 100_000}], [cr]), None
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return None, type(e).__name__ + ": " + str(getattr(e, "why", e))

def t_outage(keep):
    lab, a, b, c = setup(P_of(keep=keep), 47 if keep else 48)
    cr = b.claimed(lab.credit(c, 0))
    h0 = dict(b.head)
    with MoveRound(lab), StallOnce():
        _, why = pays(b, a, cr)
    kept = len(getattr(b, "held_sent", {}))
    if not keep:
        check("outage_as_built", why is not None and "Stall" in why and kept == 0, f"{why}; kept {kept}")
        return
    cert, why2 = pays(b, a, cr)
    ok = (why is not None and "Stall" in why and kept == 1 and cert is not None and cert.spent_head() == h0
          and getattr(b, "accept_error", None) is None and not getattr(b, "held_sent", {}))
    check("outage_kept", ok, f"{why}; kept {kept}; next payment {why2 or 'paid'}")

def t_kept_outage():
    lab, a, b, c = setup(P_of(keep=True), 49)
    cr = b.claimed(lab.credit(c, 0))
    h0 = dict(b.head)
    k = core.FOLD_RELEASE_TRIES
    with MoveRound(lab, times=k + 1):
        _, w1 = pays(b, a, cr)
    with StallOnce():
        _, w2 = pays(b, a, cr)
    still = len(getattr(b, "held_sent", {}))
    cert, w3 = pays(b, a, cr)
    ok = (w1 and "Stall" in w1 and w2 and "Stall" in w2 and still == 1 and cert is not None
          and cert.spent_head() == h0 and getattr(b, "accept_error", None) is None
          and len(cert.folds[0].get("releases") or []) == k + 1)
    check("kept_outage", ok, f"{w1}; {w2}; still kept {still}; third payment {w3 or 'paid'}")

def t_switch():
    ok = []
    for kw in (dict(release_all_refusals=True), dict(release_keep_sent=True),
               dict(seed_table=True, fold_release=True, release_keep_sent=True),
               dict(seed_table=True, fold_release=True, round_release=True, release_all_refusals=1)):
        try:
            Params(**kw)
            ok.append(False)
        except ValueError:
            ok.append(True)
    ok += [Params().release_all_refusals is False, Params().release_keep_sent is False]
    check("switch", all(ok), ok)

def main():
    t_switch()
    tests = [lambda: t_first_reason(False), lambda: t_first_reason(True),
             lambda: t_fake("no_round_reason", fake_collect(whys=(OTHER, "seat-y: no"))),
             lambda: t_fake("holds_signature", fake_collect(
                 sig=True, whys=(OTHER, "seed_table: the new slot must be bought in the beacon's current round"))),
             t_keep_off, t_kept, t_kept_plain, lambda: t_outage(False), lambda: t_outage(True), t_kept_outage]
    for i, t in enumerate(tests):
        try:
            t()
        except Exception as ex:
            check(f"test{i}.error", False, f"{type(ex).__name__}: {ex}")
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"basis": "MEASURED (lab, one process)", "finding": "RoundRelease 1 and 2 (ecash2-formal 616cc88)",
                   "switches": "seed_preset c64 + fold_release + round_release + release_all_refusals / "
                               "release_keep_sent", "pass": n, "of": len(RES), "checks": RES, "m": M}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
