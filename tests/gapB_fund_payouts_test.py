import copy, json, os, statistics, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2 import core, fund, spread
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, default_params, seed_preset,
                         signer_places, verifier_places)
from attacks import fork, shape

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "gapB", "fund_payouts_test.json")
SEED = 10 ** 9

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
    check("params.on_in_intro126", D.fund_payouts is True and D.withdrawal_fund is True and D.fund_whole_epochs == 3)
    check("params.off_in_Params", Params().fund_payouts is False)
    check("params.off_in_intro126_when_asked", Params(**seed_preset("intro126", fund_payouts=False)).fund_payouts
          is False)
    check("params.withdrawal_fund_off_still_builds",
          Params(**seed_preset("intro126", withdrawal_fund=False)).withdrawal_fund is False)
    check("params.bad_window_refused", refused(lambda: Params(fund_payouts=True, fund_whole_epochs=0)) is not None)

def t_fund_alone():
    f = fund.WithdrawalFund(1000)
    r = f.pay("whole", "c1:0", 300)
    check("pay.whole_paid", r["paid"] == 300 and r["unpaid"] == 0 and f.balance == 700, r)
    check("pay.once_a_ref", refused(lambda: f.pay("whole", "c1:0", 300)) is not None and f.balance == 700)
    r = f.pay("bounty", "c1:0", 200)
    check("pay.bounty_same_ref_other_kind", r["paid"] == 200 and f.balance == 500, r)
    r = f.pay("bounty", "b2", 900)
    check("pay.short_fund_pays_what_it_holds", r["paid"] == 500 and r["unpaid"] == 400 and f.balance == 0, r)
    check("pay.bad_inputs_refused", all(refused(g) is not None for g in (
        lambda: f.pay("gift", "x", 1), lambda: f.pay("whole", "", 1), lambda: f.pay("whole", "y", 0),
        lambda: f.pay("whole", "y", 1.5))))
    f.credit(0, 50)
    rec = f.record
    check("check.record_holds", fund.check(rec, 1000) is None, fund.check(rec, 1000))

    def tampered(i, k, v):
        t = copy.deepcopy(rec)
        t[i][k] = v
        return fund.check(t, 1000)
    cases = {"whole_over_owed": tampered(1, "amount", 301), "owed_changed": tampered(1, "owed", 299),
             "unpaid_hidden": tampered(3, "unpaid", 0), "short_overpaid": tampered(3, "amount", 600),
             "kind_changed": tampered(2, "kind", "gift"), "balance": tampered(2, "balance", 600)}
    check("check.every_tampering_caught", all(v is not None for v in cases.values()), cases)
    dup = copy.deepcopy(rec[:3]) + [dict(copy.deepcopy(rec[2]))]
    check("check.repeated_payout_caught", fund.check(dup, 1000) is not None)

def double_spend_lab(seed, late=0):

    P = Params(**seed_preset("c32", withdrawal_fund=True, fund_seed=SEED, fund_payouts=True))
    lab = Lab(P, seats=200, seed=seed)
    a, b, c = lab.open_account("a", 50_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    for s in signer_places(P, r, a.head) + verifier_places(P, r, a.head):
        lab.net.checkers[s].behavior = "rotten"
    x = a.collect(a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=r.current()))
    a.acceptance(x)
    y = a.collect(a.build([{"payee": c.account, "amount": 2_000_000}], [], epoch=r.current()))
    a.acceptance(y)
    b.pay([], [lab.credit(x, 0)])
    if late:
        lab.tick(late)
    why = refused(lambda: c.pay([], [lab.credit(y, 0)]))
    return P, lab, a, b, c, x, y, why

def t_make_whole():
    P, lab, a, b, c, x, y, why = double_spend_lab(12)
    check("whole.second_payee_refused_at_fold", why is not None and "double spend" in str(why), why)
    b0 = lab.fund.balance
    t = time.perf_counter()
    res = lab.make_whole(c, lab.credit(y, 0))
    dt = time.perf_counter() - t
    check("whole.paid_from_fund", res["paid"] == 2_000_000 and res["unpaid"] == 0 and
          lab.fund.balance == b0 - 2_000_000, res)
    before = c.balance()
    c.pay([], [res["wire"]])
    check("whole.payee_folds_the_payout", c.balance() - before == 2_000_000, c.balance() - before)
    check("whole.once", refused(lambda: lab.make_whole(c, lab.credit(y, 0))) is not None and
          lab.fund.balance == b0 - 2_000_000)
    check("whole.first_payee_not_paid", refused(lambda: lab.make_whole(b, lab.credit(x, 0))) is not None)
    check("whole.only_the_payee", refused(lambda: lab.make_whole(b, lab.credit(y, 0))) is not None)
    line = lab.fund.record[-1]
    check("whole.public_line_names_no_account", line["kind"] == "whole" and c.account not in json.dumps(line) and
          line["ref"].startswith(y.digest().hex()), line)
    burned = lab.burn_seed_conflicts()
    named = lab.roster.seed_conflicts[(y.spent_head()["account"], y.spent_head()["index"])]["named"]
    check("whole.burn_unchanged", len(burned) == 1 and named and all(s in lab.roster.tombstoned for s in named),
          len(named))
    check("whole.record_rechecks", fund.check(lab.fund.record, SEED) is None, fund.check(lab.fund.record, SEED))
    check("whole.timing_one_payout_under_1s", dt < 1.0, f"{dt * 1e3:.1f} ms (MEASURED, 2-core cloud container)")

    d = lab.open_account("d", 0)
    a2 = lab.open_account("a2", 5_000_000)
    for s in lab.net.checkers:
        lab.net.checkers[s].behavior = "honest"
    z = a2.collect(a2.build([{"payee": d.account, "amount": 500_000}], [], epoch=lab.roster.current()))
    a2.acceptance(z)
    check("whole.honest_credit_not_paid", refused(lambda: lab.make_whole(d, lab.credit(z, 0))) is not None)

    P2, lab2, a2_, b2, c2, x2, y2, why2 = double_spend_lab(12, late=3)
    w = refused(lambda: lab2.make_whole(c2, lab2.credit(y2, 0)))
    check("late.refused_and_unpaid", why2 is not None and w is not None and "late" in str(w) and
          lab2.fund.balance == SEED, (why2, w))
    P3, lab3, a3, b3, c3, x3, y3, why3 = double_spend_lab(12, late=2)
    res3 = refused(lambda: lab3.make_whole(c3, lab3.credit(y3, 0)))
    check("late.within_three_epochs_paid", res3 is None and lab3.fund.balance == SEED - 2_000_000, res3)

    Poff = Params(**seed_preset("c32"))
    lab4 = Lab(Poff, seats=200, seed=12)
    check("off.make_whole_refused", refused(lambda: lab4.make_whole(c, lab.credit(y, 0))) is not None)

def t_bounty():
    SMALL = dict(n=75, m=81, v=17, u=15)
    out = {}
    for on in (True, False):
        P = Params(**SMALL, board_bounty_apart=True, withdrawal_fund=True, fund_seed=SEED, fund_payouts=on)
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
        anon = lab.open_account("anon", 0)
        before = anon.balance()
        anon.pay([], [board.redeem(lab, addr, anon.account, sk.sign(spread.redeem_msg(addr, anon.account)).signature)])
        out[on] = dict(r=r, gain=anon.balance() - before, fund=lab.fund.balance, rec=lab.fund.record,
                       burned=lab.roster.burned)
    on, off = out[True], out[False]
    check("bounty.paid_from_fund", on["fund"] == SEED - on["r"]["share"] and on["rec"][-1]["kind"] == "bounty" and
          on["gain"] == on["r"]["share"] > 0, (on["fund"], on["r"]["share"], on["gain"]))
    check("bounty.burn_unchanged", on["burned"] == off["burned"] and on["r"]["burned"] == off["r"]["burned"],
          (on["burned"], off["burned"]))
    check("bounty.off_fund_untouched", off["fund"] == SEED and len(off["rec"]) == 1)
    check("bounty.record_rechecks", fund.check(on["rec"], SEED) is None)

def t_bounty_caught():

    for on in (True, False):
        P = Params(**seed_preset("c32", call_timeout=60.0, payer_convict=True, caught_close=True, bounty_anon=True,
                                 bounty_bound=False, withdrawal_fund=True, fund_seed=SEED, fund_payouts=on))
        lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=21)
        R = lab.roster
        al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
        c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
        f = bo.claimed(lab.credit(c, 0))
        fa = bo.approvals(f, bo.bind([], [f, f]))
        req = bo.sign_owner(bo.build([], [fa, fa]))
        head, bd = req.body["old_head"], core.body_digest(req.body)
        sA = os.urandom(32)
        core.post_bounty_commit(P, R, core.bounty_commit(bd, core.bounty_tag(sA)))
        lab.report_caught(req, core.bounty_tag(sA))
        core.close_bounty_claims(P, R, head)
        got = core.claim_bounty(P, R, head, sA, "acct-fresh")
        again = core.claim_bounty(P, R, head, sA, "acct-other")
        bal = lab.fund.balance
        if on:
            check("caught.claim_paid_from_fund", got and bal == SEED - got and lab.fund.record[-1]["kind"] == "bounty"
                  and again is None and fund.check(lab.fund.record, SEED) is None, (got, bal))
        else:
            check("caught.off_fund_untouched", got and bal == SEED and len(lab.fund.record) == 1, (got, bal))

def main():
    for t in (t_params, t_fund_alone, t_make_whole, t_bounty, t_bounty_caught):
        t()
    npass = sum(x["pass"] for x in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
