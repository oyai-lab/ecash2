import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset,
                         double_body_payer, owner_msg, owner_msg_of, owner_auth_ok, body_digest, deser, ser,
                         Certificate, with_carried_releases)

RES, T0, M = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_head_release_test.json")
SEATS = 320

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def J(on=True, **more):
    return Params(**seed_preset("c64", signers="v3933", payer_convict=True, head_convict=True,
                                head_release_check=on, **more))

def setup(P, seed):
    lab = Lab(P, seats=SEATS, seed=seed)
    a, b, c = lab.open_account("a", 50_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    return lab, a, b, c

def out(p, amount=1_000_000):
    return [{"payee": p.account, "amount": amount}]

def strip(cert, rd=True):
    s = deser(ser(cert))
    s.releases = None
    if not rd and isinstance(s.owner, dict):
        s.owner = {k: v for k, v in s.owner.items() if k != "rd"}
    return s

def t_params():
    check("params.off_by_default", Params().head_release_check is False)
    bad = []
    for kw in (dict(head_convict=False), dict(head_release_check=1)):
        try:
            Params(**seed_preset("c64", payer_convict=True, **dict(dict(head_convict=True, head_release_check=True),
                                                                   **kw)))
            bad.append(kw)
        except ValueError:
            pass
    check("params.needs_head_convict", not bad, bad)

def t_unchanged():
    got = []
    for on in (False, True):
        P = J(on)
        lab, a, b, c = setup(P, 11)
        x = a.sign_owner(a.build(out(b), [], epoch=lab.roster.current()))
        got.append((x.owner, owner_msg_of(P, x) == owner_msg(body_digest(x.body)), "rd" in x.owner))
    check("unchanged.no_release_same_owner_message", got[0][1] and got[1][1] and not got[0][2] and not got[1][2]
          and set(got[0][0]) == set(got[1][0]), "owner_msg(body digest), no rd, on and off")

def honest_pair(P, seed):

    lab, a, b, c = setup(P, seed)
    r = lab.roster
    x = a.sign_owner(a.build(out(b), [], epoch=r.current()))
    rel = a.abandon(x.body)
    y = a.build(out(c, 2_000_000), [], epoch=r.current())
    y.releases = [rel]
    a.sign_owner(y)
    return lab, a, b, c, x, y, rel

def t_asbuilt():
    P = J(False)
    lab, a, b, c, x, y, rel = honest_pair(P, 12)
    acct = a.head["account"]
    check("asbuilt.valid_release_exempts", double_body_payer(P, lab.roster, x, y) is None)
    check("asbuilt.stripped_honest_pair_convicts", double_body_payer(P, lab.roster, x, strip(y)) == acct,
          "the frame of model 34b, as found")
    z = deser(ser(y))
    z.releases = [{"body": x.body}]
    check("asbuilt.bare_release_exempts", double_body_payer(P, lab.roster, x, z) is None,
          "the escape of model 34b, as found")

def t_frame():
    P = J()
    lab, a, b, c, x, y, rel = honest_pair(P, 12)
    r = lab.roster
    check("frame.owner_signs_releases", "rd" in y.owner and owner_auth_ok(P, y) is None
          and owner_msg_of(P, y) != owner_msg(body_digest(y.body)))
    check("frame.valid_release_exempts", double_body_payer(P, r, x, y) is None)
    s1, s2 = strip(y), strip(y, rd=False)
    check("frame.stripped_no_evidence", double_body_payer(P, r, x, s1) is None and double_body_payer(P, r, x, s2)
          is None, "rd kept: releases missing; rd taken off too: the owner's signature fails")
    check("frame.stripped_owner_check", owner_auth_ok(P, s2) is not None and not core.releases_complete(P, s1))
    t = time.time()
    for _ in range(200):
        double_body_payer(P, r, x, y)
    M["double_body_payer_with_release_ms"] = round((time.time() - t) / 200 * 1000, 3)

def t_escape():
    for on in (True, False):
        P = J(on)
        lab, a, b, c = setup(P, 13)
        r = lab.roster
        acct = a.head["account"]
        x = a.collect(a.build(out(b), [], epoch=r.current()))
        y = a.build(out(c, 2_000_000), [], epoch=r.current())
        y.releases = [{"body": x.body}]
        a.sign_owner(y)
        offline = double_body_payer(P, r, x, y)
        why = refuses(lambda: a.collect(y))
        conv = acct in getattr(r, "convicted", {})
        if on:
            check("escape.bare_release_convicts", offline == acct and why is not None and conv, f"{why}; convicted {conv}")
        else:
            check("escape.off_as_built_escapes", offline is None and why is not None and not conv,
                  f"{why}; convicted {conv}")

def t_strip_path():
    P = J()
    lab, a, b, c = setup(P, 14)
    r = lab.roster
    acct = a.head["account"]
    x = a.collect(a.build(out(b), [], epoch=r.current()))
    y = a.build(out(c, 2_000_000), [], epoch=r.current())
    y.releases = [{"body": x.body}]
    a.sign_owner(y)
    s = strip(y)
    why = refuses(lambda: a.collect(s))
    check("strip_path.refused_nobody_convicted", why is not None and acct not in getattr(r, "convicted", {}), why)

def t_light():
    P = J()
    lab, a, b, c, x, y, rel = honest_pair(P, 15)
    yl = deser(ser(with_carried_releases(P, y.light(), y)))
    check("light.copy_keeps_releases", core.releases_complete(P, yl) and owner_auth_ok(P, yl) is None)
    check("light.copy_still_exempts", double_body_payer(P, lab.roster, x, yl) is None)
    off = J(False)
    check("light.off_copy_unchanged", ser(with_carried_releases(off, y.light(), y)) == ser(y.light()))

class MoveRound:

    def __init__(self, lab):
        self.lab, self.left, self.real = lab, 1, core.Wallet.collect

    def __enter__(self):
        me = self

        def collect(w, req, *a, **k):
            if me.left > 0 and w.roster is me.lab.roster:
                me.left -= 1
                w.roster.slot_wait(w.roster.slot_round() + 1)
            return me.real(w, req, *a, **k)
        core.Wallet.collect = collect
        return self

    def __exit__(self, *a):
        core.Wallet.collect = self.real

def t_round_release():
    P = J(True, fold_release=True, round_release=True)
    lab = Lab(P, seats=SEATS, seed=16)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay(out(b, 2_000_000))
    cr = b.claimed(lab.credit(c, 0))
    h0 = dict(b.head)
    t = time.time()
    with MoveRound(lab):
        y = b.pay(out(a, 100_000), [cr])
    M["round_release_payment_s"] = round(time.time() - t, 2)
    rels = (y.folds[0].get("releases") or []) if y.folds else []
    ok = (len(rels) == 1 and isinstance(y.owner, dict) and "rd" in y.owner and getattr(b, "accept_error", None) is None
          and b.head["index"] == h0["index"] + 1)
    check("round_release.paid_and_accepted", ok, f"releases {len(rels)}; rd {'rd' in (y.owner or {})}; "
                                                 f"accept {getattr(b, 'accept_error', None)}")
    if not rels:
        return
    x = Certificate(rels[0]["body"], {}, [], None, None)
    x.owner = b.owner_sign(owner_msg(body_digest(x.body)))
    r = lab.roster
    check("round_release.pair_convicts_nobody", double_body_payer(P, r, x, y) is None and
          b.head["account"] not in getattr(r, "convicted", {}))
    s = deser(ser(y))
    s.folds = [dict(f, releases=[]) for f in s.folds]
    check("round_release.stripped_no_evidence", double_body_payer(P, r, x, s) is None)

def t_honest():
    P = J()
    lab = Lab(P, seats=SEATS, seed=17)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    t = time.time()
    for _ in range(3):
        a.pay(out(b))
    M["three_payments_s"] = round(time.time() - t, 2)
    check("honest.three_payments_no_conviction", not lab.roster.convicted and a.head["index"] == 4,
          f"index {a.head['index']}")

def main():
    for t in (t_params, t_unchanged, t_asbuilt, t_frame, t_escape, t_strip_path, t_light, t_round_release, t_honest):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)", M)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "measured": M, "results": RES},
                  f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
