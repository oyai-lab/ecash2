import copy
import dataclasses
import json
import os
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Proof, Refused, Silent, Stall, DoubleSpendCaught, seed_preset, signer_places,
                         head_seed, band_stake, body_rate, SEED_SLOT_FEE)
from ecash2 import hidden as hd, zk

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "hidden_seed",
                   "seed_hidden_test.json")
SEATS = 200

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def P_of(**more):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, **more))

def lab_of(P, seed=7, funds=9_000_000):
    lab = Lab(P, seats=SEATS, seed=seed, stake=22_000_000)
    return lab, lab.open_account("a", funds), lab.open_account("b", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def t_params():
    ok = True
    try:
        P_of()
        Params(**seed_preset("c32", hidden_amounts=True, profile="banknote", table_cap=500_000_000))
    except ValueError as e:
        ok = str(e)
    check("params.seed_table_and_table_cap_with_hidden", ok is True, ok)

class Party:
    def __init__(self):
        self.sk = SigningKey.generate()
        self.vk = bytes(self.sk.verify_key)
        self.acct = hd.h("account-owner", self.vk).hex()

def t_module():
    coin, alice, bob = hd.COIN, Party(), Party()
    g = {"account": alice.acct, "beacon": os.urandom(16).hex(), "epoch": 1, "index": 0, "balance_c": hd.ZERO_C,
         "fee_credit_c": hd.ZERO_C, "genesis": True}
    Z = hd.Opening(0, zk.ZERO)
    for compact in (False, True):
        tag = "compact" if compact else "open"
        body, P1, b1, f1, _ = hd.make_payment(coin, g, Z, Z, [], [("w1", 9_000_000)], [], fee=10, compact=compact,
                                              head_round=0)
        check(f"module.{tag}.round_needs_rounds", hd.check(body, P1, compact=compact) == "head has the wrong fields" and
              hd.check(body, P1, compact=compact, rounds=True) is None)
        h1 = body["new_head"]

        body, P2, _, _, _ = hd.make_payment(coin, h1, b1, f1, [], [], [(bob.vk, bob.acct, 4_000_000)], fee=10,
                                            compact=compact, head_round=1, tcap=5_000_000)
        r = dict(rounds=True, compact=compact)
        check(f"module.{tag}.tcap_made_and_read", "tcap" in P2 and hd.check(body, P2, tcap=5_000_000, **r) is None and
              hd.exact_why(body, P2, compact=compact, tcap=5_000_000) is None)
        check(f"module.{tag}.under_lower_cap_refused",
              hd.check(body, P2, tcap=3_000_000, **r) == "the payment's total is over the table cap")
        no = {k: v for k, v in P2.items() if k != "tcap"}
        check(f"module.{tag}.without_tcap_refused", hd.check(body, no, tcap=5_000_000, **r) is not None and
              hd.exact_why(body, no, compact=compact, tcap=5_000_000) is not None)
        check(f"module.{tag}.tcap_not_read_refused", hd.check(body, P2, **r) is not None and
              hd.exact_why(body, P2, compact=compact) is not None and
              hd.check(body, P2, tcap=10_000_000, **r) is not None)
        try:
            hd.make_payment(coin, h1, b1, f1, [], [], [(bob.vk, bob.acct, 6_000_000)], fee=10, compact=compact,
                            head_round=1, tcap=5_000_000)
            over = False
        except zk.ZkError as e:
            over = "table cap" in str(e)
        check(f"module.{tag}.over_tcap_cannot_be_proved", over)

        body3, P3, _, _, _ = hd.make_payment(coin, h1, b1, f1, [], [], [(bob.vk, bob.acct, 4_000_000)], fee=10,
                                             compact=compact, head_round=1, tcap=2_800_000_000)
        check(f"module.{tag}.no_tcap_above_profile_cap", "tcap" not in P3 and
              hd.check(body3, P3, tcap=2_800_000_000, **r) is None)

        body4, P4, _, _, _ = hd.make_payment(dataclasses.replace(coin, toll=1000), h1, b1, f1, [], [],
                                             [(bob.vk, bob.acct, 4_000_000)], fee=1000, compact=compact, head_round=1)
        check(f"module.{tag}.toll_min", hd.check(body4, P4, toll_min=1000, **r) is None and
              hd.check(body4, P4, **r) == "fee is not the profile's toll" and
              hd.check(body3, P3, toll_min=1000, **r) == "fee is not the profile's toll")

def t_pays():
    P = P_of()
    lab, a, b = lab_of(P)
    t = time.time()
    c = a.pay(out(b))
    dt = time.time() - t
    r = c.body["new_head"].get("round")
    sp = signer_places(P, lab.roster, c.spent_head())
    check("pays.c32_hidden", getattr(a, "accept_error", None) is None and a.head["index"] == 2 and len(sp) == 35 and
          type(r) is int and c.body["fee"] == SEED_SLOT_FEE and "tcap" not in c.body["zk"] and "balance_c" in a.head,
          f"round {r}, fee {c.body['fee']}, proofs {sorted(c.body['zk'])}; {dt:.1f} s (MEASURED)")
    t = time.time()
    f = b.pay([], [lab.credit(c, 0)])
    check("pays.fold_on_its_table", getattr(b, "accept_error", None) is None and b.balance() == 1_000_000 and
          type(f.body["new_head"].get("round")) is int, f"{time.time() - t:.1f} s (MEASURED)")

    body = a.build(out(b), [], epoch=lab.roster.current())
    nh = body.body["new_head"]
    why = refuses(lambda: head_seed(P, nh, lab.roster))
    check("unknown.while_buying_hidden", why is not None and nh["round"] == lab.roster.slot_round(), why)

    bad = copy.deepcopy(body.body)
    bad["new_head"]["round"] += 1
    why = Proof.check(P, bad, [], lab.roster)
    check("round_bound.changed_round_refused", why is not None, why)

    Pc = P_of(table_cap=5_000_000)
    check("stake.at_most_table_cap", band_stake(Pc, c.body, (1, 1)) == 5_000_000 and
          band_stake(P, c.body, (1, 1)) == hd.COIN.cap, f"{band_stake(Pc, c.body, (1, 1))}, {band_stake(P, c.body, (1, 1))}")

    Pr = P_of(seed_resign=True)
    lab2, a2, b2 = lab_of(Pr, seed=8)
    a2.pay(out(b2))
    req = a2.build(out(b2), [], epoch=lab2.roster.current())
    lab2.roster.slot_wait(lab2.roster.slot_round() + 1)
    why = refuses(lambda: a2.collect(req))
    check("resign.hidden_body_not_resigned", why is not None and getattr(a2, "resigns", 0) == 0, why)

def t_tcap():
    P = P_of(table_cap=5_000_000)
    lab, a, b = lab_of(P, seed=9, funds=20_000_000)
    c = a.pay(out(b, 4_000_000))
    check("tcap.under_cap_pays", getattr(a, "accept_error", None) is None and "tcap" in c.body["zk"],
          sorted(c.body["zk"]))
    why = refuses(lambda: a.pay(out(b, 6_000_000)))
    check("tcap.over_cap_cannot_be_built", why is not None and "table cap" in str(why), why)
    no = copy.deepcopy(c.body)
    del no["zk"]["tcap"]
    why = Proof.check(P, no, [], lab.roster)
    check("tcap.fold_recheck_refuses_missing", why is not None, why)
    why = Proof.check(dataclasses.replace(P, table_cap=3_000_000), c.body, [], lab.roster)
    check("tcap.fold_recheck_refuses_lower_cap", why is not None and "table cap" in why, why)
    check("tcap.fold_recheck_holds", Proof.check(P, c.body, [], lab.roster) is None)

def main():
    for t in (t_params, t_module, t_pays, t_tcap):
        t()
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} pass in {time.time() - T0:.0f} s (MEASURED, 2-core lab)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"checks": RES, "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1)}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
