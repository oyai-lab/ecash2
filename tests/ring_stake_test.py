import os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ring_prev_test import build
from ecash2.core import H, Lab, Params, Refused, Silent, signer_places, usd_up, body_rate

RESULTS, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def world(on, full=None):
    P = Params(n=5, m=7, v=5, u=4)
    P.ring_settle = True
    P.ring_stake = on
    if full is not None:
        P.fixes["full_value_at_risk"] = full
    L = Lab(P, seats=30, seed=17, stake=200_000 * D)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], [w.owner for w in ws], [w.last for w in ws]
    ring, bodies, vals = build(P, L, heads, owners, [500 * D] * 3)
    return P, L, ring, bodies, vals, prevs

def sign_all(P, L, ring, bodies, vals, prevs, skip=()):
    got = {}
    for i in range(len(bodies)):
        for s in signer_places(P, L.roster, bodies[i]["old_head"]):
            if s in skip:
                continue
            try:
                L.net.checkers[s].sign_ring(ring, bodies, vals, i, prev=prevs[i])
                got[(i, s)] = True
            except (Refused, Silent) as x:
                got[(i, s)] = str(x)
    return got

def main():

    P, L, ring, bodies, vals, prevs = world(False)
    got = sign_all(P, L, ring, bodies, vals, prevs)
    mine = H("claim", bodies[0]["old_head"]["account"], bodies[0]["old_head"]["index"])
    s0 = signer_places(P, L.roster, bodies[0]["old_head"])[0]
    check("off: every place signs its wire's ring body", all(v is True for v in got.values()), f"{len(got)} signatures")
    check("off: a place locks nothing for a ring body", mine not in L.net.checkers[s0].open)

    for full in (False, True):
        P, L, ring, bodies, vals, prevs = world(True, full)
        tag = f"on (full_value_at_risk {full})"
        got = sign_all(P, L, ring, bodies, vals, prevs)
        check(f"{tag}: every place signs", all(v is True for v in got.values()), f"{len(got)} signatures")
        b = bodies[0]
        o = b["old_head"]
        rate = body_rate(P, L.roster, b)
        want = usd_up(o["balance"] + o["fee_credit"] + sum(vals[0]), rate) if full else \
            usd_up(sum(x["amount"] for x in b["outputs"]), rate)
        mine = H("claim", o["account"], o["index"])
        locks = [L.net.checkers[s].open.get(mine) for s in signer_places(P, L.roster, o)]
        check(f"{tag}: every place of wire 0 locks what an ordinary body of the same figures locks",
              all(x == (want, b["new_head"]["epoch"] + P.fold_window) for x in locks), f"{locks[0]} vs {want}")
        if P.fixes["open_durable"]:
            c = L.net.checkers[signer_places(P, L.roster, o)[0]]
            check(f"{tag}: the lock is in the place's durable store with the claim", mine in c.mem.locked())
        again = L.net.checkers[signer_places(P, L.roster, o)[0]].sign_ring(ring, bodies, vals, 0, prev=prevs[0])
        check(f"{tag}: signing the same ring again locks nothing more",
              L.net.checkers[signer_places(P, L.roster, o)[0]].open.get(mine) == locks[0] and "sig" in again)

    P, L, ring, bodies, vals, prevs = world(True, False)
    o = bodies[0]["old_head"]
    s = signer_places(P, L.roster, o)[0]
    c = L.net.checkers[s]
    need = c.exposure(c._ring_lock(bodies[0])[0])
    L.roster.stake[s] = int(need) - 1
    try:
        c.sign_ring(ring, bodies, vals, 0, prev=prevs[0])
        r = "signed"
    except Silent as x:
        r = str(x)
    check("on: a place whose stake is short by one unit does not sign, and claims nothing",
          "stake fully locked" in r and c.mem.lookup(H("claim", o["account"], o["index"])) is None, r)
    L.roster.stake[s] = int(need) + 1
    try:
        c.sign_ring(ring, bodies, vals, 0, prev=prevs[0])
        r = "signed"
    except (Silent, Refused) as x:
        r = str(x)
    check("on: with enough stake the same place signs", r == "signed", r)
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed, {time.time() - T0:.0f} s")
    sys.exit(0 if all(RESULTS) else 1)

if __name__ == "__main__":
    main()
