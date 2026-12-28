import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import (Lab, Params, Wallet, genesis_head, default_params, fee_for, is_hidden, Refused, Silent,
                         Stall, USD_RATE, Proof, credit_value)
from ecash2 import hidden
D = 1_000_000

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "gapB", "hidden_tiers_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(f, tag):
    try:
        f()
    except ValueError as e:
        return tag in str(e), str(e)[:120]
    return False, "no refusal"

def t_lab():

    P = default_params(hidden_amounts=True, hidden_tiers=True, compact_proofs=True, profile="tiers_2800",
                       call_timeout=60.0, epoch_seconds=60.0, tier_pools=False)
    lab = Lab(P, seats=300, seed=7, stake=20_000 * D)
    w1, w2 = lab.open_account("w1", 1_000 * D, kind="wire"), lab.open_account("w2", 0, kind="wire")
    c1, c2 = lab.open_account("c1", 100 * D), lab.open_account("c2", 0)
    check("lab.heads_in_their_forms", "balance" in w1.head and "balance_c" in c1.head and not w1.hidden and c1.hidden)
    x = w1.pay([{"payee": w2.account, "amount": 300 * D}])
    w2.pay([], [lab.credit(x, 0)])
    check("lab.wire_pays_and_folds_open", not is_hidden(x.body) and x.body["outputs"][0]["amount"] == 300 * D
          and w2.balance() == 300 * D and x.body["fee"] == fee_for(P, x.body["outputs"], USD_RATE, False),
          (w2.balance(), x.body["fee"]))
    y = c1.pay([{"payee": c2.account, "amount": 5 * D}])
    c2.pay([], [lab.credit(y, 0)])
    check("lab.coin_pays_and_folds_hidden", is_hidden(y.body) and "amount" not in y.body["outputs"][0]
          and y.body["band"] == [1, 9_999_999] and c2.balance() == 5 * D
          and y.body["fee"] == fee_for(P, [], USD_RATE, True), (c2.balance(), y.body.get("band"), y.body["fee"]))

    z = w1.pay([{"payee": c2.account, "amount": 10 * D}])
    fz = c2.pay([], [lab.credit(z, 0)])
    dz = fz.body["folds"][0]
    check("lab.open_into_hidden_folds", is_hidden(fz.body) and dz["kind"] == "credit" and dz["amount"] == 10 * D
          and "c" not in dz and "balance_c" in c2.head and c2.balance() == 15 * D, (c2.balance(), sorted(dz)))

    bad = dict(fz.body, folds=[dict(dz, amount=11 * D)])
    check("lab.open_credit_amount_bound", Proof.check_hidden(P, bad, [10 * D], lab.roster)
          is not None)

    check("lab.open_credit_needs_hidden_tiers", hidden.check({k: v for k, v in fz.body.items() if k != "zk"},
                                                            fz.body["zk"], compact=True) is not None)

    y2 = c1.pay([{"payee": w2.account, "amount": 2 * D}])
    check("lab.hidden_to_wire_sealed", is_hidden(y2.body) and "amount" not in y2.body["outputs"][0] and
          w2.mine(y2, 0) and not w1.mine(y2, 0))
    f2 = w2.pay([], [lab.credit(y2, 0)])
    d2 = f2.body["folds"][0]
    check("lab.hidden_into_open_folds", not is_hidden(f2.body) and d2["kind"] == "credit" and d2["amount"] == 2 * D
          and sorted(d2) == ["amount", "kind", "nul", "r"] and w2.balance() == 302 * D and c1.balance() == 93 * D,
          (w2.balance(), sorted(d2)))
    o2 = y2.body["outputs"][0]
    fake = {"kind": "credit", "opening": {"v": 3 * D, "r": d2["r"]}}
    try:
        credit_value(P, fake, o2)
        check("lab.opening_must_open_the_commitment", False, "taken")
    except Refused as e:
        check("lab.opening_must_open_the_commitment", "does not open" in str(e), e)
    check("lab.opening_needs_hidden_tiers", credit_value(Params(hidden_amounts=True), fake, o2) == o2["c"])

def main():
    check("params.off_in_Params_and_default", Params().hidden_tiers is False and default_params().hidden_tiers is False)
    check("params.needs_hidden_amounts", *refuses(lambda: Params(hidden_tiers=True), "needs hidden_amounts"))
    P = Params(hidden_amounts=True, hidden_tiers=True, profile="tiers_2800", payment_cap=2_800_000_000)
    lab = Lab(Params(), seats=20, seed=3)
    coin = Wallet(P, lab.roster, lab.net, "c")
    wire = Wallet(P, lab.roster, lab.net, "w", kind="wire")
    check("form.coin_hidden_wire_open", coin.hidden is True and wire.hidden is False and wire.kind == "wire")
    check("form.wire_has_no_openings", not hasattr(wire, "bal_open") and hasattr(coin, "bal_open"))
    gc = genesis_head(coin.account, 0, "b" * 32, coin.hidden)
    gw = genesis_head(wire.account, 0, "b" * 32, wire.hidden)
    check("form.genesis_heads", "balance_c" in gc and "balance" not in gc and "balance" in gw and "balance_c" not in gw)
    P0 = Params(hidden_amounts=True, profile="tiers_2800", payment_cap=2_800_000_000)
    w0 = Wallet(P0, lab.roster, lab.net, "w0", kind="wire")
    check("off.wire_takes_the_network_form", w0.hidden is True)
    w1 = Wallet(Params(), lab.roster, lab.net, "w1", kind="wire")
    check("off.open_network_open", w1.hidden is False)
    check("kind.only_coin_or_wire", *refuses(lambda: Wallet(P, lab.roster, lab.net, "x", kind="note"), "coin or wire"))
    if os.environ.get("GAPB_NOLAB") != "1":
        t_lab()
    npass = sum(x["pass"] for x in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "seconds": round(time.time() - T0, 1)},
              open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
