import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, accept_msg, check_epoch, key_epoch, signer_places,
                         verifier_places)
from ecash2 import gf_stage1 as s1

RESULTS = []
D = 1_000_000
BASE = dict(n=5, m=7, v=5, u=4, hidden_amounts=True, profile="banknote")
UPPER = 200 * D

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def lab(P, seed):
    L = Lab(P, seats=30, seed=seed, stake=200_000 * D)
    g = s1.GFNet(L)
    return L, g, L.open_account("payee", 0)

def acc_under(R, e, cert):
    good = 0
    for s, sig in (cert.accept or {}).items():
        try:
            R.key(e, s).verify(accept_msg(cert.digest()), bytes.fromhex(sig))
            good += 1
        except Exception:
            pass
    return good

def main():
    t0 = time.time()
    P = Params(key_rotation=True, **BASE)

    L, g, b = lab(P, 11)
    R = L.roster
    L.tick()
    a = L.open_account("a", 600 * D)
    cert, r = s1.pay(L, g, a, [{"payee": b.account, "amount": UPPER}])
    ne = key_epoch(L.P, R, cert.body)
    check("A: stage one applies and the payment is accepted in its own epoch", r["applies"] and r["accepted"] and
          s1.acceptance_ok(L.P, R, g, cert) is None, str(r.get("why")))
    check("A: acceptances under the key of ne", acc_under(R, ne, cert) >= L.P.u)

    a = L.open_account("a2", 600 * D)
    e_sign = R.current()
    cert, r = s1.pay(L, g, a, [{"payee": b.account, "amount": UPPER}], hold=lambda: L.tick())
    ne = key_epoch(L.P, R, cert.body)
    check("B: signed in ne, now ne + 1", ne == e_sign and R.current() == ne + 1)
    check("B: opened in ne + 1, inside the key's two epochs: accepted with both signatures",
          r["accepted"] and r["confirmed"] >= L.P.u and s1.acceptance_ok(L.P, R, g, cert) is None, str(r.get("why")))
    check("B: the acceptances verify under the key of ne and not the newest key",
          acc_under(R, ne, cert) >= L.P.u and acc_under(R, ne + 1, cert) == 0)
    v = verifier_places(L.P, R, cert.spent_head())[0]
    check("B: the Guy Fawkes legs check at a verifier in ne + 1", len(g.check_at_accept(v, cert)) >= L.P.n)

    a = L.open_account("a3", 600 * D)
    e_sign = R.current()
    cert, r = s1.pay(L, g, a, [{"payee": b.account, "amount": UPPER}], hold=lambda: L.tick(2))
    ne = key_epoch(L.P, R, cert.body)
    check("C: signed in ne, now ne + 2", ne == e_sign and R.current() == ne + 2)
    check("C: opened after the overlap's end: not accepted", not r.get("accepted") and cert.accept is None,
          str(r.get("why"))[:100])
    check("C: no Guy Fawkes leg counts at any verifier once ne's keys are past their two epochs",
          all(not g.check_at_accept(v, cert) for v in verifier_places(L.P, R, cert.spent_head())))
    check("C: no seat can sign an acceptance under ne's key", acc_under(R, ne, cert) == 0)

    L, g, b = lab(P, 13)
    R = L.roster
    L.tick()
    w = L.open_account("d0", 600 * D)
    places = signer_places(L.P, R, w.head)
    target = places[0]
    he = check_epoch(L.P, R, w.head)
    L.eject([target])
    cert, r = s1.pay(L, g, w, [{"payee": b.account, "amount": UPPER}])
    ne = key_epoch(L.P, R, cert.body)
    check("D: ne is the epoch after the head's, and the place changed holder", ne == he + 1 and
          g.key_at(target, ne) != g.key_at(target, he))
    check("D: the place that changed holder does not sign for the head in flight", target not in cert.sigs)
    check("D: the payment is accepted with the other places", r["accepted"] and
          s1.acceptance_ok(L.P, R, g, cert) is None, str(r.get("why")))
    vs = verifier_places(L.P, R, cert.spent_head())
    check("D: every counted leg is on its holder's chain for ne",
          all(g.key_at(s, ne) == g.key_at(s, he) for s in cert.sigs) and
          all(len(g.check_at_accept(v, cert)) >= L.P.n for v in vs if v != target))

    L, g, b = lab(Params(**BASE), 17)
    R = L.roster
    a = L.open_account("a", 600 * D)
    cert, r = s1.pay(L, g, a, [{"payee": b.account, "amount": UPPER}])
    check("E: off, accepted", r["accepted"] and s1.acceptance_ok(L.P, R, g, cert) is None)
    a = L.open_account("a2", 600 * D)
    cert, r = s1.pay(L, g, a, [{"payee": b.account, "amount": UPPER}], hold=lambda: L.tick())
    check("E: off, opened one epoch later: accepted", r["accepted"], str(r.get("why")))

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass ({time.time() - t0:.0f} s)")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
