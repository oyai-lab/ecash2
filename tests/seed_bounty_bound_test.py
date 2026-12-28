import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Stall, seed_preset, head_digest, body_digest,
                         signer_places, bounty_tag, bounty_commit, post_bounty_commit, close_bounty_claims,
                         claim_bounty, bounty_tag_of, make_bounty_claim, accept_bounty_claim)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "bounty_anon",
                   "seed_bounty_bound_test.json")
PRESET = os.environ.get("ECASH2_SEED_PRESET", "c32")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(bound=True, **more):
    kw = dict(call_timeout=60.0, payer_convict=True, caught_close=True, bounty_anon=True, bounty_bound=bound)
    kw.update(more)
    return Params(**seed_preset(PRESET, **kw))

def double_fold_req(bo, credit):
    f = bo.claimed(credit)
    fa = bo.approvals(f, bo.bind([], [f, f]))
    return bo.sign_owner(bo.build([], [fa, fa]))

def setup(seed, bound=True):
    P = P_of(bound)
    lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=seed)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    req = double_fold_req(bo, lab.credit(c, 0))
    return P, lab, R, al, bo, req

def names_in(R, lab):
    seats = {c.seat for c in lab.checkers}
    words = seats | {"alice", "bob"}
    blob = repr((getattr(R, "caught", {}), getattr(R, "bounty_commits", {}), getattr(R, "bounty", {})))
    return [w for w in words if f"'{w}'" in blob]

def t_params():
    check("params.off_by_default", Params().bounty_bound is False)
    bad = []
    base = dict(call_timeout=60.0, payer_convict=True, caught_close=True, **seed_preset("c32"))
    for kw in (dict(bounty_bound=True), dict(bounty_bound=1, bounty_anon=True)):
        try:
            Params(**dict(base, **kw))
            bad.append(sorted(kw))
        except ValueError:
            pass
    check("params.needs_bounty_anon_bool", not bad, bad)

def caught(P, lab, R, req, secret):
    bd = body_digest(req.body)
    t = bounty_tag_of(P, secret)
    post_bounty_commit(P, R, bounty_commit(bd, t))
    lab.report_caught(req, t)
    return t

def t_asbuilt():
    P, lab, R, al, bo, req = setup(31, bound=False)
    head = req.body["old_head"]
    sA = os.urandom(32)
    tA = caught(P, lab, R, req, sA)
    win = close_bounty_claims(P, R, head)
    stolen = claim_bounty(P, R, head, sA, "acct-thief")
    mine = claim_bounty(P, R, head, sA, "acct-A")
    check("asbuilt.copied_claim_takes_bounty", win == tA and stolen is not None and mine is None and
          R.bounty_credit.get("acct-thief") == stolen, f"thief paid {stolen}; finder {mine} (model 35 b, as found)")

def t_bound():
    P, lab, R, al, bo, req = setup(32)
    head = req.body["old_head"]
    bal = head.get("balance")
    sA, sT = os.urandom(32), os.urandom(32)
    tA = caught(P, lab, R, req, sA)
    check("bound.nothing_before_window", accept_bounty_claim(P, R, head, make_bounty_claim(sA, head, "acct-A")) is None)
    win = close_bounty_claims(P, R, head)
    cA = make_bounty_claim(sA, head, "acct-A")
    check("bound.claim_holds_no_secret", sA.hex() not in repr(cA) and set(cA) == {"vk", "sig", "to"})
    check("bound.readdressed_copy_refused", accept_bounty_claim(P, R, head, dict(cA, to="acct-thief")) is None)
    check("bound.copier_own_key_refused", accept_bounty_claim(P, R, head, make_bounty_claim(sT, head, "acct-thief"))
          is None and claim_bounty(P, R, head, sT, "acct-thief") is None)
    other = dict(head, index=head.get("index", 0) + 1)
    check("bound.claim_for_another_slot_refused",
          accept_bounty_claim(P, R, head, make_bounty_claim(sA, other, "acct-A")) is None)
    t = time.perf_counter()
    got = accept_bounty_claim(P, R, head, cA)
    ms = (time.perf_counter() - t) * 1000
    share = int(bal * 0.5)
    check("bound.winner_paid_once_to_signed_account", win == tA and got == share and
          R.bounty_credit.get("acct-A") == share and "acct-thief" not in R.bounty_credit and
          accept_bounty_claim(P, R, head, cA) is None and R.bounty_paid == share,
          f"paid {got}; claim checked in {ms:.2f} ms (MEASURED)")

def t_order():
    P, lab, R, al, bo, req = setup(33)
    head = req.body["old_head"]
    bd = body_digest(req.body)
    sA, sB = os.urandom(32), os.urandom(32)
    tA = caught(P, lab, R, req, sA)
    post_bounty_commit(P, R, bounty_commit(bd, bounty_tag_of(P, sB)))
    lab.report_caught(req, bounty_tag_of(P, sB))
    win = close_bounty_claims(P, R, head)
    check("order.first_commit_wins", win == tA and claim_bounty(P, R, head, sB, "acct-B") is None and
          claim_bounty(P, R, head, sA, "acct-A") is not None)
    check("order.book_holds_no_name", not names_in(R, lab), names_in(R, lab))

def t_seat():
    P = P_of()
    lab = Lab(P, seats=max(120, P.m + P.v + 40), seed=34)
    R = lab.roster
    al, bo = lab.open_account("alice", 5_000_000), lab.open_account("bob", 1_000_000)
    c = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    req = double_fold_req(bo, lab.credit(c, 0))
    try:
        bo.collect(req)
        got = "certified"
    except (Stall, Refused) as e:
        got = type(e).__name__
    head = req.body["old_head"]
    rec = getattr(R, "caught", {}).get(head_digest(head))
    win = close_bounty_claims(P, R, head)
    sp = signer_places(P, R, head)
    owner = [s for s in sp if getattr(lab.net.checkers[s], "_bounty_secret", None) is not None and
             bounty_tag_of(P, lab.net.checkers[s]._bounty_secret) == win]
    paid = claim_bounty(P, R, head, lab.net.checkers[owner[0]]._bounty_secret, "seat-fresh") if owner else None
    check("seat.finder_seat_claims_bound", got != "certified" and rec is not None and len(owner) == 1 and
          paid == rec["share"] and paid > 0, f"{got}; paid {paid}")

def main():
    for t in (t_params, t_asbuilt, t_bound, t_order, t_seat):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} pass, {time.time() - T0:.0f} s", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"preset": PRESET, "pass": n, "total": len(RES), "seconds": round(time.time() - T0, 1), "checks": RES},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
