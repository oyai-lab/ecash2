import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2 import core, fund, spread
from ecash2.core import Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, default_params, seed_preset
from attacks import fork, shape

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "gapB", "bounty_set_test.json")
SEED = 10 ** 9
SET = 10 ** 6

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(f):
    try:
        f()
        return None
    except (Refused, Silent, Stall, DoubleSpendCaught, ValueError) as e:
        return getattr(e, "why", str(e)) or type(e).__name__

def t_params():
    D = default_params()
    check("params.intro126", D.payer_burn is False and D.bounty_set == 10 ** 8 and core.bounty_set_on(D), (
        D.payer_burn, D.bounty_set))
    P0 = Params()
    check("params.off_in_Params", P0.payer_burn is True and P0.bounty_set == 0 and not core.bounty_set_on(P0))
    E = Params(**seed_preset("intro126", payer_burn=True, bounty_set=0))
    check("params.earlier_intro126_when_asked", E.payer_burn is True and not core.bounty_set_on(E))
    check("params.bad_values_refused", all(refused(g) is not None for g in (
        lambda: Params(bounty_set=-1), lambda: Params(bounty_set=1.5), lambda: Params(payer_burn=1))))
    check("params.needs_fund", not core.bounty_set_on(Params(bounty_set=SET, withdrawal_fund=True)) and
          not core.bounty_set_on(Params(bounty_set=SET, fund_payouts=True)))

def caught_lab(burn, bset, anon=True):
    P = Params(**seed_preset("c32", call_timeout=60.0, payer_convict=True, caught_close=True, bounty_anon=anon,
                             bounty_bound=False, withdrawal_fund=True, fund_seed=SEED, fund_payouts=True,
                             payer_burn=burn, bounty_set=bset))
    lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=21)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    f = bo.claimed(lab.credit(c, 0))
    fa = bo.approvals(f, bo.bind([], [f, f]))
    req = bo.sign_owner(bo.build([], [fa, fa]))
    return P, lab, R, bo, req

def t_payer():

    out = {}
    for burn, bset in ((True, 0), (False, SET)):
        P, lab, R, bo, req = caught_lab(burn, bset)
        head, bd = req.body["old_head"], core.body_digest(req.body)
        bal0 = head.get("balance")
        sA = os.urandom(32)
        core.post_bounty_commit(P, R, core.bounty_commit(bd, core.bounty_tag(sA)))
        burned0 = R.burned
        rec = lab.report_caught(req, core.bounty_tag(sA))
        core.close_bounty_claims(P, R, head)
        got = core.claim_bounty(P, R, head, sA, "acct-fresh")
        out[(burn, bset)] = dict(rec=rec, got=got, burned=R.burned - burned0, acct=R.account_burned.get(bo.account),
                                 conv=bo.account in R.convicted, fund=lab.fund.balance, n=len(lab.fund.record),
                                 bal0=bal0, refused=core.payer_convicted(P, R, head), closed=lab.caught_closed(head)
                                 if hasattr(lab, "caught_closed") else None)
    old, new = out[(True, 0)], out[(False, SET)]
    check("payer.as_built_burns_and_pays", old["conv"] and old["burned"] == old["bal0"] > 0 and old["got"] and
          old["fund"] == SEED - old["got"], (old["burned"], old["got"]))
    check("payer.reported_and_refused", new["conv"] and new["refused"] and new["rec"] is not None, new["rec"])
    check("payer.nothing_burned", new["burned"] == 0 and new["acct"] == 0, (new["burned"], new["acct"]))
    check("payer.no_bounty", new["got"] is None and new["rec"]["share"] is None and new["fund"] == SEED and
          new["n"] == 1, (new["got"], new["fund"]))

    P, lab, R, bo, req = caught_lab(False, SET, anon=False)
    rec = lab.report_caught(req, "seat-finder")
    check("payer.open_finder_no_bounty", rec is not None and rec["share"] is None and lab.fund.balance == SEED and
          not getattr(R, "bounty", {}).get("seat-finder"), rec)

    P, lab, R, bo, req = caught_lab(False, 0, anon=False)
    rec = lab.report_caught(req, "seat-finder")
    check("payer.no_burn_alone_pays_nothing", rec["share"] == 0 and lab.fund.balance == SEED and R.burned == 0, rec)

def board_run(bset, apart=True, seed_amt=SEED):
    SMALL = dict(n=75, m=81, v=17, u=15)
    P = Params(**SMALL, board_bounty_apart=apart, withdrawal_fund=True, fund_seed=seed_amt, fund_payouts=True,
               bounty_set=bset)
    lab = Lab(P, seats=300, seed=7)
    w = lab.open_account("alice", 5_000_000)
    xa, ya = lab.open_account("alice_x", 0), lab.open_account("alice_y", 0)
    places, _ = shape(lab, w, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = fork(w, [{"payee": xa.account, "amount": 1_000_000}], skip_refusers=False)
    b = fork(w, [{"payee": ya.account, "amount": 1_000_000}], avoid=honest)
    board = spread.Board(P, lab.roster)
    sk, addr = spread.fresh_address()
    r = board.present(core.ser(a), core.ser(b), addr)
    again = board.present(core.ser(a), core.ser(b), spread.fresh_address()[1])
    anon = lab.open_account("anon", 0)
    before = anon.balance()
    why = None
    try:
        anon.pay([], [board.redeem(lab, addr, anon.account, sk.sign(spread.redeem_msg(addr, anon.account)).signature)])
    except Refused as e:
        why = e.why
    second = refused(lambda: board.redeem(lab, addr, anon.account,
                                          sk.sign(spread.redeem_msg(addr, anon.account)).signature))
    return dict(r=r, again=again, gain=anon.balance() - before, fund=lab.fund.balance, rec=lab.fund.record,
                burned=lab.roster.burned, why=why, second=second, board=board)

def t_board():

    old, new = board_run(0), board_run(SET)
    check("board.set_amount_owed", new["r"]["burned"] > 0 and new["r"]["share"] == SET, new["r"])
    check("board.paid_from_fund", new["gain"] == SET and new["fund"] == SEED - SET and
          new["rec"][-1]["kind"] == "bounty", (new["gain"], new["fund"]))
    check("board.stakes_burned_in_full", new["burned"] == old["burned"] == new["r"]["burned"] and
          new["board"].fund() == new["burned"], (new["burned"], old["burned"]))
    check("board.as_built_share_of_burn", old["r"]["share"] == old["r"]["burned"] // 10 and old["gain"] ==
          old["r"]["share"], old["r"])
    check("board.second_presenter_nothing", new["again"]["share"] == 0 and new["again"]["burned"] == 0, new["again"])
    check("board.paid_once", new["second"] is not None, new["second"])
    check("board.record_rechecks", fund.check(new["rec"], SEED) is None, fund.check(new["rec"], SEED))

    na = board_run(SET, apart=False)
    check("board.never_from_a_stake", na["gain"] == SET and na["board"].fund() == na["burned"] and
          na["fund"] == SEED - SET, (na["gain"], na["board"].fund(), na["burned"]))

    sh = board_run(SET, seed_amt=SET // 4)
    check("board.short_fund_pays_what_it_holds", sh["gain"] == SET // 4 and sh["fund"] == 0 and
          sh["rec"][-1]["unpaid"] == SET - SET // 4, (sh["gain"], sh["rec"][-1]))
    em = board_run(SET, seed_amt=0)
    check("board.empty_fund_refused_recorded_unpaid", em["why"] is not None and em["gain"] == 0 and
          em["rec"][-1]["unpaid"] == SET, (em["why"], em["rec"][-1]))

def t_double_payer():

    from ecash2.core import _burn_payer

    class R:
        pass
    for burn in (True, False):
        r = R()
        r.account_burned, r.burned = {}, 0
        _burn_payer(Params(payer_burn=burn), r, "acct", 700)
        if burn:
            check("double.as_built_burns", r.burned == 700 and r.account_burned["acct"] == 700)
        else:
            check("double.off_burns_nothing", r.burned == 0 and r.account_burned["acct"] == 0)

def t_payment_unchanged():

    res = []
    for kw in (dict(payer_burn=True, bounty_set=0), dict(payer_burn=False, bounty_set=10 ** 8)):
        P = Params(**seed_preset("c32", withdrawal_fund=True, fund_seed=SEED, fund_payouts=True, **kw))
        lab = Lab(P, seats=120, seed=3)
        a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
        c = a.pay([{"payee": b.account, "amount": 1_000_000}])
        b.pay([], [lab.credit(c, 0)])
        res.append((a.balance(), b.balance(), lab.fund.balance))
    check("payment.unchanged", res[0] == res[1], res)

def main():
    for t in (t_params, t_payer, t_board, t_double_payer, t_payment_unchanged):
        t()
    npass = sum(x["pass"] for x in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
