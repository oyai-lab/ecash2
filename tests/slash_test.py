import json, os, statistics, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core, slash
from ecash2.core import Lab, Params, Refused, burn

OUT, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f):
    try:
        f()
    except Refused as e:
        return True, e.why
    return False, "no refusal"

def P_(on=True, **kw):
    return Params(n=10, m=12, v=6, u=5, slash_hold=on, **kw)

def sigs(lab, n, seats):
    out = {}
    for s in seats:
        try:
            out[s] = slash.sign_refund(lab.net.checkers[s], lab.roster.hold, n)
        except Refused:
            pass
    return out

def wait_window(lab):
    lab.tick(lab.P.unbond_epochs + lab.P.refund_delay)

def main():

    lab = Lab(P_(False), seats=30, seed=5, stake=200 * D)
    check("1 off: no Hold; a burn as before", lab.roster.hold is None and
          burn(lab.roster, ["s00003"], epoch=0)["burned"] == 200 * D)
    lab = Lab(P_(), seats=30, seed=5, stake=200 * D)
    h, R = lab.roster.hold, lab.roster
    check("2 on: every seat's stake is a numbered deposit, paid in by the seat, held",
          len(h.deposits) == 30 and all(d["state"] == "held" and d["amount"] == 200 * D for d in h.deposits.values())
          and sorted(h.deposits) == list(range(30)))
    api = sorted(x for x in dir(h) if not x.startswith("_") and callable(getattr(h, x)))
    check("3 the Hold's only messages are burn and refund (sync follows the roster; the rest read)",
          api == ["burn", "deposit_of", "refund", "stake_total", "sync"], api)

    s = "s00004"
    k = R.bond_key[s]
    r = burn(R, [s], epoch=R.current())
    d = h.deposit_of(s, k)
    check("4 Z1: a burn on proof moves the deposit to the pool at once, no vote", d["state"] == "burned" and
          h.pool == 200 * D and r["burned"] == 200 * D, f"pool {h.pool / D:.0f} dollars")
    ok, why = refuses(lambda: h.refund(d["id"], s, {}))
    check("5 a burned deposit is never refunded", ok, why)

    s2 = "s00007"
    k2 = R.bond_key[s2]
    lab.eject([s2])
    d2 = h.deposit_of(s2, k2)
    dn = h.deposit_of(s2, R.bond_key[s2])
    check("6 a seat that changes holder: the old deposit closes, the new holder gets a new number",
          d2["closed"] == R.current() and dn["id"] != d2["id"] and dn["closed"] is None, f"{d2['id']} -> {dn['id']}")
    ok, why = refuses(lambda: h.refund(d2["id"], s2, sigs(lab, d2["id"], [c.seat for c in lab.checkers])))
    ok2, why2 = refuses(lambda: slash.sign_refund(lab.net.checkers["s00001"], h, d2["id"]))
    check("7 before the evidence window and delay have passed: no seat signs, no refund", ok and ok2, f"{why}; {why2}")
    wait_window(lab)
    every = [c.seat for c in lab.checkers if c.seat not in R.tombstoned]
    es = R.epoch_stake[R.current()]
    total = sum(es.values())
    order = sorted(every)
    two3 = []
    for x in order:
        if 3 * (sum(es[y] for y in two3) + es[x]) > 2 * total:
            break
        two3.append(x)
    ok, why = refuses(lambda: h.refund(d2["id"], s2, sigs(lab, d2["id"], two3)))
    check("8 two thirds of stake (not more) cannot refund", ok and 3 * sum(es[y] for y in two3) <= 2 * total, why)
    allsig = sigs(lab, d2["id"], every)
    ok, why = refuses(lambda: h.refund(d2["id"], "s00001", allsig))
    check("9 a refund goes only to the one who paid it in", ok, why)
    later = dict(d2, id=dn["id"])
    stale = {x: lab.net.checkers[x].sk.sign(slash.refund_msg(d2)).signature.hex() for x in every}
    lab.eject([s2])
    wait_window(lab)
    ok, why = refuses(lambda: h.refund(dn["id"], s2, stale))
    check("10 an old refund message never frees a later stake (it names the deposit, amount, recipient, closing)",
          ok and slash.refund_msg(later) != slash.refund_msg(d2), why)
    every = [c.seat for c in lab.checkers if c.seat not in R.tombstoned]
    paid = h.refund(d2["id"], s2, sigs(lab, d2["id"], every))
    check("11 Z1, Z2: an honest seat that left gets its own back with more than two thirds of stake",
          paid == 200 * D and h.deposits[d2["id"]]["state"] == "refunded", f"{paid / D:.0f} dollars")
    check("12 after a refund a burn moves nothing", h.burn([(s2, k2)]) == 0)

    lab = Lab(P_(), seats=30, seed=6, stake=200 * D)
    h, R = lab.roster.hold, lab.roster
    cheat = "s00011"
    kc = R.bond_key[cheat]
    lab.eject([cheat])
    dc = h.deposit_of(cheat, kc)
    wait_window(lab)
    every = sorted(c.seat for c in lab.checkers if c.seat not in R.tombstoned)
    es = R.epoch_stake[R.current()]
    total = sum(es.values())
    knowing, stake_k = [], 0
    for x in every:
        if 3 * stake_k >= total:
            break
        knowing.append(x)
        stake_k += es[x]
        lab.net.checkers[x].cases.add((cheat, kc))
    got = sigs(lab, dc["id"], every)
    ok, why = refuses(lambda: h.refund(dc["id"], cheat, got))
    check("13 Z2: evidence at seats with a third of the stake: the refund never forms", ok and
          not set(got) & set(knowing), f"{stake_k / total:.3f} of stake knows; {why}")
    r = burn(R, [cheat], epoch=dc["opened"])
    check("14 Z2: and the cheat still burns on proof after leaving", h.deposits[dc["id"]]["state"] == "burned",
          f"burned {r['burned'] / D:.0f} dollars")

    labr = Lab(P_(key_rotation=True), seats=24, seed=8, stake=200 * D)
    n0 = len(labr.roster.hold.deposits)
    labr.tick(2)
    check("15 with key rotation the deposits keep their numbers (one bond per holder)",
          len(labr.roster.hold.deposits) == n0 and all(d["closed"] is None for d in labr.roster.hold.deposits.values()),
          f"{n0} deposits")

    times = {}
    for on in (False, True):
        t = []
        for seed in range(3):
            labx = Lab(P_(on), seats=40, seed=20 + seed, stake=10 ** 12)
            a, b = labx.open_account("a", 50 * D), labx.open_account("b", 0)
            for _ in range(4):
                t0 = time.perf_counter()
                a.pay([{"payee": b.account, "amount": 1}])
                t.append(time.perf_counter() - t0)
        times[on] = statistics.median(t)
    check("16 a payment takes no longer with the Hold on (MEASURED, median of 12, lab)",
          times[True] <= times[False] * 1.15 + 0.005, f"on {times[True] * 1e3:.1f} ms, off {times[False] * 1e3:.1f} ms")

    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "slash_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    bad = [o for o in OUT if not o["pass"]]
    print(f"{len(OUT) - len(bad)} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
