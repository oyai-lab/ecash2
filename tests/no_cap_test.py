import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core
from ecash2.core import Lab, Params, Refused, Stall, SLOT_LIMIT, slot_cap, admission_why

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def run_chain(P, k):

    lab = Lab(P, seats=60, seed=3, stake=10 ** 12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    made = 0
    for _ in range(k):
        try:
            a.pay([{"payee": b.account, "amount": 1}])
            made += 1
        except (Refused, Stall) as e:
            return made, getattr(e, "why", str(e)), a
    return made, "", a

def small(**kw):
    P = Params(n=10, m=12, v=6, u=5, **kw)
    P.chain_cap = 3
    return P

def main():
    check("1 on by default; off, slot_cap is chain_cap",
          Params().no_cap and slot_cap(Params()) == SLOT_LIMIT and slot_cap(Params(no_cap=False)) == 10_000)
    check("2 on: slot_cap is the slot field's limit, 2^32 - 1", slot_cap(Params(no_cap=True)) == SLOT_LIMIT == 2 ** 32 - 1)

    made, why, a = run_chain(small(no_cap=False), 6)
    check("3 off, chain_cap 3: the account stops at its cap", made < 6 and "chain cap" in why,
          f"{made} payments, then: {why}")
    made, why, a = run_chain(small(no_cap=True), 6)
    check("4 on, chain_cap 3: six payments, no cap", made == 6, f"{made} payments; head index {a.head['index']}; {why}")

    P = Params(no_cap=True)
    old = {"account": "ab" * 16, "index": SLOT_LIMIT - 1, "epoch": 0, "beacon": "cd" * 16}
    body = {"old_head": old, "new_head": dict(old, index=SLOT_LIMIT), "fee": 10 ** 9, "outputs": []}
    why = admission_why(P, body, None)
    check("5 on: the last slot the field can carry is not refused for the cap", "chain cap" not in str(why), str(why))
    body2 = {"old_head": dict(old, index=SLOT_LIMIT), "new_head": dict(old, index=SLOT_LIMIT + 1), "fee": 10 ** 9,
             "outputs": []}
    why2 = admission_why(P, body2, None)
    check("6 on: one past the slot field is refused in plain words", why2 == "chain cap reached", str(why2))
    why3 = admission_why(Params(no_cap=False), dict(body, old_head=dict(old, index=10_000), new_head=dict(old, index=10_001)), None)
    check("7 off: index 10,001 refused as before", why3 == "chain cap reached", str(why3))

    from ecash2 import onepass as op

    class V:
        pass
    R = core.Roster()
    R.beacons["cd" * 16], R.beacon_info["cd" * 16] = "ab" * 16, (0, "00")
    R.new_epoch({"x": os.urandom(32).hex()}, require_pop=False)
    ref = {"account": "ab" * 16, "index": 20_000, "epoch": 0, "beacon": "cd" * 16}
    v_off, v_on = V(), V()
    v_off.roster = v_on.roster = R
    v_off.P, v_on.P = Params(no_cap=False), Params(no_cap=True)
    check("8 one-request form: slot 20,000 not issued with the cap, issued without it",
          not op.issued(v_off, ref) and op.issued(v_on, ref) and not op.issued(v_on, dict(ref, index=SLOT_LIMIT)))

    import timeit
    Poff = Params(no_cap=False)
    body = {"old_head": dict(old, index=5), "new_head": dict(old, index=6), "fee": 10 ** 9, "outputs": []}
    t_off, t_on = [], []
    for _ in range(9):
        t_off.append(timeit.timeit(lambda: admission_why(Poff, body, None), number=2000) / 2000)
        t_on.append(timeit.timeit(lambda: admission_why(P, body, None), number=2000) / 2000)
    t_off, t_on = min(t_off), min(t_on)
    check("9 admission check time, on against off (MEASURED, one core)", t_on <= t_off * 1.25,
          f"on {t_on * 1e6:.1f} us, off {t_off * 1e6:.1f} us")

    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "no_cap_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    bad = [o for o in OUT if not o["pass"]]
    print(f"{len(OUT) - len(bad)} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
