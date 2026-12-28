import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from dataclasses import replace
from ecash2 import ring as rg, strike
from ecash2.core import Lab, Params, Refused, Silent, Stall, head_digest, lapse_cert_ok, signer_places

OUT, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail if not ok else ''}", flush=True)

def refuses(f, tag):
    try:
        f()
    except (Refused, Silent, Stall) as e:
        return tag in str(e), str(e)
    return False, "no refusal"

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def world(rot=False, on=True, seed=31):
    P = Params(n=5, m=7, v=5, u=4, key_rotation=rot, ring_settle=True, strike=True, strike_lapse=on, strike_draw=20,
               strike_need=11, strike_gap=0.0)
    L = Lab(P, seats=30, seed=seed, stake=200_000 * D)
    clk = Clock()
    book = strike.StrikeBook(P, L.roster, clock=clk, sleep=clk.sleep)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob")]
    return P, L, book, ws

def sigs_of(L, P, pw, now):
    got = {}
    for s in signer_places(P, L.roster, pw["head"]):
        try:
            got[s] = L.net.checkers[s].sign_lapse(pw, now)
        except (Silent, Refused):
            pass
    return got

def run(rot):
    tag = "rotation on" if rot else "rotation off"
    P, L, book, (a, b) = world(rot)
    R = L.roster
    L.tick(1)
    e = R.current()
    head, prev = a.head, a.last
    kw = {"epoch": e} if rot else {}
    pw = dict(rg.post_pending_open(head, [(b.account, 5 * D)], e, **kw), head=head)
    pw2 = dict(rg.post_pending_open(head, [(b.account, 6 * D)], e, **kw), head=head)
    auth = rg.authorize_lapse(a.owner, pw)
    places = signer_places(P, R, head)
    silent = places[-4:]
    L.set_behavior(silent, "silent")
    L.tick(1)
    now = R.current()
    got = sigs_of(L, P, pw, now)
    why = lapse_cert_ok(P, R, pw, head, got)
    check(f"{tag}: four of seven places silent: the lapse has 3 of 5 and does not hold", why and "only 3" in why, why)
    ok, d = refuses(lambda: book.open_lapse_request(pw, None, prev, silent[0], places.index(silent[0])), "owner")
    check(f"{tag}: no case without the owner's ask", ok, d)
    ok, d = refuses(lambda: book.open_lapse_request(pw, rg.authorize_lapse(b.owner, pw), prev, silent[0],
                                                    places.index(silent[0])), "owner")
    check(f"{tag}: no case on another owner's ask", ok, d)
    ok, d = refuses(lambda: book.open_lapse_request(pw, auth, prev, silent[0], places.index(silent[0]) - 1), "does not hold")
    check(f"{tag}: no case naming a place the node does not hold", ok, d)
    e0 = R.current()
    out = strike.fill_lapse(a, book, pw, auth, prev, got, now)
    check(f"{tag}: fill_lapse strikes two silent places, in place order", sorted(out) == sorted(silent[:2]), out)
    check(f"{tag}: both burned; epochs opened", all(n in R.tombstoned for n in out) and R.current() > e0,
          f"{e0} -> {R.current()}")
    check(f"{tag}: the replacements hold no place of the head", not (set(out.values()) & set(places)), out)
    dg = rg.lapse_digest(rg.wire_fields(pw))
    check(f"{tag}: the slot is recorded paid for the lapse's digest", book.paid.get(head_digest(head)) == dg)
    why = lapse_cert_ok(P, R, pw, head, got)
    check(f"{tag}: the lapse holds with the two replacements counted", why is None, why)
    Poff = replace(P, strike_lapse=False)
    why = lapse_cert_ok(Poff, R, pw, head, got)
    check(f"{tag}: switch off: the same signatures do not make the lapse", why and "only 3" in why, why)
    twice = dict(got)
    for s in list(twice):
        if s in places and s not in out:
            del twice[s]
            break
    why = lapse_cert_ok(P, R, pw, head, twice)
    check(f"{tag}: a place dropped: 2 places and 2 replacements are 4 of 5, refused", why is not None, why)
    n0 = sorted(out)[0]
    y0 = out[n0]
    ok, d = refuses(lambda: L.net.checkers[y0].sign_lapse(pw2, R.current(), for_node=n0), "(R)")
    check(f"{tag}: R: the replacement refuses the lapse of another wire of the same head", ok, d)
    stranger = next(s for s in L.net.checkers if s not in places and s not in out.values() and s not in R.tombstoned)
    ok, d = refuses(lambda: L.net.checkers[stranger].sign_lapse(pw, R.current(), for_node=n0), "(R)")
    check(f"{tag}: a seat that is not the replacement cannot sign for the struck place", ok, d)
    ok, d = refuses(lambda: L.net.checkers[y0].sign_lapse(pw, R.current(), for_node=silent[3]), "not struck")
    check(f"{tag}: a replacement cannot sign for a place not struck in this slot", ok, d)
    keep = L.net.checkers[y0].P
    L.net.checkers[y0].P = Poff
    ok, d = refuses(lambda: L.net.checkers[y0].sign_lapse(pw, R.current(), for_node=n0), "strike_lapse is off")
    L.net.checkers[y0].P = keep
    check(f"{tag}: switch off at the Checker: no replacement signature", ok, d)
    L.set_behavior([silent[3]], "honest")
    ok, d = refuses(lambda: L.net.checkers[silent[3]].sign_lapse(pw2, R.current()), "(O)")
    check(f"{tag}: O: a place never asked refuses the lapse of another wire once this one is recorded", ok, d)
    again = L.net.checkers[y0].sign_lapse(pw, R.current(), for_node=n0)
    check(f"{tag}: asked again, the replacement gives the same signature", again == got[y0])

    P2, L2, book2, (a2, b2) = world(rot, seed=37)
    e2 = L2.roster.current()
    pw3 = dict(rg.post_pending_open(a2.head, [(b2.account, 5 * D)], e2, **({"epoch": e2} if rot else {})), head=a2.head)
    pl3 = signer_places(P2, L2.roster, a2.head)
    ok, d = refuses(lambda: book2.open_lapse_request(pw3, rg.authorize_lapse(a2.owner, pw3), a2.last, pl3[0], 0),
                    "deadline")
    check(f"{tag}: no case before the wire's deadline has passed", ok, d)
    P3, L3, book3, (a3, b3) = world(rot, on=False, seed=37)
    pw4 = dict(rg.post_pending_open(a3.head, [(b3.account, 5 * D)], 0, **({"epoch": 0} if rot else {})), head=a3.head)
    ok, d = refuses(lambda: book3.open_lapse_request(pw4, rg.authorize_lapse(a3.owner, pw4), a3.last,
                                                     signer_places(P3, L3.roster, a3.head)[0], 0), "strike_lapse is off")
    check(f"{tag}: switch off at the book: no case", ok, d)

def main():
    run(False)
    run(True)
    npass = sum(o["pass"] for o in OUT)
    print(f"{npass} of {len(OUT)} pass, {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_lapse_test.json"), "w") as f:
        json.dump({"pass": npass, "of": len(OUT), "seconds": round(time.time() - T0, 1), "checks": OUT}, f, indent=1)
    sys.exit(0 if npass == len(OUT) else 1)

if __name__ == "__main__":
    main()
