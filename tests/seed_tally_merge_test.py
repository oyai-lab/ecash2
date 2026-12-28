import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_tally_merge_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def slots(lab, k, tag):
    out = []
    for i in range(k):
        a = lab.open_account(f"{tag}{i}", 2_000_000)
        lab.roster.slot_wait(a.head["round"] + 1)
        out.append(a.head)
    return out

check("params.off_by_default", Params().tally_merge is False)
P = Params(**seed_preset("c32", miss_tally=True, tally_consensuses=3, tally_merge=True))
lab = Lab(P, seats=160, seed=41)
heads = slots(lab, 8, "p")
seats = sorted(c.seat for c in lab.checkers)
cnt = {s: sum(1 for h in heads if misstally.jury_of(P, lab.roster, h, s) is not None) for s in seats}

e0 = misstally.slot(heads[0])[3]
cons = {s: misstally.consensus_of(P, lab.roster, e0, s) for s in seats}
order = sorted(seats, key=lambda s: (-cnt[s], s))
quiet = order[:1]
quiet += [next(s for s in order if cons[s] != cons[quiet[0]])]
quiet += [next(s for s in order if s not in quiet)]
lab.set_behavior(quiet, "silent")
stmts = [st for h in heads for st in misstally.statements(lab, h)]
lab.set_behavior(quiet, "honest")
ns = len(stmts)
lists = misstally.juror_lists(stmts)
e = lab.roster.current()

def proven_of(book):
    return {u: sorted(tuple(ev["slot"]) + (ev["accused"], tuple(ev["signers"])) for ev in v)
            for u, v in book.close(P, lab.roster, e).items()}

each = misstally.TallyBook(P)
t = time.perf_counter()
ke = sum(each.send(P, lab.roster, h, [st for st in stmts if st[0] == misstally.slot(h)]) for h in heads)
te = time.perf_counter() - t
pe = proven_of(each)
t = time.perf_counter()
km = lab.tally_send_batch(heads, lists)
tm = time.perf_counter() - t
pm = proven_of(lab.roster.tally_book)
check("merge.same_statements_kept_and_same_proven_misses", ke == km == ns and pe == pm and pm,
      f"{km} of {ns} statements kept; {sum(len(v) for v in pm.values())} proven misses on {len(pm)} nodes")
ok_order = all(all(misstally._order(a) <= misstally._order(b) for a, b in zip(v, v[1:])) for v in lists.values())
m = list(misstally.merged(lists))
check("merge.each_list_in_order_and_the_merge_in_order",
      ok_order and all(misstally._order(a) <= misstally._order(b) for a, b in zip(m, m[1:])) and len(m) == ns, len(m))
parts = {}
for st in m:
    parts.setdefault(misstally.consensus_of(P, lab.roster, st[0][3], st[1]), []).append(st[0])
grouped = all(len({s for s in v}) == len([1 for i, s in enumerate(v) if i == 0 or s != v[i - 1]]) for v in parts.values())
check("merge.each_consensus_gets_its_part_grouped_by_payment", grouped and len(parts) >= 2, sorted(parts))
j = next(iter(sorted(lists, key=lambda j: -len(lists[j]))))
bad = dict(lists)
bad[j] = list(reversed(lists[j]))
check("merge.a_list_out_of_order_is_refused_whole",
      len(list(misstally.merged(bad))) == ns - len(lists[j]) and len(lists[j]) >= 2, len(lists[j]))
c0 = max(sorted(parts), key=lambda c: len(parts[c]))
t = misstally.Tally(c0)
hs = {misstally.slot(h): h for h in heads}
mine = [st for st in m if misstally.consensus_of(P, lab.roster, st[0][3], st[1]) == c0]
t.take_grouped(P, lab.roster, hs, list(reversed(mine)))
check("merge.a_tally_refuses_items_out_of_the_merges_order", any("order" in r for r in t.refused) and len(mine) >= 2,
      len(t.refused))
other = [st for st in m if misstally.consensus_of(P, lab.roster, st[0][3], st[1]) != c0][:3]
t2 = misstally.Tally(c0)
check("merge.a_tally_refuses_another_consensus_items", t2.take_grouped(P, lab.roster, hs, other) == 0 and other,
      len(t2.refused))
check("merge.honest_seats_not_proven", set(pm) <= {lab.roster.epochs[lab.roster.current()].get(x)
                                                                  for x in quiet} | set(quiet))
try:
    Lab(Params(**seed_preset("c32")), seats=40, seed=1).tally_send_batch([])
    check("offpath.batch_refused_with_miss_tally_off", False)
except Exception as z:
    check("offpath.batch_refused_with_miss_tally_off", "off" in str(z), z)
out = {"passed": sum(r["pass"] for r in RES), "total": len(RES), "seconds": round(time.time() - T0, 1),
       "send_s": {"each": round(te, 4), "merge": round(tm, 4)}, "statements": ns,
       "basis": "MEASURED, one process, 2-core cloud container; consensus-side time only, off the payment path",
       "checks": RES}
print(json.dumps({k: v for k, v in out.items() if k != "checks"}))
json.dump(out, open(OUT, "w"), indent=1)
sys.exit(0 if all(r["pass"] for r in RES) else 1)
