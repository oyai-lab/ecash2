import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, TotalsRecord, confession_ok, digest_confession_ok)

RESULTS = []
SMALL = dict(n=5, m=7, v=5, u=4)

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def world():
    P = Params(**SMALL, stated_totals=True, totals_blind=True)
    lab = Lab(P, seats=12, seed=5, stake=2_000_000_000)
    return P, lab, lab.open_account("alice", 50_000_000), lab.open_account("bob", 0)

def publish_all(lab, rec, ep=None):
    for c in lab.net.checkers.values():
        c.publish_totals(rec, ep)

def text_of(x) -> str:
    def norm(o):
        if isinstance(o, dict):
            return {str(norm(k)): norm(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [norm(v) for v in o]
        return o.hex() if isinstance(o, bytes) else o
    return json.dumps(norm(x), default=str)

def main():
    t0 = time.time()
    P, lab, a, b = world()
    certs = [a.pay([{"payee": b.account, "amount": 100_000 * (i + 1)}]) for i in range(6)]
    ep = lab.roster.current()

    rec0 = TotalsRecord(P, lab.roster, blind=False)
    publish_all(lab, rec0, ep)
    heads = [c.body["new_head"]["balance"] for c in certs]
    seen0 = text_of(rec0.public())
    check("not blind (as before): the public rows hold the bodies (a payer's new head can be read)",
          any(f'"balance": {h}' in seen0 or f'"balance":{h}' in seen0 for h in heads))

    rec = TotalsRecord(P, lab.roster)
    publish_all(lab, rec, ep)
    pub = rec.public()
    seen = text_of(pub)
    n_rows = sum(len(v) for v in pub.values())
    check("blind: rows published", n_rows > 0, f"{n_rows} rows from {len(pub)} keys")
    check("blind: no row names an account, a head or an output",
          a.account not in seen and b.account not in seen and "balance" not in seen and "outputs" not in seen)
    check("blind: each public row is (total, epoch, key epoch, digest, signature) only",
          all(len(r) == 5 and isinstance(r[3], str) and len(r[3]) == 64 for v in pub.values() for r in v.values()))
    check("blind, honest epoch: no seat caught, in public or sealed", not rec.caught(),
          f"{len(rec.public_confessions)} public, {len(rec.confessions)} sealed")

    liar = sorted(certs[0].sigs)[0]
    lab.net.checkers[liar].total_hook = lambda t: 50_000
    for _ in range(12):
        c = a.pay([{"payee": b.account, "amount": 50_000}])
        if liar in c.sigs:
            break
    rec2 = TotalsRecord(P, lab.roster)
    publish_all(lab, rec2, lab.roster.current())
    pubc = [cf for cf in rec2.public_confessions if cf[0] == liar]
    check("blind: an understating seat is caught in public, the confession checks from digests alone",
          pubc and all(digest_confession_ok(P, lab.roster, cf) for cf in pubc), f"{len(pubc)} public confessions")
    check("blind: no honest seat is named", not ({cf[0] for cf in rec2.public_confessions + rec2.confessions} - {liar}))
    cf = pubc[0] if pubc else (liar, [])
    check("blind: a public confession names no body, account or amount",
          a.account not in text_of(cf) and "outputs" not in text_of(cf))
    forged = (cf[0], [cf[1][0], (cf[1][1][0], cf[1][1][1], cf[1][1][2], cf[1][0][3])]) if pubc else None
    check("blind: a confession with a signature moved to another row does not check",
          forged is not None and not digest_confession_ok(P, lab.roster, forged))

    P3, lab3, a3, b3 = world()
    for i in range(3):
        a3.pay([{"payee": b3.account, "amount": 100_000}])
    liar3 = None
    last = {}

    def creep(t, seat):
        v = last.get(seat, 0) + 1 if seat in last else t
        last[seat] = v
        return v
    for c in lab3.net.checkers.values():
        if liar3 is None:
            liar3 = c.seat
            c.total_hook = lambda t, s=c.seat: creep(t, s)
    for i in range(12):
        a3.pay([{"payee": b3.account, "amount": 200_000}])
    rec3 = TotalsRecord(P3, lab3.roster)
    publish_all(lab3, rec3, lab3.roster.current())
    sealed = [x for x in rec3.confessions if x[0] == liar3]
    public3 = [x for x in rec3.public_confessions if x[0] == liar3]
    check("blind: a seat creeping up by one unit is not caught by the public floor-free rule", not public3,
          f"{len(public3)} public")
    check("blind: it is caught on the sealed bodies, and that confession checks (for the consortium)",
          sealed and all(confession_ok(P3, lab3.roster, x) for x in sealed), f"{len(sealed)} sealed")
    check("blind: a sealed confession is not in the public rows", a3.account not in text_of(rec3.public()))

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed, {time.time() - t0:.0f} s")
    sys.exit(0 if all(RESULTS) else 1)

if __name__ == "__main__":
    main()
