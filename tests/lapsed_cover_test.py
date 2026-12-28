import json, os, sys, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import DoubleSpendCaught, Lab, Params, Refused, Silent, Stall, burn, conflict_signers, H
from attacks import fork, shape, balance

ERR = (Refused, Silent, Stall, DoubleSpendCaught)
OUT, T0 = [], time.time()
PROFILE = dict(n=75, m=81, v=17, u=15)
if os.environ.get("ECASH2_SIGNERS"):
    PROFILE["n"], PROFILE["m"] = map(int, os.environ["ECASH2_SIGNERS"].split(":"))

def covered(lab, seats, key):

    P, now = lab.P, lab.roster.current()
    n = 0
    for s in seats:
        v = lab.net.checkers[s].open.get(key)
        if v is not None and lab.roster.age(v[1] - P.fold_window, now, P.fixes["windows_in_time"]) <= P.fold_window:
            n += 1
    return n

def case(k, lifetime=None, credit_life=False):
    P = Params(**PROFILE)
    P.credit_life = credit_life
    if lifetime is not None:
        P.lifetime = lifetime
    lab = Lab(P, seats=300, seed=7)
    alice = lab.open_account("alice", 5_000_000)
    bob = lab.open_account("bob", 0)
    places, ver = shape(lab, alice, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    key = H("claim", alice.head["account"], alice.head["index"])
    amt = 1_000_000
    a = fork(alice, [{"payee": bob.account, "amount": amt}], skip_refusers=False)
    bob.pay([], [lab.credit(a, 0)])
    signed_a = list(a.sigs)
    cover0 = covered(lab, signed_a, key)
    lab.tick(k)
    carol = lab.open_account("carol", 0)
    cover_k = covered(lab, signed_a, key)
    b0 = lab.roster.beacon_info[alice.head["beacon"]][0]
    row = {"k": k, "credit_life": credit_life, "beacon_epoch": b0, "account_end": b0 + P.lifetime + P.closing_window,
           "now": lab.roster.current(), "lifetime": P.lifetime, "closing_window": P.closing_window, "fold_window": P.fold_window,
           "signed_first": len(signed_a), "cover_at_0": cover0, "cover_at_k": cover_k}
    try:
        b = fork(alice, [{"payee": carol.account, "amount": amt}], avoid=honest)
        both = conflict_signers(P, lab.roster, a, b)
        row["second"] = f"certified by {len(b.sigs)}; {len(both)} seats signed both"
        row["second_ok"] = True
        acc = b.accept
        row["second_accepted_by"] = len(acc) if acc is not None else "not read"
    except ERR as e:
        row["second"] = f"refused: {getattr(e, 'why', e)}"
        row["second_ok"] = False
        return row
    try:
        carol.pay([], [lab.credit(b, 0)])
        row["payee"] = "carol credited with the second copy"
    except ERR as e:
        who = "an honest source signer" if isinstance(e, DoubleSpendCaught) else "an honest verifier or signer"
        row["payee"] = f"refused by {who}: {getattr(e, 'why', e)}"
        row["evidence"] = type(getattr(e, "evidence", None)).__name__ if getattr(e, "evidence", None) is not None else None
        if getattr(e, "evidence", None) is not None:
            r = burn(lab.roster, both, amt)
            row["payee"] += f"; evidence burned {r['seats_burned']} seats"
    row["double"] = balance(bob) > 0 and balance(carol) > 0
    row["second_dated"] = b.body["new_head"]["epoch"]
    return row

def check(name, ok, row):
    OUT.append({"check": name, "pass": bool(ok), "row": row})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}\n   {json.dumps(row)}", flush=True)

if __name__ == "__main__":
    P0 = Params(**PROFILE)
    lapse = P0.fold_window + P0.epoch_grace + 1

    r = case(0)
    check("control, k = 0: second copy certified while cover is held", r["second_ok"] and r["cover_at_0"] > 0, r)

    r = case(lapse + 1)
    check(f"k = {lapse + 1}: cover lapsed at every seat that signed the first copy, second copy still certified",
          r["second_ok"] and r["cover_at_k"] == 0, r)

    L = 8
    last = L + P0.closing_window
    r = case(last, lifetime=L)
    check(f"L = {L}, k = {last}: last epoch the account may pay, second copy still certified, cover lapsed",
          r["second_ok"] and r["cover_at_k"] == 0, r)

    for kk in (last + 1, 5 * L):
        r = case(kk, lifetime=L)
        check(f"FINDING, rule C off, L = {L}, k = {kk}: past the account's end (beacon + L + W = {last}) the second copy "
              f"is still credited; no honest party on the payee's side checks the paying account's life", r.get("double") is True, r)
        r = case(kk, lifetime=L, credit_life=True)
        check(f"rule C on, L = {L}, k = {kk}: the second copy, dated past the paying account's end, is refused on the "
              f"payee's side", r.get("double") is False and "refused" in r.get("payee", ""), r)

    r = case(last, lifetime=L, credit_life=True)
    check(f"rule C on, L = {L}, k = {last}: dated at the end itself, still credited (the rule bounds, it does not cut W)",
          r.get("double") is True, r)
    os.makedirs(os.path.join(R, "results"), exist_ok=True)
    with open(os.path.join(R, "results", "lapsed_cover_test.json"), "w") as f:
        json.dump({"profile": PROFILE, "seconds": round(time.time() - T0, 1), "checks": OUT}, f, indent=1)
    print(f"{sum(c['pass'] for c in OUT)} of {len(OUT)} in {time.time() - T0:.0f} s")
    sys.exit(0 if all(c["pass"] for c in OUT) else 1)
