import json, os, random, sys, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [R, os.path.join(R, "formal")]
import replay
from ecash2.core import Lab, Params, Refused, Stall, DoubleSpendCaught, binding_digest, fold_binding
LEAN = sys.argv[1]
SMALL = dict(n=10, m=12, v=5, u=4)

def many(hidden, steps, seed):

    rnd = random.Random(seed)
    P = Params(**SMALL, hidden_amounts=hidden, profile="coin", call_timeout=60.0)
    lab = Lab(P, seats=60, seed=seed, stake=200_000_000_000)
    curs = ("USD", "USD", "USD", "USD", "EUR", "EUR")
    ws = [lab.open_account(f"a{i}", rnd.randrange(0, 5_000_000), cur=c) for i, c in enumerate(curs)]
    credits, used, refused = {i: [] for i in range(len(ws))}, [], 0
    for _ in range(steps):
        i = rnd.randrange(len(ws))
        w = ws[i]
        take = [credits[i].pop(0) for _ in range(min(len(credits[i]), rnd.randrange(0, 4)))]
        folds = list(take)
        if rnd.random() < .15:
            folds.append(lab.wire(w.account, rnd.randrange(1, 100_000), cur=curs[i]))
        if used and rnd.random() < .2:
            j, old = rnd.choice(used)
            try:
                ws[j].pay([], [old])
                raise AssertionError("a used credit was taken again")
            except (Refused, Stall, DoubleSpendCaught):
                refused += 1
        to = [j for j in range(len(ws)) if curs[j] == curs[i] and j != i]
        outs = [(rnd.choice(to), rnd.randrange(1, 40_000)) for _ in range(rnd.randrange(0, 3))]
        if w.balance() < sum(a for _, a in outs) + 10_000:
            outs = []
        c = w.pay([{"payee": ws[j].account, "amount": a} for j, a in outs], folds)
        assert not getattr(w, "accept_error", None), w.accept_error
        used += [(i, f) for f in take]
        for k, (j, _) in enumerate(outs):
            credits[j].append(lab.credit(c, k))
    return refused

def release():

    P = Params(**SMALL)
    lab = Lab(P, seats=60, seed=3)
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    b0 = b.build([{"payee": a.account, "amount": 10_000}], [cr]).body
    b.approvals(cr, fold_binding(P, b.head, binding_digest(b0)))
    rel = b.abandon(b0)
    b1 = b.pay([{"payee": a.account, "amount": 20_000}])
    b.pay([], [dict(cr, releases=[rel], spent_by=b1)])
    assert getattr(b, "accept_error", None) is None, b.accept_error

def rotten(kind):

    lab = Lab(Params(**SMALL), seats=60, seed=5)
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 1_000_000)
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    lab.set_behavior(list(lab.net.checkers), "rotten")
    if kind == "credit":
        for _ in range(2):
            b.pay([], [lab.credit(c, 0)])
    if kind == "head":
        for amount in (10_000, 20_000):
            a.acceptance(a.collect(a.build([{"payee": b.account, "amount": amount}], [])))
    if kind == "mint":
        req = a.build([{"payee": b.account, "amount": 10_000}], [])
        req.body["new_head"]["balance"] += 1
        a.acceptance(a.collect(req))

def own():
    runs = [("300 random payments, open amounts, two currencies", True, lambda: many(False, 300, 11)),
            ("30 random payments, hidden amounts opened by their owners", True, lambda: many(True, 30, 12)),
            ("a credit moved along a release", True, release),
            ("CONTROL: all seats rotten, one credit used twice", False, lambda: rotten("credit")),
            ("CONTROL: all seats rotten, one head spent twice", False, lambda: rotten("head")),
            ("CONTROL: all seats rotten, a balance one micro-dollar too high", False, lambda: rotten("mint"))]
    led, rows = {}, []
    for name, want, go in runs:
        t = time.time()
        with replay.Recorder() as rec:
            extra = go()
        got = rec.ledgers()
        assert got, name + ": nothing recorded"
        for (i, cur), ev in got.items():
            assert ev is not None, (name, [b.unreadable for b in rec.labs.values()])
            led[f"{name} [{cur}]"] = ev
        rows.append((name, want, [cur for _, cur in got], extra, round(time.time() - t, 1)))
    t = time.time()
    v = replay.lean_check(LEAN, led)
    res = []
    for name, want, curs, extra, secs in rows:
        legal = all(v[f"{name} [{c}]"] for c in curs)
        n = sum(e.startswith(".pay") for c in curs for e in led[f"{name} [{c}]"])
        res.append({"run": name, "must_be_legal": want, "legal": legal, "pass": legal == want, "ledgers": curs, "payments": n,
                    "second_uses_refused_by_seats": extra, "seconds": secs})
        print(f"[{'PASS' if legal == want else 'FAIL'}] {name}: {n} payments, {'legal' if legal else 'refused by Lean'}"
              + (f"; seats refused {extra} second uses" if extra else ""), flush=True)
    return {"lean_seconds": round(time.time() - t, 1), "runs": res, "all_pass": all(r["pass"] for r in res)}

def attacks(path):
    rows = [json.loads(l) for l in open(path)]
    led = {(i, j): ev for i, r in enumerate(rows) for j, ev in enumerate(r["ledgers"]) if ev is not None}
    v = replay.lean_check(LEAN, led)
    res = []
    for i, r in enumerate(rows):
        verdicts = [v.get((i, j)) for j in range(len(r["ledgers"]))]
        res.append({"attack": r["attack"], "fix_on": r["fix_on"], "fix": r["fix"], "ledgers": len(verdicts),
                    "payments": sum(e.startswith(".pay") for ev in r["ledgers"] if ev for e in ev),
                    "refused": sum(x is False for x in verdicts), "unreadable": sum(x is None for x in verdicts)})
    on, off = [r for r in res if r["fix_on"]], [r for r in res if not r["fix_on"]]
    for r in res:
        if r["refused"] or r["unreadable"]:
            print(f"{'ON ' if r['fix_on'] else 'off'} {r['attack']}: {r['refused']} refused, {r['unreadable']} unreadable")
    print(f"fixes on: {len(on)} arms, {sum(r['ledgers'] for r in on)} ledgers, {sum(r['payments'] for r in on)} payments, "
          f"{sum(r['refused'] + r['unreadable'] for r in on)} not legal; a fix off: {len(off)} arms, "
          f"{sum(bool(r['refused']) for r in off)} with a ledger Lean refuses")
    return {"all_pass": not any(r["refused"] or r["unreadable"] for r in on), "arms": res}

out = attacks(sys.argv[2]) if len(sys.argv) > 2 else own()
p = os.path.join(R, "results", "replay_attacks.json" if len(sys.argv) > 2 else "replay_test.json")
json.dump(out, open(p, "w"), indent=1)
print("ALL PASS" if out["all_pass"] else "SOME FAILED")
sys.exit(not out["all_pass"])
