import json, os, statistics, sys, time
from collections import Counter
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Lab, Params, Refused, Stall, signer_places, verifier_places

OUT, T0 = [], time.time()
OPS = 12
SIZE = dict(n=22, m=24, v=12, u=11)

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def silent_op_run(P, accounts=16, seed=4):

    lab = Lab(P, seats=144, seed=seed, stake=10 ** 12)
    if not lab.roster.operator:
        for i, c in enumerate(lab.checkers):
            lab.roster.operator[c.seat] = f"op{i % OPS:02d}"
    ws = [lab.open_account(f"a{i}", 5_000_000) for i in range(accounts)]
    to = lab.open_account("to", 0)
    lab.set_behavior([s for s, o in lab.roster.operator.items() if o == "op03"], "silent")
    paid = 0
    for w in ws:
        try:
            w.pay([{"payee": to.account, "amount": 1}])
            paid += 1
        except (Stall, Refused):
            pass
    return paid, lab

def main():
    ok = False
    try:
        Params(n=22, m=25, v=12, u=11, balanced_ops=OPS)
    except ValueError as e:
        ok = "multiples" in str(e)
    check("1 balanced_ops refuses counts that are not whole multiples of the operators", ok)
    check("2 off by default", Params().balanced_ops == 0)

    P = Params(**SIZE, balanced_ops=OPS)
    lab = Lab(P, seats=144, seed=3, stake=10 ** 12)
    a = lab.open_account("a", 5_000_000)
    sg, vr = signer_places(P, lab.roster, a.head), verifier_places(P, lab.roster, a.head)
    cs, cv = Counter(lab.roster.operator[s] for s in sg), Counter(lab.roster.operator[s] for s in vr)
    check("3 on: every operator holds exactly 2 signer and 1 checker places; lists disjoint",
          len(sg) == 24 and len(vr) == 12 and set(cs.values()) == {2} and set(cv.values()) == {1} and len(cs) == 12
          and not set(sg) & set(vr))
    rk = lab.roster.draw("signers", __import__("ecash2.core", fromlist=["head_seed"]).head_seed(P, a.head, lab.roster),
                         a.head["epoch"], 144)
    check("4 on: each list keeps the head's one ranking's order (same rendezvous as today)",
          sg == [s for s in rk if s in set(sg)] and vr == [s for s in rk if s in set(vr)])

    paid_b, _ = silent_op_run(P)
    paid_t, _ = silent_op_run(Params(**SIZE))
    check("5 K1 on: one operator of twelve silent, every fresh account pays (MEASURED)", paid_b == 16, f"{paid_b} of 16")
    check("6 control, today's draw at the same sizes: some accounts stall (MEASURED)", paid_t < 16, f"{paid_t} of 16")

    lab = Lab(P, seats=144, seed=5, stake=10 ** 12)
    rotten = {s for s, o in lab.roster.operator.items() if o == "op07"}
    worst = 0
    w = lab.open_account("grind", 50_000_000)
    for i in range(400):
        h = dict(w.head, index=w.head["index"] + i)
        worst = max(worst, sum(s in rotten for s in signer_places(P, lab.roster, h)) +
                    sum(s in rotten for s in verifier_places(P, lab.roster, h)))
    check("7 attack: one rotten operator never holds more than its 3 places in a head, over 400 slots", worst == 3,
          f"most places held {worst}")

    lab = Lab(P, seats=144, seed=6, stake=10 ** 12)
    w2, to = lab.open_account("b", 5_000_000), lab.open_account("to", 0)
    lab.set_behavior([s for s, o in lab.roster.operator.items() if o in ("op01", "op02")], "silent")
    try:
        w2.pay([{"payee": to.account, "amount": 1}])
        stalled = False
    except (Stall, Refused):
        stalled = True
    check("8 limit, as ruled: two silent operators stall a payment", stalled)

    lab = Lab(P, seats=144, seed=8, stake=10 ** 12)
    for s in [s for s, o in lab.roster.operator.items() if o == "op09"][2:]:
        lab.roster.operator[s] = "op10"
    lab.roster._ranked.clear()
    try:
        signer_places(P, lab.roster, lab.open_account("c", 0).head)
        short = False
    except Refused:
        short = True
    check("9 an operator with fewer seats than its share: the draw is refused", short)

    times = {}
    for on in (False, True):
        Px = Params(**SIZE, balanced_ops=OPS if on else 0)
        t = []
        for seed in range(3):
            labx = Lab(Px, seats=144, seed=40 + seed, stake=10 ** 12)
            ax, bx = labx.open_account("a", 50_000_000), labx.open_account("b", 0)
            for _ in range(3):
                t0 = time.perf_counter()
                ax.pay([{"payee": bx.account, "amount": 1}])
                t.append(time.perf_counter() - t0)
        times[on] = statistics.median(t)
    check("10 a payment takes no longer with the balanced draw (MEASURED, median of 9, lab, 144 seats)",
          times[True] <= times[False] * 1.15 + 0.01, f"on {times[True] * 1e3:.0f} ms, off {times[False] * 1e3:.0f} ms")

    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "balanced_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    bad = [o for o in OUT if not o["pass"]]
    print(f"{len(OUT) - len(bad)} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
