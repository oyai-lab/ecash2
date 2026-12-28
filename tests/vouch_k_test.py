import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import core
from ecash2.core import (Certificate, Lab, Params, Refused, Stall, signer_places, sigs_ok, cert_valid,
                         valid_vouchers, valid_signers, false_proof_signers, vouch_window, vouch_msg, deser, ser,
                         burn)

RES = []
PROF = dict(n=15, m=17, v=7, u=5)

def check(name, ok, detail=""):
    RES.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (": " + detail if detail else ""), flush=True)

def P_(k, checkers=False):
    return Params(**PROF, vouch_k=k, vouch_checkers=checkers)

def lab_(P):
    return Lab(P, seats=120, seed=7)

class Count:

    def __init__(self):
        self.n, self.real = 0, core.Proof.check

    def __enter__(self):
        real = self.real

        def f(*a, **k):
            self.n += 1
            return real(*a, **k)
        core.Proof.check = staticmethod(f)
        return self

    def __exit__(self, *a):
        core.Proof.check = staticmethod(self.real)

def pay_round(P):
    lab = lab_(P)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    with Count() as n:
        c2 = b.pay([{"payee": a.account, "amount": 400_000}], [lab.credit(c, 0)])
    return lab, a, b, c, c2, n.n

def main():

    lab, a, b, c, c2, n_off = pay_round(Params(**PROF))
    check("off: payment and fold as before, no vouch field", sigs_ok(lab.P, lab.roster, c2) is None and
          not any("vouch" in x for x in c2.sigs.values()), f"proof checks {n_off}")

    lab, a, b, c, c2, n_on = pay_round(P_(3))
    P, places = lab.P, signer_places(lab.P, lab.roster, c2.body["old_head"])
    vv = valid_vouchers(P, lab.roster, c2)
    check("on: payment with a fold certified, K vouches", sigs_ok(P, lab.roster, c2) is None and len(vv) == 3,
          f"vouchers {vv}")
    check("on: the vouchers are the first K places of the drawn order", vv == places[:3])
    check("on: credit folded on and the chain checks", cert_valid(P, lab.roster, c2) is None and
          cert_valid(P, lab.roster, b.last) is None)

    lab3, *_, n_chk = pay_round(P_(3, checkers=True))
    check("proof checks per payment fall (MEASURED)", n_on < n_off and n_chk < n_on,
          f"off {n_off}, K=3 {n_on}, K=3 with vouch_checkers {n_chk}")

    bare = deser(ser(c2))
    for x in bare.sigs.values():
        x.pop("vouch", None)
    check("no vouches: refused", "vouches" in (sigs_ok(P, lab.roster, bare) or ""), sigs_ok(P, lab.roster, bare))

    far = places[6]
    odd = deser(ser(c2))
    for s in vv:
        odd.sigs[s].pop("vouch")
    sk = lab.net.checkers[far].sk
    if far in odd.sigs:
        odd.sigs[far]["vouch"] = sk.sign(vouch_msg(odd.digest(), far)).signature.hex()
    check("a vouch outside the window is not counted", valid_vouchers(P, lab.roster, odd) == [])
    wrong = deser(ser(c2))
    s0 = vv[0]
    wrong.sigs[s0]["vouch"] = lab.net.checkers[s0].sk.sign(vouch_msg(b"\0" * 32, s0)).signature.hex()
    check("a vouch on another body is not counted", s0 not in valid_vouchers(P, lab.roster, wrong))

    lab6 = lab_(P_(3))
    a6, b6 = lab6.open_account("a", 5_000_000), lab6.open_account("b", 0)
    pl6 = signer_places(lab6.P, lab6.roster, a6.head)
    req = a6.sign_owner(a6.build([{"payee": b6.account, "amount": 1}], []))
    try:
        lab6.net.checkers[pl6[10]].sign(req, vouch=True)
        ok = False
    except Refused as e:
        ok = "vouching place" in e.why
    check("outside the window: asked to vouch, refuses", ok)
    r = lab6.net.checkers[pl6[10]].sign(req)
    check("outside the window: signs for uniqueness only, no vouch", "vouch" not in r)

    lab7 = lab_(P_(3))
    a7, b7 = lab7.open_account("a", 5_000_000), lab7.open_account("b", 0)
    pl7 = signer_places(lab7.P, lab7.roster, a7.head)
    lab7.set_behavior([pl7[1]], "silent")
    c7 = a7.pay([{"payee": b7.account, "amount": 1_000_000}])
    v7 = valid_vouchers(lab7.P, lab7.roster, c7)
    check("one silent voucher: replaced by the next window place", sigs_ok(lab7.P, lab7.roster, c7) is None and
          v7 == [pl7[0], pl7[2], pl7[3]], f"{v7}")

    lab8 = lab_(P_(3))
    a8, b8 = lab8.open_account("a", 5_000_000), lab8.open_account("b", 0)
    pl8 = signer_places(lab8.P, lab8.roster, a8.head)
    lab8.set_behavior(pl8[:2], "silent")
    c8 = lab8.net.checkers[pl8[2]]
    real8 = c8.sign
    c8.sign = lambda req, for_node=None, vouch=False: {k: v for k, v in real8(req, for_node, vouch).items()
                                                       if k != "vouch"}
    try:
        a8.pay([{"payee": b8.account, "amount": 1_000_000}])
        ok, why = False, "certified"
    except (Stall, Refused) as e:
        ok, why = "vouches" in str(e), str(e)
    check("two window places silent and one that will not vouch: stalls for vouches", ok, why)

    for chk in (False, True):
        lab9 = lab_(P_(3, checkers=chk))
        al, bo = lab9.open_account("alice", 5_000_000), lab9.open_account("bob", 0)
        c9 = al.pay([{"payee": bo.account, "amount": 1_000_000}])
        pl9 = signer_places(lab9.P, lab9.roster, bo.head)
        lab9.set_behavior(pl9[:3], "rotten")
        f = bo.claimed(lab9.credit(c9, 0))
        fa = bo.approvals(f, bo.bind([], [f, f]))
        try:
            cert = bo.collect(bo.build([], [fa, fa]))
        except Exception as e:
            check(f"K rotten vouchers (vouch_checkers {chk}): double fold collected", False, repr(e))
            continue
        named = false_proof_signers(lab9.P, lab9.roster, cert) or []
        check(f"K rotten vouchers (vouch_checkers {chk}): double fold certified by the signers (residual, on purpose)",
              sigs_ok(lab9.P, lab9.roster, cert) is None)
        check(f"K rotten vouchers (vouch_checkers {chk}): evidence names exactly the vouchers",
              sorted(named) == sorted(pl9[:3]), f"{named}")
        vps = core.verifier_places(lab9.P, lab9.roster, cert.spent_head())
        acc = 0
        for s in vps:
            try:
                lab9.net.checkers[s].accept(cert)
                acc += 1
            except Refused:
                pass
        if chk:
            check("vouch_checkers on: verifiers accept it too (residual, on purpose)", acc == len(vps), f"{acc}")
        else:
            check("vouch_checkers off: verifiers refuse it (they rerun the folds)", acc == 0, f"{acc}")
        rep = burn(lab9.roster, named, 0)
        check(f"burn (vouch_checkers {chk}): the vouchers lose their stake, the honest signers keep theirs",
              all(lab9.roster.stake.get(x, 0) == 0 for x in named) and
              all(lab9.roster.stake.get(x, 0) > 0 for x in pl9[3:15]))

    print(f"\n{sum(RES)} of {len(RES)} passed")
    return all(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
