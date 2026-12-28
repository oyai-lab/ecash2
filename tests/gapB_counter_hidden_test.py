import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.desk import Desk
from ecash2.exchange import Funds
from ecash2.prefund_zk import HiddenFunds

USD, EUR = 0, 1
D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "counter_hidden_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def lab_for(**kw):
    P = Params(n=5, m=7, v=5, u=4, funded_counter=True, counter_limits=True, counter_cap_usd=8, **kw)
    lab = Lab(P, seats=40, seed=7, stake=200_000_000)
    return lab, lab.open_account("alice", 50_000_000), lab.open_account("emile", 0, cur="EUR")

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def wait_once(hidden):

    lab, a, e = lab_for(counter_hidden=hidden)
    d = Desk(lab)
    d._ready(a)
    t = time.perf_counter()
    leg_in, lo, g = d.pay_across(a, "USD", e.account, "EUR", 1_100_000)
    ms = (time.perf_counter() - t) * 1000
    assert lo is None and g == 0 and len(d.waiting) == 1
    return ms, d, leg_in, e, lab

def main():
    t0 = time.time()

    check("off_in_Params", Params().counter_hidden is False)
    check("on_in_intro126", default_params().counter_hidden is True and
          seed_preset("intro126").get("counter_hidden") is True)
    check("earlier_intro126", Params(**seed_preset("intro126", counter_hidden=False)).counter_hidden is False)
    check("refuses_without_funded_counter", "needs funded_counter" in (refused(counter_hidden=True) or ""),
          refused(counter_hidden=True))
    check("refuses_non_bool", "True or False" in (refused(funded_counter=True, counter_hidden=1) or ""))

    lab, a, e = lab_for(counter_hidden=True)
    labo, _, _ = lab_for()
    dh, do = Desk(lab), Desk(labo)
    check("on.hidden_funds", isinstance(dh.counter.funds, HiddenFunds), type(dh.counter.funds).__name__)
    check("off.open_funds", type(do.counter.funds) is Funds, type(do.counter.funds).__name__)
    check("on.rest_of_ruled_counter_kept", dh.counter.own and dh.counter.sys_full and dh.counter.lay and
          dh.counter.limits is not None and dh.counter.akey is not None)

    ms, d, leg_in, e, lab = wait_once(True)
    f = d.counter.funds
    who = f"desk:{leg_in.digest().hex()}"
    lk = list(f.locks.values())
    check("waits_locked_hidden", len(lk) == 1 and lk[0][0] == who and not isinstance(lk[0][2], int),
          type(lk[0][2]).__name__ if lk else None)
    node_view = json.dumps({k: [str(x) for x in v] for k, v in f.ledger.items()}) + json.dumps(
        [str(x[2]) for x in lk])
    check("amount_not_in_node_view", "1100000" not in node_view and f.ledger_opens(who))

    f.fund(b"outside-seller-credit", "eu", EUR, 100 * D)
    check("seller_funded_hidden", f.ledger_opens("eu"))
    d.counter.book.commit("eu", EUR, USD, 800_000)
    p, outs = d.auction()
    check("auction_pays_the_waiting_one", len(outs) == 1 and outs[0][2] > 0 and outs[0][3] is not None and
          not f.locks and who not in f.ledger, outs[0][2] if outs else None)
    e2 = e.balance()
    e.pay([], [lab.credit(outs[0][3], 0)])
    check("payee_folds_the_auction_leg", e.balance() == e2 + outs[0][2])

    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 9
    r = {True: [], False: []}
    for _ in range(rounds):
        for h in (False, True):
            r[h].append(wait_once(h)[0])
    on, off = statistics.median(r[True]), statistics.median(r[False])
    RES.append({"timing": {"hidden_ms_median": round(on, 1), "open_ms_median": round(off, 1),
                           "ratio": round(on / off, 3), "rounds": rounds, "basis": "MEASURED, 2-core lab"}})
    print(f"timing: waiting desk payment, hidden lock {on:.1f} ms, open lock {off:.1f} ms, ratio {on / off:.3f}")
    RES.append({"seconds": round(time.time() - t0, 1)})

if __name__ == "__main__":
    main()
    n = sum(1 for x in RES if x.get("pass"))
    m = sum(1 for x in RES if "pass" in x)
    print(f"{n} of {m} pass")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": n, "of": m, "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
    sys.exit(0 if n == m else 1)
