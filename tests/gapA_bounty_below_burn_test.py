import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2 import core, spread
from ecash2.core import Lab, Params, default_params
import gapB_bounty_set_test as B

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "gapA", "bounty_below_burn_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def big_run(bset, seed_amt):

    P = Params(n=75, m=81, v=17, u=15, board_bounty_apart=True, withdrawal_fund=True, fund_seed=seed_amt,
               fund_payouts=True, bounty_set=bset)
    lab = Lab(P, seats=300, seed=7)
    w = lab.open_account("alice", 5_000_000)
    xa, ya = lab.open_account("alice_x", 0), lab.open_account("alice_y", 0)
    places, _ = B.shape(lab, w, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = B.fork(w, [{"payee": xa.account, "amount": 1_000_000}], skip_refusers=False)
    b = B.fork(w, [{"payee": ya.account, "amount": 1_000_000}], avoid=honest)
    board = spread.Board(P, lab.roster)
    sk, addr = spread.fresh_address()
    r = board.present(core.ser(a), core.ser(b), addr)
    again = board.present(core.ser(a), core.ser(b), spread.fresh_address()[1])
    anon = lab.open_account("anon", 0)
    board.redeem(lab, addr, anon.account, sk.sign(spread.redeem_msg(addr, anon.account)).signature)
    paid = seed_amt - lab.fund.balance
    return dict(r=r, again=again, paid=paid, fund=lab.fund.balance, burned=lab.roster.burned, board=board)

def t_real_evidence():

    small = B.board_run(B.SET)
    check("real.set_below_burn_unchanged", 0 < small["r"]["share"] == B.SET < small["r"]["burned"] and
          small["gain"] == B.SET, (small["r"]["burned"], small["r"]["share"]))
    big = big_run(10 ** 15, 10 ** 16)
    b = big["r"]["burned"]
    check("real.set_above_burn_cut", b > 0 and big["r"]["share"] == b - 1 < b, (b, big["r"]["share"]))
    check("real.fund_pays_the_cut_amount", big["paid"] == b - 1 and big["fund"] == 10 ** 16 - (b - 1),
          (big["paid"], big["fund"]))
    check("real.stakes_burned_in_full", big["burned"] == b and big["board"].fund() == b, (big["burned"], b))
    check("real.second_presenter_nothing", big["again"]["share"] == 0 and big["again"]["burned"] == 0, big["again"])
    off = B.board_run(0)
    check("real.as_built_share_unchanged", off["r"]["share"] == off["r"]["burned"] // 10, off["r"])

def one_seat(P, stake=None):

    lab = Lab(P, seats=160, seed=5)
    seat = sorted(lab.roster.stake)[0]
    if stake is not None:
        lab.roster.stake[seat] = stake
    saved = core.read_notice, core.check_epoch, core.deser
    try:
        core.read_notice = lambda P_, R_, a, b: [seat]
        core.check_epoch = lambda P_, R_, head: 0
        core.deser = lambda x: type("H", (), {"spent_head": lambda self: None})()
        r = spread.Board(P, lab.roster).present(b"a", b"b", spread.fresh_address()[1])
    finally:
        core.read_notice, core.check_epoch, core.deser = saved
    return r

def t_one_seat():
    D = default_params()
    check("intro126.bounty_set", D.bounty_set == 10 ** 8 and core.bounty_set_on(D), D.bounty_set)
    r = one_seat(D, stake=22_000_000)
    check("one_seat.owed_below_burn", r["burned"] == 22_000_000 and r["share"] == 21_999_999 < r["burned"], r)
    r = one_seat(D, stake=10 ** 9)
    check("one_seat.large_stake_set_amount", r["burned"] == 10 ** 9 and r["share"] == 10 ** 8, r)
    r = one_seat(D, stake=1)
    check("one_seat.one_unit_owes_nothing", r["burned"] == 1 and r["share"] == 0, r)

def t_params():
    check("Params.unchanged", Params().bounty_set == 0 and not core.bounty_set_on(Params()))

def main():
    for t in (t_params, t_one_seat, t_real_evidence):
        t()
    npass = sum(x["pass"] for x in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
