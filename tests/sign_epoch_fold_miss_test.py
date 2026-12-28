import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2 import miss
from ecash2.core import (Lab, Params, Refused, consume_quorum_ok, credit_nullifier, seed_preset,
                         signer_places)

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "sign_epoch_fold_miss_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def params(**more):
    base = seed_preset("intro122")
    kw = {k: v for k, v in base.items() if k not in ("m", "n", "v", "u", "table_cap")}
    kw.update(more)
    return Params(**seed_preset("c32", **kw))

def epochs(lab, k):
    r, P = lab.roster, lab.P
    for _ in range(k):
        r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                    P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                    P.fixes["sign_key_unique"])

def quorum(lab, b, credit):
    fold = b.consume_quorum(credit)
    q = fold["consume"]
    cert = fold["cert_obj"]
    nul = credit_nullifier(cert, fold["out"], lab.P)
    ch = bytes.fromhex(q["consumer_head"])
    return fold, q, cert, nul, ch

def ok_q(lab, cert, nul, q, b, ch, fresh=True):
    return consume_quorum_ok(lab.P, lab.roster, cert, nul, q, b.account, ch, fresh=fresh)

def fold_part(on: bool):
    P = params(sign_epoch=on)
    lab = Lab(P, seats=P.m + P.v + 20, seed=21)
    r = lab.roster
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    epochs(lab, 2)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    fold, q, cert, nul, ch = quorum(lab, b, lab.credit(c, 0))
    if not on:
        check("fold.off_unchanged", "es" not in q and ok_q(lab, cert, nul, q, b, ch) is None, sorted(q))
        return
    why = ok_q(lab, cert, nul, q, b, ch)
    check("fold.on_names_now", q.get("es") == r.current() and why is None, f"es {q.get('es')}, now {r.current()}, {why}")
    q0 = {k: v for k, v in q.items() if k != "es"}
    check("fold.older_form", ok_q(lab, cert, nul, q0, b, ch) is not None, ok_q(lab, cert, nul, q0, b, ch))
    check("fold.es_changed", ok_q(lab, cert, nul, dict(q, es=r.current() - 1), b, ch) is not None,
          ok_q(lab, cert, nul, dict(q, es=r.current() - 1), b, ch))
    check("fold.future", ok_q(lab, cert, nul, dict(q, es=r.current() + 1), b, ch) is not None,
          ok_q(lab, cert, nul, dict(q, es=r.current() + 1), b, ch))
    check("fold.before_head", ok_q(lab, cert, nul, dict(q, es=0), b, ch) is not None,
          ok_q(lab, cert, nul, dict(q, es=0), b, ch))
    seat = q["signers"][0]
    try:
        lab.net.checkers[seat].consume(fold, b.account, ch, es=r.current() - 1)
        refused = False
    except Refused as x:
        refused = "sign_epoch" in str(getattr(x, "why", x))
    check("fold.signer_refuses", refused)
    c2 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    c3 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    t = time.time()
    b.pay([], [lab.credit(c2, 0), lab.credit(c3, 0)])
    check("fold.paid", b.head["balance"] == 2_000_000, f"b balance {b.head['balance']}; fold {time.time() - t:.2f} s "
          "(MEASURED)")
    epochs(lab, 2)
    stale, rec = ok_q(lab, cert, nul, q, b, ch, fresh=True), ok_q(lab, cert, nul, q, b, ch, fresh=False)
    check("fold.stale_fresh", stale is not None and rec is None, f"fresh: {stale}; as a record: {rec}")

def miss_part(on: bool):
    P = Params(**seed_preset("c32", miss_reports=True, miss_per_seat=False, sign_epoch=on))
    lab = Lab(P, seats=200, seed=21)
    r = lab.roster
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    epochs(lab, 1)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    h = a.head
    t = miss.table(P, r, h)
    quiet = [t[0], t[40]]
    for s in quiet:
        lab.net.checkers[s].behavior = "silent"
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    head = c.spent_head()
    rec = miss.report(lab, head)
    why = miss.record_ok(P, r, rec, head)
    if not on:
        check("miss.off_unchanged", "es" not in rec and why is None and
              miss.record_bytes(rec)["packed"] == 32 + len(rec["absent"]) + (len(rec["absent"]) + len(rec["reporters"])
                                                                              + 7) // 8 + 96,
              f"{why}; {miss.record_bytes(rec)}")
        return
    pk = miss.record_bytes(rec)["packed"]
    check("miss.on_names_now", rec.get("es") == r.current() and why is None and
          pk == 32 + len(rec["absent"]) + (len(rec["absent"]) + len(rec["reporters"]) + 7) // 8 + 96 + 4,
          f"es {rec.get('es')}, now {r.current()}, {why}; packed {pk} bytes")
    r0 = {k: v for k, v in rec.items() if k != "es"}
    check("miss.older_form", miss.record_ok(P, r, r0, head) is not None, miss.record_ok(P, r, r0, head))
    check("miss.es_changed", miss.record_ok(P, r, dict(rec, es=r.current() - 1), head) is not None,
          miss.record_ok(P, r, dict(rec, es=r.current() - 1), head))
    check("miss.future", miss.record_ok(P, r, dict(rec, es=r.current() + 1), head) is not None,
          miss.record_ok(P, r, dict(rec, es=r.current() + 1), head))
    honest = next(s for s in t if s not in quiet)
    try:
        miss.sign(lab.net.checkers[honest], head, sorted(quiet), r.current() - 1)
        refused = False
    except Refused as x:
        refused = "sign_epoch" in str(getattr(x, "why", x))
    check("miss.signer_refuses", refused)
    epochs(lab, 1)
    later = miss.record_ok(P, r, rec, head)
    n = lab.fold_misses([(rec, head)])
    check("miss.later_epoch", later is None and n == 1, f"{later}; counted {n}")

def skip_part(on: bool):
    P = params(sign_epoch=on)
    lab = Lab(P, seats=P.m + P.v + 20, seed=21)
    r = lab.roster
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    epochs(lab, 2)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    old = c.spent_head()
    places = signer_places(P, r, old)
    nxt = signer_places(P, r, a.head) if on else []
    if on:
        for x in nxt[1:3]:
            lab.net.checkers[x].behavior = "silent"
        t = time.time()
        c2 = a.pay([{"payee": b.account, "amount": 1_000_000}])
        check("skip.pay_with_skips", c2 is not None and a.head["index"] == old["index"] + 2,
              f"paid past 2 silent places in {time.time() - t:.2f} s (MEASURED)")
        for x in nxt[1:3]:
            lab.net.checkers[x].behavior = "honest"
    asker, asked = lab.net.checkers[places[5]], lab.net.checkers[places[2]]
    ask = asker._skip_ask(old)(asked.seat)
    acc, idx = old["account"], old["index"]
    good = asked._skip_ask_ok(ask, acc, idx)
    if not on:
        check("skip.off_unchanged", "es" not in ask and good, sorted(ask))
        return
    check("skip.on_names_now", ask.get("es") == r.current() and good, f"es {ask.get('es')}, now {r.current()}")
    check("skip.older_form", not asked._skip_ask_ok({k: v for k, v in ask.items() if k != "es"}, acc, idx))
    check("skip.es_changed", not asked._skip_ask_ok(dict(ask, es=r.current() - 1), acc, idx))
    check("skip.future", not asked._skip_ask_ok(dict(ask, es=r.current() + 1), acc, idx))
    epochs(lab, 1)
    check("skip.es_bound", asked._skip_ask_ok(ask, acc, idx) and not asked._skip_ask_ok(dict(ask, es=r.current()), acc,
                                                                                         idx),
          "one epoch later: answered as signed; naming now instead (inside the window) fails its signature")
    epochs(lab, 1)
    check("skip.stale", not asked._skip_ask_ok(ask, acc, idx))

def wire_part(on: bool):
    from ecash2 import wirejury as WJ
    from ecash2.core import consortium_check
    P = Params(**seed_preset("j128", wire_jury=256, wire_cap=10_000_000_000, wire_stake_count=True, sign_epoch=on))
    lab = Lab(P, seats=400, seed=3)
    r = lab.roster
    b = lab.open_account("b", 0)
    epochs(lab, 1)
    w_old = {"rail": "ACH", "ext_id": "SE-1", "amount": 1_000_000, "payee": b.account, "epoch": r.current() - 1}
    seat = next(s for s in WJ.jury(r, w_old) if lab.net.checkers[s].behavior == "honest")
    try:
        WJ.sign_record(lab.net.checkers[seat], w_old)
        signed = True
    except Refused:
        signed = False
    if not on:
        check("wire.off_unchanged", signed)
        return
    check("wire.on_older_epoch", not signed)
    t = time.time()
    f = lab.wire(b.account, 1_000_000)
    why = consortium_check(r, f["wire"], f["quorum"])
    check("wire.on_now", f["wire"]["epoch"] == r.current() and why is None and len(f["quorum"]) >= WJ.need(256),
          f"{len(f['quorum'])} jury signatures, {why}; {time.time() - t:.2f} s (MEASURED)")

def main():
    for on in (False, True):
        wire_part(on)
        fold_part(on)
        miss_part(on)
        skip_part(on)
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} pass ({time.time() - T0:.0f} s, MEASURED, 2-core lab)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "sign_epoch_fold_miss_test", "pass": n, "of": len(RES), "results": RES,
                   "seconds": round(time.time() - T0, 1)}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
