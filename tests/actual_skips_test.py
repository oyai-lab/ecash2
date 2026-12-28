import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import Certificate, DoubleSpendCaught, Refused, Params, signer_places, cert_valid, valid_signers
import attacks as A

RES = []

def check(name, ok, detail=""):
    RES.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (": " + detail if detail else ""), flush=True)

def counting(lab):
    n = [0]
    real = lab.net.query

    def q(*a, **k):
        n[0] += 1
        return real(*a, **k)
    lab.net.query = q
    return n

def P_(on):
    return Params(**A.PROFILE, actual_skips=on)

def honest_count(on):
    P = P_(on)
    lab = A.lab_for(P, seats=120)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    n = counting(lab)
    cert = a.pay([{"payee": b.account, "amount": 1_000_000}])
    return n[0], len(cert.sigs), P

def one_silent(on):

    P = P_(on)
    lab = A.lab_for(P, seats=120)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    places = signer_places(P, lab.roster, a.head)
    lab.set_behavior([places[3]], "silent")
    n = counting(lab)
    cert = a.pay([{"payee": b.account, "amount": 1_000_000}])
    return n[0], cert, places

def hidden_by_empty_request(on):

    P = P_(on)
    lab = A.lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    places = signer_places(P, lab.roster, alice.head)
    lab.set_behavior(places, "rotten")
    h = places[10]
    lab.net.checkers[h].behavior = "honest"
    g = places[20:20 + A.few(P)]
    lab.set_behavior(g, "silent")
    with A.all_replies(P):
        a = A.fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    assert h in a.sigs
    lab.set_behavior(g, "honest")
    b = alice.build([{"payee": carol.account, "amount": 1_000_000}], [])
    alice.sign_owner(b)
    try:
        for s in places:
            if s == h or len(valid_signers(P, lab.roster, b, places)) >= P.n:
                continue
            empty = Certificate(b.body, {}, [], b.prev, b.folds, b.accept, b.owner, b.releases)
            b.sigs[s] = lab.net.checkers[s].sign(empty)
        return cert_valid(P, lab.roster, b) is None
    except (DoubleSpendCaught, Refused):
        return False

if __name__ == "__main__":
    q_off, s_off, P = honest_count(False)
    q_on, s_on, _ = honest_count(True)
    check("honest payment, switch off: every signer asks every earlier place", q_off == P.n * (P.n - 1) // 2,
          f"{q_off} skip queries (n(n-1)/2 = {P.n * (P.n - 1) // 2}), {s_off} signatures")
    check("honest payment, switch on: no place skipped, no skip query", q_on == 0 and s_on >= P.n,
          f"{q_on} skip queries, {s_on} signatures")
    q1, cert, places = one_silent(True)
    later = sum(1 for s in cert.sigs if places.index(s) >= P.n)
    check("one silent place, switch on: named skipped by the wallet, asked by each signer of a later round only",
          places[3] in cert.skips and q1 == later >= 1, f"{q1} skip queries, {later} signers asked after the first round")
    for on in (True, False):
        ok, detail = A.rotten_next_hides_skip(P_(on))
        check(f"attack 'rotten next checker hides a skipped signature', switch {'on' if on else 'off'}: caught",
              not ok, detail)
        ok, detail = A.junk_entry_hides_skip(P_(on))
        check(f"attack 'junk entry hides a skipped place', switch {'on' if on else 'off'}: caught", not ok, detail)
    r_on, r_off = hidden_by_empty_request(True), hidden_by_empty_request(False)
    check("residual (OPEN): empty requests hide h with the switch on; caught with it off",
          r_on and not r_off, f"switch on: copy b {'certified' if r_on else 'refused'}; "
                              f"switch off: copy b {'certified' if r_off else 'refused'}")
    print(f"{sum(RES)} of {len(RES)} pass")
    sys.exit(0 if all(RES) else 1)
