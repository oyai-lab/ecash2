import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import stallredraw as sr
from ecash2.core import H, Lab, Params, Refused, node_key, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "stall_redraw_test.json")
EXTRA = {}

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(name, fn, why=None):
    try:
        fn()
        check(name, False, "went through")
    except (Refused, ValueError) as e:
        check(name, why is None or why in str(e), str(e)[:120])

def next_epoch(lab):
    lab.roster.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers})

def setup(seats=160, seed=7, **kw):
    kw.setdefault("stall_rotten", 0)
    P = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True, **kw))
    lab = Lab(P, seats=seats, seed=seed)
    a = lab.open_account("x", 2_000_000)
    lab.roster.slot_wait(a.head["round"] + 1)
    return P, lab, a.head

def stmts_for(lab, head, r, plan):

    by = {c.seat: c for c in lab.checkers}
    return {s: (d, sr.sign_stmt(by[s], head, r, d).hex()) for s, d in plan.items()}

def t_params():
    P = Params()
    check("params.off_by_default", P.stall_redraw is False and P.toll_by_jury is False and P.stall_redraws == 4)
    refused("params.stall_redraw_needs_seed_table", lambda: Params(stall_redraw=True))
    refused("params.toll_by_jury_needs_toll_net", lambda: Params(toll_by_jury=True))
    refused("params.stall_redraws_range", lambda: Params(**seed_preset("c32", stall_redraw=True, stall_redraws=0)))

def t_off():
    P = Params(**seed_preset("c32"))
    lab = Lab(P, seats=160, seed=3)
    a = lab.open_account("o", 2_000_000)
    lab.roster.slot_wait(a.head["round"] + 1)
    next_epoch(lab)
    refused("off.redraw_refused", lambda: sr.table(P, lab.roster, a.head, 1), "off")
    s0, c0 = sr.table(P, lab.roster, a.head, 0)
    check("off.table0_is_the_seed_table", len(s0) == P.m and len(c0) == P.v)

def t_table():
    P, lab, h = setup()
    R = lab.roster
    s0, c0 = sr.table(P, R, h, 0)
    refused("table.redraw_before_its_epoch", lambda: sr.table(P, R, h, 1), "has not begun")
    next_epoch(lab)
    s1, c1 = sr.table(P, R, h, 1)
    s1b, c1b = sr.table(P, R, h, 1)
    e1 = sr.table_epoch(P, R, h, 1)
    keys = [node_key(R, e1, s) for s in s1 + c1]
    check("table.sizes_and_epoch", len(s1) == P.m and len(c1) == P.v and e1 == h["epoch"] + 1 and
          all(s in R.epochs[e1] for s in s1 + c1), (len(s1), len(c1), e1))
    check("table.one_node_a_seat", None not in keys and len(set(keys)) == len(keys))
    check("table.fixed", (s1, c1) == (s1b, c1b))
    check("table.differs_from_table0", (s1, c1) != (s0, c0), f"{len(set(s0) & set(s1))} signer seats shared")
    refused("table.past_stall_redraws", lambda: sr.table(P, R, h, P.stall_redraws + 1), "not allowed")
    return P, lab, h, s0

def t_safety(P, lab, h, s0):
    R = lab.roster
    A, B = H("body-a"), H("body-b")
    k = P.m - P.n + 1
    silent = s0[:k]
    ans = s0[k:]
    st = stmts_for(lab, h, 1, {s: A for s in ans})
    got = sr.allowed(P, R, h, 1, st)
    check("stall.only_the_body_signed", got == A, f"{len(ans)} statements naming A, {len(silent)} silent")
    few = dict(list(st.items())[:k - 1])
    refused("wait.too_few_statements", lambda: sr.allowed(P, R, h, 1, few), "waits")
    full = stmts_for(lab, h, 1, {s: A for s in s0[:P.n]})
    refused("certified.nothing_to_redraw", lambda: sr.allowed(P, R, h, 1, full), "certified")
    u = 2 * P.n - P.m
    half = (P.m - u) // 2
    two = stmts_for(lab, h, 1, {**{s: A for s in s0[:half]}, **{s: B for s in s0[half:2 * half]}})
    refused("two.two_bodies_could_complete", lambda: sr.allowed(P, R, h, 1, two), "two bodies")
    none = stmts_for(lab, h, 1, {s: None for s in ans})
    check("stall.none_signed_any_body", sr.allowed(P, R, h, 1, none) is None)

    bad = dict(list(st.items())[:k - 1])
    s_x = ans[k]
    bad[s_x] = (A, st[ans[k + 1]][1])
    off = [c.seat for c in lab.checkers if c.seat not in s0][:3]
    bad.update(stmts_for(lab, h, 1, {}))
    by = {c.seat: c for c in lab.checkers}
    for s in off:
        by[s].behavior = "rotten"
        bad[s] = (A, sr.sign_stmt(by[s], h, 1, A).hex())
        by[s].behavior = "honest"
    refused("forged.not_counted", lambda: sr.allowed(P, R, h, 1, bad), "waits")
    fixed = dict(bad)
    fixed[s_x] = st[s_x]
    check("forged.true_ones_count", sr.allowed(P, R, h, 1, fixed) == A)
    signed = {s: A for s in ans}
    lie = dict(st)
    lie[ans[0]] = (None, sr.sign_stmt(by[ans[0]], h, 1, None).hex())
    check("convict.statement_against_own_signature", sr.conflicts(lie, signed) == [ans[0]] and
          sr.conflicts(st, signed) == [])

def t_rotten(lab, h, s0):

    R = lab.roster
    A = H("body-a")
    Pd = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True))
    k = Pd.m - Pd.n + 1
    st = stmts_for(lab, h, 1, {s: A for s in s0[k:]})
    check("rotten.default_is_2n_minus_m_minus_1", sr.rotten(Pd) == 2 * Pd.n - Pd.m - 1, sr.rotten(Pd))
    refused("rotten.stall_refused_with_default_bound", lambda: sr.allowed(Pd, R, h, 1, st), "waits")
    P2 = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True, stall_rotten=2))
    check("rotten.small_bound_binds_the_body", sr.allowed(P2, R, h, 1, st) == A)

    B = H("body-b")
    liars = s0[k:k + 3]
    lie = stmts_for(lab, h, 1, {**{s: A for s in s0[k + 3:]}, **{s: None for s in liars}})
    P3 = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True, stall_rotten=3))
    check("rotten.liars_within_the_bound_bind_the_body", sr.allowed(P3, R, h, 1, lie) == A and
          len(liars) + (P3.m - len(lie)) < P3.n)
    check("rotten.liars_convicted_by_their_signatures", sr.conflicts(lie, {s: B for s in liars}) == sorted(liars))

def t_cutover():

    from ecash2.core import body_digest
    out = {}
    for arm in ("other", "same", "late"):
        P = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True))
        lab = Lab(P, seats=160, seed=31)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        lab.roster.slot_wait(alice.head["round"] + 1)
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        h = c.spent_head()
        next_epoch(lab)
        if arm == "late":
            bob.pay([], [lab.credit(c, 0)])
            try:
                sr.mark(P, lab.roster, h, 1, body_digest(c.body))
                out[arm] = "marked"
            except Refused as e:
                out[arm] = "refused: " + str(e)[:60]
            continue
        sr.mark(P, lab.roster, h, 1, H("another body") if arm == "other" else body_digest(c.body))
        try:
            bob.pay([], [lab.credit(c, 0)])
            out[arm] = "folded"
        except Exception as e:
            out[arm] = f"refused: {type(e).__name__}: {str(e)[:80]}"
    check("cutover.other_body_refused_at_the_fold", out["other"].startswith("refused") and "redrawn" in out["other"],
          out["other"])
    check("cutover.bound_body_folds", out["same"] == "folded", out["same"])
    check("cutover.no_redraw_once_certified_and_folded", out["late"].startswith("refused"), out["late"])

def t_cutover_liars():

    from ecash2.core import body_digest, valid_signers
    P = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True))
    lab = Lab(P, seats=160, seed=37)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.roster.slot_wait(alice.head["round"] + 1)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    h = c.spent_head()
    R = lab.roster
    s0 = sr.table(P, R, h, 0)[0]
    on_x = valid_signers(P, R, c)
    next_epoch(lab)
    X = body_digest(c.body)
    liars, honest = on_x[:3], on_x[3:6]
    others = [s for s in s0 if s not in on_x][:2]
    st = stmts_for(lab, h, 1, {**{s: None for s in liars}, **{s: X for s in honest}, **{s: None for s in others}})
    forged = on_x[6]
    st[forged] = (None, st[liars[0]][1])
    m = sr.mark(P, R, h, 1, H("another body"), st)
    check("liars.only_verified_statements_kept", set(m["stmts"]) == set(liars) | set(honest) | set(others),
          len(m["stmts"]))
    try:
        bob.pay([], [lab.credit(c, 0)])
        got = "folded"
    except Exception as e:
        got = f"refused: {str(e)[:160]}"
    conf = R.__dict__.get("seed_conflicts", {}).get((h["account"], h["index"]), {})
    check("liars.other_body_refused_at_the_fold", got.startswith("refused") and "redrawn" in got, got)
    check("liars.exactly_the_liars_named", conf.get("named") == sorted(liars), (conf.get("named"), sorted(liars)))
    before = {s: R.stake.get(s, 0) for s in liars + honest}
    lab.burn_seed_conflicts()
    check("liars.burned_honest_kept", all(R.stake.get(s, 0) == 0 for s in liars) and
          all(R.stake.get(s, 0) == before[s] and before[s] > 0 for s in honest),
          {s: (before[s], R.stake.get(s, 0)) for s in liars + honest})
    ev = conf.get("evidence", ({}, None))[0]
    check("liars.evidence_rechecks", all(sr.conflicts({s: ev[s]}, {s: X}) == [s] for s in liars) and len(ev) == 3)

def t_two_redraws():

    from ecash2.core import body_digest, valid_signers
    P = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True, stall_rotten=0))
    lab = Lab(P, seats=160, seed=41)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.roster.slot_wait(alice.head["round"] + 1)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    h = c.spent_head()
    R = lab.roster
    on_x = valid_signers(P, R, c)
    X, A = body_digest(c.body), H("body A")
    next_epoch(lab)
    s1 = sr.table(P, R, h, 1)[0]
    both = [s for s in on_x if s in s1]
    liars = [s for s in on_x if s not in both][:3]
    st1 = stmts_for(lab, h, 1, {**{s: None for s in liars}, **{s: X for s in on_x if s not in liars}})
    m1 = sr.mark(P, R, h, 1, A, st1)
    next_epoch(lab)
    st2 = stmts_for(lab, h, 2, {s: A for s in s1})
    m2 = sr.mark(P, R, h, 2, A, st2)
    check("redraw2.both_transitions_kept", set(m2["trans"]) == {1, 2} and m2["trans"][1]["stmts"] == m1["stmts"] and
          len(m2["trans"][2]["stmts"]) == len(s1), (sorted(m2["trans"]), len(both)))
    check("redraw2.seats_on_both_tables", len(both) >= 1, f"{len(both)} seats signed X on table 0 and sit on table 1")
    try:
        bob.pay([], [lab.credit(c, 0)])
        got = "folded"
    except Exception as e:
        got = f"refused: {str(e)[:160]}"
    conf = R.__dict__.get("seed_conflicts", {}).get((h["account"], h["index"]), {})
    check("redraw2.late_x_refused", got.startswith("refused") and "redrawn" in got, got)
    check("redraw2.exactly_table0_liars_named", conf.get("named") == sorted(liars) and conf.get("table") == 0,
          (conf.get("named"), sorted(liars)))
    check("redraw2.no_seat_named_for_a_true_statement_on_table1", not (set(conf.get("named", [])) & set(both)),
          sorted(set(conf.get("named", [])) & set(both)))
    latest = m2["stmts"]
    old_rule = sorted(x for x in on_x if x in latest and latest[x][0] != X)
    EXTRA["redraw2_control"] = {"latest_statements_only_would_name": old_rule, "table0_liars": sorted(liars)}
    check("redraw2.control_latest_only_names_honest_and_misses_liars",
          set(old_rule) == set(both) and not (set(old_rule) & set(liars)), old_rule)
    before = {s: R.stake.get(s, 0) for s in both}
    lab.burn_seed_conflicts()
    check("redraw2.honest_on_both_tables_keep_stakes", all(R.stake.get(s, 0) == before[s] > 0 for s in both))

def t_statement_binds():

    P = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True))
    lab = Lab(P, seats=160, seed=31)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.roster.slot_wait(alice.head["round"] + 1)
    h, R = dict(alice.head), lab.roster
    s0 = sr.table(P, R, h, 0)[0]
    by = {c.seat: c for c in lab.checkers}
    X, k = H("body X, sent to a few signers"), P.m - P.n + 1
    xs, ns = s0[:k], s0[k:]
    st = {s: (X, sr.sign_stmt(by[s], h, 1, X).hex()) for s in xs}
    st.update({s: (None, sr.sign_stmt(by[s], h, 1, None).hex()) for s in ns})
    stake0 = {s: R.stake.get(s, 0) for s in s0}
    next_epoch(lab)
    b = sr.allowed(P, R, h, 1, st)
    sr.mark(P, R, h, 1, b, st)
    check("binds.redraw_bound_X", b == X)
    try:
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        got = f"certified with {len(c.sigs)} signatures, {len(set(c.sigs) & set(ns))} from none-staters"
    except Exception as e:
        got = f"refused: {type(e).__name__}: {str(e)[:120]}"
    check("binds.late_Y_not_certified", got.startswith("refused"), got)
    why = sr.stated_refuses(by[ns[0]], h, 0, H("body Y"))
    check("binds.none_stater_refuses_any_body", why is not None and "no body" in why, why)
    check("binds.x_stater_refuses_other_body_not_X", sr.stated_refuses(by[xs[0]], h, 0, H("body Y")) is not None and
          sr.stated_refuses(by[xs[0]], h, 0, X) is None)
    conf = R.__dict__.get("seed_conflicts", {}).get((h["account"], h["index"]))
    lab.burn_seed_conflicts()
    check("binds.no_honest_seat_named_or_burned", conf is None and all(R.stake.get(s, 0) == stake0[s] > 0 for s in s0),
          conf and conf.get("named"))
    carol, dave = lab.open_account("carol", 5_000_000), lab.open_account("dave", 0)
    lab.roster.slot_wait(carol.head["round"] + 1)
    c2 = carol.pay([{"payee": dave.account, "amount": 1_000}])
    check("binds.seats_without_a_statement_still_sign", len(c2.sigs) >= P.n, len(c2.sigs))

def t_toll():
    P, lab, h = setup(seed=11, toll_net=True, toll_by_jury=True)
    R = lab.roster
    s0, c0 = sr.table(P, R, h, 0)
    next_epoch(lab)
    s1, c1 = sr.table(P, R, h, 1)
    k = P.m - P.n + 1
    silent = set(s0[:k])
    signed_earlier = s0[k:]
    contrib = set(signed_earlier) | set(s1[:P.n]) | set(c1[:P.u])
    bodies = [{"new_head": {"account": h["account"], "index": h["index"] + 1}, "fee": 1_000_000},
              {"new_head": {"account": "y", "index": 1}, "fee": 500_000}]
    other = set(s0[k:])
    juries = {(h["account"], h["index"] + 1): contrib, ("y", 1): other}
    e = R.current()
    res = lab.toll_net_epoch(e, bodies, juries)
    sh = res["shares"]
    nk = lambda s: node_key(R, e, s)
    lost = {nk(s) for s in silent - contrib - other}
    check("toll.silent_drawn_seats_get_nothing", lost and not (lost & set(sh)), f"{len(lost)} silent seats")
    q1 = (1_000_000 - int(1_000_000 * P.toll_fund_share)) // len(contrib)
    q2 = (500_000 - int(500_000 * P.toll_fund_share)) // len(other)
    want = {}
    for s in contrib:
        want[nk(s)] = want.get(nk(s), 0) + q1
    for s in other:
        want[nk(s)] = want.get(nk(s), 0) + q2
    check("toll.each_jury_to_its_signers_and_approvers", sh == want, f"{len(sh)} paid")
    check("toll.total_kept", res["total"] == 1_500_000 and res["fund"] + sum(sh.values()) == 1_500_000,
          f"fund {res['fund']}")
    refused("toll.once_an_epoch", lambda: lab.toll_net_epoch(e, bodies, juries), "already netted")
    refused("toll.needs_jury_records", lambda: sr.toll_split(P, R, e, bodies, None), "needed")

def t_odds():
    rows = []
    for m, n, name in ((128, 86, "signers"), (32, 26, "checkers"), (256, 171, "wire")):
        for a in (0.99, 0.95, 0.90, 0.85, 0.80):
            rows.append({"jury": name, "m": m, "n": n, "availability": a, "stall": sr.stall_odds(m, n, a)})
    EXTRA["stall_odds_MODELED"] = rows
    r = {(x["jury"], x["availability"]): x["stall"] for x in rows}
    check("odds.signers_rise_as_availability_falls", r[("signers", 0.99)] < r[("signers", 0.80)])
    print("stall odds (MODELED, independent availability):")
    for x in rows:
        print(f"  {x['jury']:8} {x['n']}/{x['m']} at {x['availability']:.2f}: {x['stall']:.3e}")

def t_time():
    P = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True, m=128, n=86, v=32, u=26, stall_rotten=0))
    lab = Lab(P, seats=400, seed=5)
    a = lab.open_account("t", 2_000_000)
    lab.roster.slot_wait(a.head["round"] + 1)
    h = a.head
    s0, _ = sr.table(P, lab.roster, h, 0)
    next_epoch(lab)
    t = time.perf_counter()
    s1, c1 = sr.table(P, lab.roster, h, 1)
    d1 = time.perf_counter() - t
    st = stmts_for(lab, h, 1, {s: H("b") for s in s0[43:]})
    t = time.perf_counter()
    got = sr.allowed(P, lab.roster, h, 1, st)
    d2 = time.perf_counter() - t
    EXTRA["time_MEASURED"] = {"table1_draw_ms": round(d1 * 1e3, 2), "allowed_85_statements_ms": round(d2 * 1e3, 1)}
    P43 = Params(**seed_preset("c32", stall_redraw=True, distinct_nodes=True, m=128, n=86, v=32, u=26))
    check("rotten.default_43_at_128_of_86", sr.rotten(P43) == 43, sr.rotten(P43))
    refused("rotten.signer_stall_at_128_of_86_waits_with_43_rotten", lambda: sr.allowed(P43, lab.roster, h, 1, st),
            "waits")
    check("time.redraw_at_128_of_86", len(s1) == 128 and len(c1) == 32 and got == H("b"),
          f"draw {d1 * 1e3:.1f} ms, 85 statements checked {d2 * 1e3:.0f} ms (MEASURED, once a stalled payment)")

def main():
    t_params()
    t_off()
    P, lab, h, s0 = t_table()
    t_safety(P, lab, h, s0)
    t_rotten(lab, h, s0)
    t_cutover()
    t_cutover_liars()
    t_two_redraws()
    t_statement_binds()
    t_toll()
    t_odds()
    t_time()
    ok = all(r["pass"] for r in RES)
    print(f"{sum(r['pass'] for r in RES)} of {len(RES)} pass, {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": ok, "checks": RES, **EXTRA, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
