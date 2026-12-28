import dataclasses
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from nacl.signing import SigningKey
from ecash2 import cells as cl
from ecash2 import misstally
from ecash2.core import Lab, Params, Refused, seed_preset, stake_share
from ecash2.pools import Level, TierPools

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "node_cons_tier_test.json")
LOW, HIGH = 80, 80

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(name, fn, word):
    try:
        fn()
        check(name, False, "not refused")
    except Refused as e:
        check(name, word in str(e), e)

def PN(on=True, **more):
    kw = dict(miss_tally=True, tier_pools=True, distinct_nodes=True, node_cons_by_tier=on)
    kw.update(more)
    return Params(**seed_preset("c32", **kw))

def levels(P):
    k = stake_share(P)
    return [Level("low", 20_000_000, int(20_000_000 / k)), Level("high", 40_000_000, int(40_000_000 / k))]

def make_lab(P, size=12, seed=11):
    lab = Lab(P, seats=LOW + HIGH, seed=seed)
    r = lab.roster
    for c in lab.checkers[:LOW]:
        r.stake[c.seat] = 20_000_000
    for c in lab.checkers[LOW:]:
        r.stake[c.seat] = 40_000_000
    r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    tp = TierPools(P, levels(P), committee_size=size).attach(r)
    return lab, tp

def t_params():
    check("params.off_by_default", Params().node_cons_by_tier is False)
    try:
        Params(**seed_preset("c32", miss_tally=True, node_cons_by_tier=True))
        check("params.needs_tier_pools", False)
    except ValueError as e:
        check("params.needs_tier_pools", "node_cons_by_tier" in str(e), e)

def t_off():
    lab, tp = make_lab(PN(False))
    cs = tp.committees(lab.roster, lab.roster.current())
    seat_t = {s: t for s, (t, _) in tp.layout(lab.roster, lab.roster.current())["seat"].items()}
    check("off.one_node_committee_from_top", "node" in cs and not any(k.startswith("node:") for k in cs) and
          cs["node"] and all(seat_t[s] == "high" for s in cs["node"]), sorted(cs))

def t_draw():
    lab, tp = make_lab(PN(), size={"node": 12, "node:low": 9, "low": 10, "high": 10})
    r, e = lab.roster, lab.roster.current()
    cs = tp.committees(r, e)
    seat_t = {s: t for s, (t, _) in tp.layout(r, e)["seat"].items()}
    nl, nh = cs.get("node:low:0", []), cs.get("node:high:0", [])
    allm = [s for c in cs.values() for s in c]
    check("draw.own_tier_node_committees", "node" not in cs and len(nl) == 9 and len(nh) == 12 and
          all(seat_t[s] == "low" for s in nl) and all(seat_t[s] == "high" for s in nh),
          {k: len(v) for k, v in cs.items()})
    check("draw.no_seat_on_two", len(allm) == len(set(allm)), len(allm))
    tp2 = TierPools(tp.P, tp.levels, committee_size=tp.committee_size)
    check("draw.same_each_time", tp2.committees(r, e) == cs)
    lab.tick()
    e2 = r.current()
    check("draw.redrawn_each_epoch", tp.committees(r, e2)["node:low:0"] != nl, e2)

def sign_all(lab, seats, msg):
    return {s: lab.net.checkers[s].sk.sign(msg).signature.hex() for s in seats}

def t_cells_and_changes():
    lab, tp = make_lab(PN())
    r = lab.roster
    C = cl.Cells(r, cl.CellParams(rotten=0.05, fail_odds=1e-3, min_cells=2)).attach()
    tp.attach(r)
    e = r.current()
    nl, nh = tp.committee(r, "node:low:0", e), tp.committee(r, "node:high:0", e)
    check("cells.node_committee_by_tier", C.node_committee(e) == [] and C.node_committee(e, "low") == nl and
          C.node_committee(e, "high") == nh and nl and nh, (len(nl), len(nh)))
    seat_t = {s: t for s, (t, _) in tp.layout(r, e)["seat"].items()}
    lows = sorted(s for s, t in seat_t.items() if t == "low" and s not in nl)
    highs = sorted(s for s, t in seat_t.items() if t == "high" and s not in nh)
    keys = {c.seat: (c.bpk, c.bpop) for c in lab.checkers}

    new = SigningKey.generate()
    ch = [["admit", "n90001", bytes(new.verify_key).hex(), 20_000_000], ["remove", lows[0]],
          ["stake", lows[1], 25_000_000]]
    refused("refuse.no_tier_named", lambda: cl.apply_changes(C, ch, sign_all(lab, nl, cl.change_msg(e, ch, "low")),
                                                             keys, require_pop=False), "name the tier")
    q_high = sign_all(lab, nh, cl.change_msg(e, ch, "low"))
    refused("refuse.other_tier_committee_signs", lambda: cl.apply_changes(C, ch, q_high, keys, tier="low",
                                                                         require_pop=False), "two thirds")
    q_low_as_high = sign_all(lab, nl, cl.change_msg(e, ch, "low"))
    refused("refuse.replayed_as_other_tier", lambda: cl.apply_changes(C, ch, q_low_as_high, keys, tier="high",
                                                                      require_pop=False), "two thirds")
    bad = [["remove", highs[0]]]
    refused("refuse.low_committee_changes_high_seat",
            lambda: cl.apply_changes(C, bad, sign_all(lab, nl, cl.change_msg(e, bad, "low")), keys, tier="low",
                                     require_pop=False), "not of tier low")
    bad = [["admit", "n90002", bytes(SigningKey.generate().verify_key).hex(), 40_000_000]]
    refused("refuse.admit_at_other_tier_stake",
            lambda: cl.apply_changes(C, bad, sign_all(lab, nl, cl.change_msg(e, bad, "low")), keys, tier="low",
                                     require_pop=False), "admits only")
    bad = [["stake", lows[2], 40_000_000]]
    refused("refuse.restake_leaves_tier",
            lambda: cl.apply_changes(C, bad, sign_all(lab, nl, cl.change_msg(e, bad, "low")), keys, tier="low",
                                     require_pop=False), "leaves the tier")
    e2 = cl.apply_changes(C, ch, sign_all(lab, nl, cl.change_msg(e, ch, "low")), keys, tier="low",
                          require_pop=False)
    ok = "n90001" in r.epochs[e2] and lows[0] not in r.epochs[e2] and r.stake[lows[1]] == 25_000_000
    check("admit.low_committee_changes_low_tier", ok, f"epoch {e2}")

def t_partition():
    P = PN(tally_consensuses=2)
    lab, tp = make_lab(P, size=12)
    r = lab.roster
    C = cl.Cells(r, cl.CellParams(rotten=0.05, fail_odds=1e-3, min_cells=2)).attach()
    tp.attach(r)
    e = r.current()
    cs = tp.committees(r, e)
    seat_t = {s: t for s, (t, _) in tp.layout(r, e)["seat"].items()}
    names = sorted(k for k in cs if k.startswith("node:"))
    allm = [s for c in cs.values() for s in c]
    check("partition.two_committees_a_tier", names == ["node:high:0", "node:high:1", "node:low:0", "node:low:1"] and
          all(seat_t[s] == k.split(":")[1] for k in names for s in cs[k]) and len(allm) == len(set(allm)),
          {k: len(cs[k]) for k in names})
    part = {s: tp.node_part(r.epochs[e][s]) for s in seat_t}
    tiers = [lv.name for lv in tp.levels]
    same = all(misstally.consensus_of(P, r, e, s) == tiers.index(seat_t[s]) * 2 + part[s] for s in seat_t)
    split = {t: sorted(sum(1 for s in seat_t if seat_t[s] == t and part[s] == i) for i in (0, 1)) for t in tiers}
    check("partition.admitting_committee_is_tally_consensus", same and all(min(v) > 0 for v in split.values()),
          f"nodes per part {split}")
    keys = {c.seat: (c.bpk, c.bpop) for c in lab.checkers}
    n0 = tp.committee(r, "node:low:0", e)
    lows1 = sorted(s for s in seat_t if seat_t[s] == "low" and part[s] == 1 and s not in sum(cs.values(), []))
    lows0 = sorted(s for s in seat_t if seat_t[s] == "low" and part[s] == 0 and s not in sum(cs.values(), []))
    bad = [["remove", lows1[0]]]
    refused("partition.other_part_seat_refused",
            lambda: cl.apply_changes(C, bad, sign_all(lab, n0, cl.change_msg(e, bad, "low", 0)), keys, tier="low",
                                     part=0, require_pop=False), "another part")
    k1 = next(k for k in (bytes(SigningKey.generate().verify_key).hex() for _ in range(64)) if tp.node_part(k) == 1)
    k0 = next(k for k in (bytes(SigningKey.generate().verify_key).hex() for _ in range(64)) if tp.node_part(k) == 0)
    bad = [["admit", "n91001", k1, 20_000_000]]
    refused("partition.admit_other_part_refused",
            lambda: cl.apply_changes(C, bad, sign_all(lab, n0, cl.change_msg(e, bad, "low", 0)), keys, tier="low",
                                     part=0, require_pop=False), "answers to part 1")
    ch = [["admit", "n91002", k0, 20_000_000], ["remove", lows0[0]]]
    n1 = tp.committee(r, "node:low:1", e)
    refused("partition.other_part_committee_signs",
            lambda: cl.apply_changes(C, ch, sign_all(lab, n1, cl.change_msg(e, ch, "low", 0)), keys, tier="low",
                                     part=0, require_pop=False), "two thirds")
    e2 = cl.apply_changes(C, ch, sign_all(lab, n0, cl.change_msg(e, ch, "low", 0)), keys, tier="low", part=0,
                          require_pop=False)
    check("partition.own_part_committee_changes", "n91002" in r.epochs[e2] and lows0[0] not in r.epochs[e2], e2)

def slots(lab, k, tag, tier=None):
    out = []
    for i in range(k):
        a = lab.open_account(f"{tag}{i}", 2_000_000, **({"tier": tier} if tier else {}))
        lab.roster.slot_wait(a.head["round"] + 1)
        out.append(a.head)
    return out

def t_tally():
    P = PN(tally_consensuses=2)
    P1 = dataclasses.replace(P, node_cons_by_tier=False, tally_consensuses=1)
    lab, tp = make_lab(P)
    r = lab.roster
    heads = slots(lab, 3, "lo") + slots(lab, 3, "hi", tier="high")
    e = r.current()
    seat_t = {s: t for s, (t, _) in tp.layout(r, e)["seat"].items()}
    pool = sorted(seat_t)
    quiet = random.Random(5).sample([s for s in pool if seat_t[s] == "low"], 3) + \
        random.Random(6).sample([s for s in pool if seat_t[s] == "high"], 3)
    lab.set_behavior(quiet, "silent")
    sts = [(h, misstally.statements(lab, h)) for h in heads]
    one = misstally.TallyBook(P1)
    for h, st in sts:
        lab.tally_send(h, st)
        one.send(P1, r, h, st)
    book = r.tally_book
    names = [lv.name for lv in tp.levels]
    right = all(seat_t[x] == names[t.cid // P.tally_consensuses] for t in book.tallies for (_sl, x) in t.pending)
    used = sorted(t.cid for t in book.tallies if t.pending)
    check("tally.own_tier_consensus_only", len(book.tallies) == 4 and right and
          {c // 2 for c in used} == {0, 1}, f"consensuses holding statements {used}")
    h, st = next((h2, st2) for h2, st2 in sts if any(seat_t[s[1]] == "high" for s in st2))
    wrong = [s for s in st if seat_t[s[1]] == "high"]
    t0 = book.tallies[0]
    nref = len(t0.refused)
    t0.take(P, r, h, wrong)
    check("tally.other_tier_refused", len(t0.refused) - nref == len(wrong) and wrong, len(wrong))
    a = {u: len(v) for u, v in lab.tally_close(e).items()}
    b = {u: len(v) for u, v in one.close(P1, r, e).items()}
    check("tally.same_proven_as_one_consensus", a == b and a, f"{a} vs {b}")

def main():
    t_params()
    t_off()
    t_draw()
    t_cells_and_changes()
    t_partition()
    t_tally()
    ok = sum(1 for x in RES if x["pass"])
    print(f"{ok} of {len(RES)} in {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"test": "node_cons_tier_test", "voice": "rule", "pass": ok, "of": len(RES),
               "seconds": round(time.time() - T0, 1), "checks": RES}, open(OUT, "w"), indent=1)
    sys.exit(0 if ok == len(RES) else 1)

if __name__ == "__main__":
    main()
