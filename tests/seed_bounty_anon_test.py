import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Stall, seed_preset, head_digest, body_digest,
                         signer_places, bounty_tag, bounty_commit, post_bounty_commit, close_bounty_claims,
                         claim_bounty)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "bounty_anon",
                   "seed_bounty_anon_test.json")
PRESET = os.environ.get("ECASH2_SEED_PRESET", "c32")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(anon=True, **more):
    kw = dict(call_timeout=60.0, payer_convict=True, caught_close=True, bounty_anon=anon,
              bounty_bound=False)
    kw.update(more)
    return Params(**seed_preset(PRESET, **kw))

def double_fold_req(bo, credit):
    f = bo.claimed(credit)
    fa = bo.approvals(f, bo.bind([], [f, f]))
    return bo.sign_owner(bo.build([], [fa, fa]))

def setup(seed, anon=True):
    P = P_of(anon)
    lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=seed)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    req = double_fold_req(bo, lab.credit(c, 0))
    return P, lab, R, al, bo, req

def t_params():
    check("params.off_by_default", Params().bounty_anon is False)
    bad = []
    for kw in (dict(bounty_anon=True), dict(bounty_anon=True, payer_convict=True, **seed_preset("c32")),
               dict(bounty_anon=1, caught_close=True, payer_convict=True, **seed_preset("c32"))):
        try:
            Params(**kw)
            bad.append(sorted(kw))
        except ValueError:
            pass
    check("params.refused_without_caught_close_or_not_bool", not bad, bad)

def names_in(R, lab):
    seats = {c.seat for c in lab.checkers}
    words = seats | {"alice", "bob"}
    blob = repr((getattr(R, "caught", {}), getattr(R, "bounty_commits", {}), getattr(R, "bounty", {})))
    return [w for w in words if f"'{w}'" in blob]

def t_first():
    P, lab, R, al, bo, req = setup(21)
    hd_head = req.body["old_head"]
    bd = body_digest(req.body)
    sA, sB, sC = os.urandom(32), os.urandom(32), os.urandom(32)
    tA, tB, tC = bounty_tag(sA), bounty_tag(sB), bounty_tag(sC)
    bal = hd_head.get("balance")
    burned0 = R.burned
    post_bounty_commit(P, R, bounty_commit(bd, tA))
    t = time.time()
    rec = lab.report_caught(req, tA)
    secs = time.time() - t
    post_bounty_commit(P, R, bounty_commit(bd, tB))
    lab.report_caught(req, tB)
    lab.report_caught(req, tC)
    share = int(bal * 0.5)
    check("first.payer_convicted_stake_burned_whole", bo.account in R.convicted and R.burned - burned0 == bal,
          f"burned {R.burned - burned0} of {bal}; broadcast {secs:.2f} s")
    check("first.nothing_paid_before_window_closes", getattr(R, "bounty_paid", 0) == 0 and not getattr(R, "bounty", {})
          and claim_bounty(P, R, hd_head, sA, "acct-fresh") is None)
    check("first.claims_are_tags_with_a_prior_commit", set(rec["claims"]) == {tA, tB}, sorted(rec["claims"].values()))
    win = close_bounty_claims(P, R, hd_head)
    check("first.first_commit_wins", win == tA)
    check("first.relay_and_uncommitted_claim_nothing",
          claim_bounty(P, R, hd_head, sB, "acct-relay") is None and claim_bounty(P, R, hd_head, sC, "acct-c") is None)
    got = claim_bounty(P, R, hd_head, sA, "acct-fresh")
    check("first.winner_claims_share_to_named_account_from_fund",
          got == share and R.bounty_credit.get("acct-fresh") == share and R.bounty_paid == share and
          R.burned - burned0 == bal and share < bal,
          f"bounty {got} of stake {bal}; stake burned {R.burned - burned0} (never paid from it)")
    check("first.second_claim_refused", claim_bounty(P, R, hd_head, sA, "acct-other") is None and
          R.bounty_paid == share)
    check("first.book_holds_no_name", not names_in(R, lab) and rec["finder"] == tA, names_in(R, lab))

def t_earlier():
    P, lab, R, al, bo, req = setup(22)
    hd_head = req.body["old_head"]
    bd = body_digest(req.body)
    sA, sD = os.urandom(32), os.urandom(32)
    post_bounty_commit(P, R, bounty_commit(bd, bounty_tag(sD)))
    post_bounty_commit(P, R, bounty_commit(bd, bounty_tag(sA)))
    lab.report_caught(req, bounty_tag(sA))
    lab.report_caught(req, bounty_tag(sD))
    win = close_bounty_claims(P, R, hd_head)
    check("earlier.first_commit_wins_over_first_reveal", win == bounty_tag(sD))
    check("earlier.later_commit_claims_nothing", claim_bounty(P, R, hd_head, sA, "a") is None and
          claim_bounty(P, R, hd_head, sD, "d") is not None)
    lab.report_caught(req, bounty_tag(os.urandom(32)))
    check("earlier.no_claim_after_window", len(R.caught[head_digest(hd_head)]["claims"]) == 2)

def t_seat():
    P = P_of()
    lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=23)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 1_000_000)
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    req = double_fold_req(bo, lab.credit(c, 0))
    try:
        bo.collect(req)
        got = "certified"
    except (Stall, Refused) as e:
        got = type(e).__name__
    hd_head = req.body["old_head"]
    rec = getattr(R, "caught", {}).get(head_digest(hd_head))
    sp = signer_places(P, R, hd_head)
    check("seat.signer_refuses_and_reveals_under_a_tag", got != "certified" and rec is not None and
          bo.account in R.convicted and all(str(t).startswith("bty:") for t in rec["claims"]) and
          not names_in(R, lab), f"{got}; {len(rec['claims']) if rec else 0} tags")
    win = close_bounty_claims(P, R, hd_head)
    owner = [s for s in sp if getattr(lab.net.checkers[s], "_bounty_secret", None) is not None and
             bounty_tag(lab.net.checkers[s]._bounty_secret) == win]
    paid = claim_bounty(P, R, hd_head, lab.net.checkers[owner[0]]._bounty_secret, "seat-fresh") if owner else None
    check("seat.the_finding_seat_claims_with_its_own_secret", len(owner) == 1 and paid == rec["share"] and paid > 0, paid)

def t_off():
    P, lab, R, al, bo, req = setup(24, anon=False)
    bal = req.body["old_head"].get("balance")
    rec = lab.report_caught(req, "x-outsider")
    check("off.named_finder_paid_at_once_as_before", rec["finder"] == "x-outsider" and
          R.bounty.get("x-outsider") == int(bal * 0.5) and "claims" not in rec and
          post_bounty_commit(P, R, "c") is None and close_bounty_claims(P, R, req.body["old_head"]) is None)

def main():
    t_params()
    t_first()
    t_earlier()
    t_seat()
    t_off()
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} pass, {time.time() - T0:.0f} s", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"preset": PRESET, "pass": n, "total": len(RES), "seconds": round(time.time() - T0, 1), "checks": RES},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
