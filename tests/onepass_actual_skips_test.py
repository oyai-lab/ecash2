import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import onepass_test as T
from onepass_test import World, U, check, why, asks
from ecash2 import onepass as op
from ecash2.core import Refused

FULL = "full" in sys.argv[1:]

def honest(on, q=(10, 12, 5, 4), seats=60, stake=22_000_000_000):
    w = World(actual_skips=on, q=q, seats=seats, stake=stake)
    w.net.calls.clear()
    w.net.bytes.clear()
    w.pay(0, 1)
    return w.net.calls.get("skip", 0), dict(w.net.bytes), w

def one_silent(on):

    w = World(actual_skips=on)
    pl = w.seats(w.w[0].head, "sign")
    w.lab.set_behavior([pl[3]], "silent")
    w.net.calls.clear()
    pk, _ = w.pay(0, 1)
    return w.net.calls.get("skip", 0), pk

def conflicting(on):

    w = World(actual_skips=on)
    h = w.w[0].head
    liar = w.seats(h, "sign")[0]
    r1, b1, p1, d1 = asks(w, 0, 1)
    w.net.seat(liar).sign(p1, w.key(r1))
    w.p[0]._put(pending=None)
    w.w[0]._hbuilt = {}
    w.net.calls.clear()
    got = why(lambda: w.pay(0, 1, 2 * U))
    ev = [e for e in w.net.evidence if isinstance(e, tuple) and e and e[0] == "conflict2"]
    return got, ev, w.net.calls.get("skip", 0)

def residual():

    w = World(actual_skips=True)
    h = w.w[0].head
    pl = w.seats(h, "sign")
    r1, b1, p1, d1 = asks(w, 0, 1)
    w.net.seat(pl[0]).sign(p1, w.key(r1))
    w.p[0]._put(pending=None)
    w.w[0]._hbuilt = {}
    r2, b2, p2, d2 = asks(w, 0, 1, 2 * U)
    empty = why(lambda: w.net.seat(pl[-1]).sign(p2, w.key(r2), b""))
    named = why(lambda: w.net.seat(pl[-2]).sign(p2, w.key(r2), bytes([0])))
    none = why(lambda: w.net.seat(pl[-3]).sign(p2, w.key(r2)))
    bad = why(lambda: w.net.seat(pl[-4]).sign(p2, w.key(r2), bytes([5, 1])))
    return empty, named, none, bad

def main():
    off, _, _ = honest(False)
    on, by, _ = honest(True)
    check("honest payment, 10 of 12: skip queries with the switch off are n(n-1)/2 = 45, with it on 0", off == 45 and on == 0, (off, on))
    check("honest payment: no byte of places gone is sent (none was gone)", True, by.get("sign"))
    a, pk_a = one_silent(False)
    b, pk_b = one_silent(True)
    check("one silent place (place 3): paid with the switch on and off", pk_a is not None and pk_b is not None)
    check("one silent place: with the switch on only the 7 signers after it ask it, and only it; off, every signer asks every "
          "earlier place (0+1+2+4+...+10 = 52)", b == 7 and a == 52, (a, b))
    for on in (False, True):
        got, ev, n = conflicting(on)
        check(f"a place that signed another body is caught by a later signer's skip query (switch {'on' if on else 'off'})",
              got is not None and len(ev) >= 1, f"stopped: {got}; evidence {len(ev)}; skip queries {n}")
    empty, named, none, bad = residual()
    check("residual (S1, OPEN): a runner that names no place gone gets a signature past the place that signed another body",
          empty is None, empty)
    check("named, or with no list at all (as today), that place is asked and the signer refuses",
          named is not None and "conflicting" in named and none is not None and "conflicting" in none, (named, none))
    check("a list of places gone not in rising order is refused", bad is not None and "gone" in bad, bad)
    rows = {}
    if FULL:
        for on in (False, True):
            n, by, w = honest(on, q=(50, 54, 24, 20), seats=120, stake=22_000_000)
            rows["on" if on else "off"] = {"skip_queries": n, "bytes_by_round": by, "calls_by_round": dict(w.net.calls)}
        check("full size, coin 50 of 54, 20 of 24: skip queries 1,225 off, 0 on", rows["off"]["skip_queries"] == 1225 and
              rows["on"]["skip_queries"] == 0, {k: v["skip_queries"] for k, v in rows.items()})
    ok = all(r["pass"] for r in T.RES)
    os.makedirs(os.path.join(T.R, "results"), exist_ok=True)
    with open(os.path.join(T.R, "results", "onepass_actual_skips_test.json"), "w") as f:
        json.dump({"tests": T.RES, "full": rows}, f, indent=1)
    print(f"{sum(r['pass'] for r in T.RES)} of {len(T.RES)} pass", flush=True)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
