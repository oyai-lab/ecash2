import json, os, statistics, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, consume_burn, consume_conflict_signers, consume_quorum_ok,
                         credit_nullifier, fold_binding, binding_digest, signer_places, verifier_places)

OUT, T0 = [], time.time()
PROF = dict(n=15, m=17, v=20, u=16)

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

class Asked:

    def __enter__(self):
        self.n, self.real = 0, core.Checker.defenses
        me = self

        def f(chk, *a, **k):
            me.n += 1
            return me.real(chk, *a, **k)
        core.Checker.defenses = f
        return self

    def __exit__(self, *a):
        core.Checker.defenses = self.real

def lawful(P, seed=7):

    lab = Lab(P, seats=80, seed=seed)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    stale = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    fa = bob.approvals(cr, fold_binding(P, bob.head, binding_digest(stale)))
    rel = bob.abandon(stale)
    new = bob.pay([], [dict(cr, releases=[rel])])
    return lab, c, fa["consume"], new.folds[0]["consume"]

def double_use(P, seed=9):

    lab = Lab(P, seats=80, seed=seed)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.set_behavior(signer_places(P, lab.roster, c.spent_head()) + verifier_places(P, lab.roster, c.spent_head()),
                     "rotten")
    cr = bob.claimed(lab.credit(c, 0))
    b1 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    b2 = bob.build([{"payee": alice.account, "amount": 20_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, binding_digest(b1)))["consume"]
    qb = bob.approvals(cr, fold_binding(P, bob.head, binding_digest(b2)))["consume"]
    return lab, c, qa, qb

def main():
    ok = False
    try:
        Params(**PROF, release_carried=True, strike=True, strike_vouch=True)
    except (ValueError, TypeError) as e:
        ok = "release_carried" in str(e)
    check("1 release_carried with strike_vouch: refused (the strike path is OPEN)", ok)

    P0 = Params(**PROF)
    lab, c, qa, qb = lawful(P0)
    with Asked() as a:
        r = consume_burn(P0, lab.roster, lab.net, c, 0, qa, qb, defense=None)
    check("2 off: a lawful release is excused by asking the named seats (the hearing)",
          r["excused"] and "rel" not in qb and a.n > 0, f"{len(r['named'])} named, {a.n} seats asked")

    P = Params(**PROF, release_carried=True)
    lab, c, qa, qb = lawful(P)
    nul = credit_nullifier(c, 0, P)
    check("3 on: the second quorum carries its release and every approval signed it",
          isinstance(qb.get("rel"), list) and len(qb["rel"]) == 1 and "rel" not in qa and
          consume_quorum_ok(P, lab.roster, c, nul, qb, qb["consumer"], bytes.fromhex(qb["consumer_head"])) is None)
    with Asked() as a:
        named = consume_conflict_signers(P, lab.roster, c, 0, qa, qb)
        r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb, defense=None)
    check("4 on: the proof is complete in itself: excused with nobody asked, no defense period",
          named is None and r["excused"] and r["burned"] == 0 and a.n == 0, f"{a.n} seats asked")
    stripped = {k: v for k, v in qb.items() if k != "rel"}
    bad = consume_quorum_ok(P, lab.roster, c, nul, stripped, qb["consumer"], bytes.fromhex(qb["consumer_head"]))
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, stripped, defense=None)
    check("5 on: the release stripped from a copy: its aggregate fails, so it is no evidence and nobody burns",
          bad is not None and r2["burned"] == 0, bad)

    lab, c, qa, qb = double_use(P)
    start = lab.roster.current()
    with Asked() as a:
        r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb, defense=None)
    check("6 on: two folds with no release: burned at once, nobody asked, within the epoch the evidence came",
          not r["excused"] and r["burned"] > 0 and len(r["named"]) >= 2 * P.n - P.m and a.n == 0,
          f"{len(r['named'])} named, {r['burned'] / 1e6:.0f} dollars to the pool, epoch {start}")
    labo, co, qao, qbo = double_use(Params(**PROF))
    with Asked() as a:
        ro = consume_burn(labo.P, labo.roster, labo.net, co, 0, qao, qbo, defense=None)
    check("7 control, off: the same double use waits on the hearing (seats asked, burn deferred or decided after)",
          a.n > 0, f"{a.n} seats asked; burned {ro.get('burned', 0) / 1e6:.0f} dollars at once")

    lab2, c2, qa2, qb2 = lawful(P, seed=11)
    lab, c, qa, qb = double_use(P, seed=13)
    forged = dict(qb, rel=qb2["rel"])
    nul = credit_nullifier(c, 0, P)
    fbad = consume_quorum_ok(P, lab.roster, c, nul, forged, forged["consumer"], bytes.fromhex(forged["consumer_head"]))
    still = consume_conflict_signers(P, lab.roster, c, 0, qa, qb)
    check("8 on: a release of another credit pasted into a quorum: that copy fails its aggregate (no approval signed "
          "it), and the true quorums still name the double signers", fbad is not None and still and
          len(still) >= 2 * P.n - P.m, f"{fbad}; {len(still or [])} named")

    times = {}
    for on in (False, True):
        t = []
        for seed in range(3):
            labx = Lab(Params(**PROF, release_carried=on), seats=60, seed=30 + seed, stake=10 ** 12)
            a_, b_ = labx.open_account("a", 50_000_000), labx.open_account("b", 0)
            cx = a_.pay([{"payee": b_.account, "amount": 1_000_000}])
            t0 = time.perf_counter()
            b_.pay([], [labx.credit(cx, 0)])
            t.append(time.perf_counter() - t0)
        times[on] = statistics.median(t)
    check("9 a fold of an ordinary credit takes no longer with the switch on (MEASURED, median of 3, lab)",
          times[True] <= times[False] * 1.15 + 0.01, f"on {times[True] * 1e3:.0f} ms, off {times[False] * 1e3:.0f} ms")

    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "release_carried_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    bad = [o for o in OUT if not o["pass"]]
    print(f"{len(OUT) - len(bad)} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
