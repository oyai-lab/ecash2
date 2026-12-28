import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2 import core, spread
from ecash2.core import Lab, Params, Refused, default_params
from attacks import fork, shape

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "gapB", "board_bounty_test.json")
SMALL = dict(n=75, m=81, v=17, u=15)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def double_spend(lab, name):

    P = lab.P
    w = lab.open_account(name, 5_000_000)
    x, y = lab.open_account(name + "_x", 0), lab.open_account(name + "_y", 0)
    places, _ = shape(lab, w, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = fork(w, [{"payee": x.account, "amount": 1_000_000}], skip_refusers=False)
    b = fork(w, [{"payee": y.account, "amount": 1_000_000}], avoid=honest)
    return core.ser(a), core.ser(b)

def run(apart):
    P = Params(**SMALL, board_bounty_apart=apart)
    lab = Lab(P, seats=300, seed=7)
    a, b = double_spend(lab, "alice")
    board = spread.Board(P, lab.roster)
    stake_before = dict(lab.roster.stake)
    sk, addr = spread.fresh_address()
    r = board.present(a, b, addr)
    burned_after_present = lab.roster.burned
    anon = lab.open_account("anon", 0)
    before = anon.balance()
    wire = board.redeem(lab, addr, anon.account, sk.sign(spread.redeem_msg(addr, anon.account)).signature)
    anon.pay([], [wire])
    gain = anon.balance() - before
    try:
        board.redeem(lab, addr, anon.account, sk.sign(spread.redeem_msg(addr, anon.account)).signature)
        twice = True
    except Refused:
        twice = False
    return dict(r=r, whole=sum(stake_before[s] for s in r["removed"]), burned=lab.roster.burned,
                burned_after_present=burned_after_present, fund=board.fund(), shares=board.shares_total,
                bounty_paid=getattr(lab.roster, "bounty_paid", 0), gain=gain, twice=twice)

def main():
    check("params.off_in_Params", Params().board_bounty_apart is False)
    check("params.on_in_default", default_params().board_bounty_apart is True)
    check("params.earlier_reproduces",
          Params(**core.seed_preset("intro126", board_bounty_apart=False)).board_bounty_apart is False)
    on = run(True)
    r = on["r"]
    check("apart.burns_every_named_stake_whole", r["burned"] == on["whole"] and r["removed"], (r["burned"], on["whole"]))
    check("apart.share_one_tenth_owed", r["share"] == r["burned"] // 10 and r["share"] > 0, r["share"])
    check("apart.fund_is_the_whole_burn", on["fund"] == on["burned"] == on["burned_after_present"],
          (on["fund"], on["burned"]))
    check("apart.share_paid_from_bounty_fund", on["bounty_paid"] == r["share"] and 0 < on["gain"] <= r["share"],
          (on["bounty_paid"], on["gain"], r["share"]))
    check("apart.paid_once", on["twice"] is False)
    off = run(False)
    check("earlier.share_out_of_the_burn", off["fund"] + off["shares"] == off["burned"] and off["bounty_paid"] == 0
          and off["r"]["share"] == off["r"]["burned"] // 10, (off["fund"], off["shares"], off["burned"]))
    src = open(os.path.join(HERE, "..", "ecash2", "core.py")).read()
    check("path.core_does_not_import_spread", "import spread" not in src and "from . import spread" not in src)
    npass = sum(x["pass"] for x in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
