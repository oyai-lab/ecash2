import json, os, sys, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import bls, core, hidden, onepass as op
from ecash2.core import H
from onepass_test import World, why

OUT, T0, L = [], time.time(), 8

def row(name, want, got, **note):
    ok = want(got) if callable(want) else want == got
    OUT.append({"case": name, "measured": got, "ok": bool(ok), **note})
    print(("PASS " if ok else "FAIL ") + name, got, note if note else "", flush=True)

def forge(w, ref, st):

    V, ck = w.V, w.lab.net.checkers
    rec = b""
    for act, need in (("sign", w.P.n), ("accept", w.P.u)):
        pl = op.places(V, ref, act)
        rec += op.joined(pl, {s: bls.sign(ck[s].bsk, H(op.TAG[act], st)) for s in pl[:need]})
    return rec

def case(k, credit_life):
    tag = f"rule C {'on' if credit_life else 'off'}, k={k}"
    w = World(accounts=2, lifetime=L, credit_life=credit_life)
    V, lab, alice, bob = w.V, w.lab, w.w[0], w.w[1]
    Hh, keep = dict(alice.head), (alice.bal_open, alice.fc_open)
    ref = op.ref_of(Hh)
    b0 = lab.roster.beacon_info[ref["beacon"]][0]
    end = core.account_end(w.P, lab.roster, ref["beacon"])
    amt = w.unit
    pk1, _ = w.pay(0, 1, amt)
    c1 = w.credit(pk1, 1)
    row(f"{tag}: first copy, from H at index {ref['index']}, taken by bob", True, c1.claim is not None and ref["index"] > 0)
    lab.tick(k)
    now = lab.roster.current()
    carol = lab.open_account("carol", 8 * w.unit)
    cp = op.Payer(w.net, carol, ":memory:")
    cp.ready(carol.last)
    cp.check = lambda b, key: None
    alice.head, (alice.bal_open, alice.fc_open), alice._hbuilt = Hh, keep, {}
    body2 = json.loads(core.canon(alice.build([{"payee": carol.account, "amount": amt}], [], epoch=now).body))
    st2 = op.statement(body2)
    rec2 = forge(w, ref, st2)
    note = dict(beacon_epoch=b0, end=end, now=now, second_dated=body2["new_head"]["epoch"], past_end=now > end)
    row(f"{tag}: the forged receipt holds for the second body of H", True, op.receipt_ok(V, ref, st2, rec2), **note)
    group = {s for a in ("sign", "accept") for s in op.places(V, ref, a)}
    for s in group:
        lab.net.checkers[s].behavior = "rotten"
    mine = {s for a in ("sign", "accept") for s in op.places(V, carol.head, a)}
    note["rotten_among_carols_places"] = len(group & mine)
    pk2 = op.payee_packet(body2, rec2)
    c2 = op.Credit(V, pk2)
    refused = past = now > end and credit_life
    got4 = why(lambda: c2.check(V, carol))
    want4 = "credit dated past its paying account's end" if past else None
    row(f"{tag}: carol's wallet takes the second copy", want4, got4, **note)
    if c2.claim is None:
        c2.claim = hidden.unseal(carol.owner._signing_key, carol.account, c2.out)[2]
    pk3 = None

    def spend():
        nonlocal pk3
        pk3, _ = op.pay(w.net, cp, bob.account, amt // 2, c2, runner=w.outsider(carol.head, Hh))
    got5 = why(spend)
    want5 = (lambda g: g is not None and "past its paying account's end" in g) if refused else None
    row(f"{tag}: carol spends it through her head's seats", want5, got5, **note)
    credited = amt * (c1.claim is not None) + amt * (got4 is None or (got5 is None))
    row(f"{tag}: value credited from H, against {amt} paid once", amt if refused else 2 * amt, credited,
        evidence="not looked for: only the rotten group saw both bodies of H", **note)

if __name__ == "__main__":
    for k in (0, 12):
        for cl in (False, True):
            case(k, cl)
    json.dump({"rows": OUT, "seconds": round(time.time() - T0, 1), "lifetime": L},
              open(os.path.join(R, "results", "onepass_rotten_receipt_test.json"), "w"), indent=1)
    n = sum(r["ok"] for r in OUT)
    print(n, "of", len(OUT), "as expected in", round(time.time() - T0, 1), "s")
    sys.exit(n != len(OUT))
