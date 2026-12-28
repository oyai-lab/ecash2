import json
import os
import sys
import time

R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import ring as rg
from ecash2.core import (H, Lab, Params, Refused, Silent, canon, key_epoch, lapse_cert_ok,
                         ring_cert_ok, ring_slot_digest, seat_signed, sig_msg, signer_places)

OUT, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f, word):
    try:
        f()
        return False, "signed"
    except (Refused, Silent) as x:
        return word in str(x), str(x)

def verifies(vk, msg, sig):
    try:
        vk.verify(msg, sig)
        return True
    except Exception:
        return False

def world(rot=True, seed=29):
    P = Params(n=5, m=7, v=5, u=4, key_rotation=rot)
    P.ring_settle = True
    L = Lab(P, seats=30, seed=seed, stake=200_000 * D)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    return P, L, ws

def lapse_sigs(L, P, pw, now, skip=()):
    got, why = {}, []
    for s in signer_places(P, L.roster, pw["head"]):
        if s in skip:
            continue
        try:
            got[s] = L.net.checkers[s].sign_lapse(pw, now)
        except (Silent, Refused) as x:
            why.append(str(x))
    return got, why

def ring_of(P, L, heads, owners, wires, ne):
    k = len(heads)
    ring = {"wires": wires, "links": [[[i, 0], (i + 1) % k, ""] for i in range(k)]}
    bodies, vals = [], []
    for i, h in enumerate(heads):
        places = signer_places(P, L.roster, h)
        extra = {"epoch": h["epoch"], "roster": L.roster.digest(h["epoch"]), "places": H("places", canon(places)).hex()}
        b, v = rg.ring_body_open(P, ring, i, h, new_epoch=ne, extra=extra)
        bodies.append(b)
        vals.append(v)
    ring["auth"] = [rg.authorize(o, b) for o, b in zip(owners, bodies)]
    return ring, bodies, vals

def wires_for(heads, amounts, deadline, epoch):
    k = len(heads)
    return [rg.post_pending_open(heads[i], [(heads[(i + 1) % k]["account"], amounts[i])], deadline, epoch=epoch)
            for i in range(k)]

def part_rules():
    P, L, ws = world()
    L.tick(1)
    R, now = L.roster, L.roster.current()
    heads, owners, prevs = [w.head for w in ws], [w.owner for w in ws], [w.last for w in ws]
    amts = [500 * D] * 3
    plain = [rg.post_pending_open(heads[i], [(heads[(i + 1) % 3]["account"], amts[i])], now) for i in range(3)]
    ring, bodies, vals = ring_of(P, L, heads, owners, plain, now)
    why = rg.check_ring(P, ring, bodies, vals, now, age=R.age)
    check("rules: under rotation a ring of wires that name no key epoch is refused", why and "key epoch" in why, why)
    long = wires_for(heads, amts, now + 1, now)
    ring, bodies, vals = ring_of(P, L, heads, owners, long, now)
    why = rg.check_ring(P, ring, bodies, vals, now, age=R.age)
    check("rules: a wire whose deadline runs past its key's two epochs is refused (posted e, deadline e + 1)",
          why and "two epochs" in why, why)
    early = wires_for(heads, amts, now + 1, now + 1)
    why = rg.wire_key_ok(P, early[0], now)
    check("rules: a wire naming a key epoch not yet begun is refused", why and "not yet begun" in why, why)
    good = wires_for(heads, amts, now, now)
    ring, bodies, vals = ring_of(P, L, heads, owners, good, now)
    why = rg.check_ring(P, ring, bodies, vals, now, age=R.age)
    check("rules: wires posted this epoch with deadline this epoch ring, the ring naming the present epoch", why is None,
          why)
    ring2, bodies2, vals2 = ring_of(P, L, heads, owners, good, now - 1)
    why = rg.check_ring(P, ring2, bodies2, vals2, now, age=R.age)
    check("rules: a ring naming an epoch before its wires were posted is refused", why and "outside" in why, why)
    sigs = [{} for _ in range(3)]
    for i in range(3):
        for s in signer_places(P, R, heads[i]):
            try:
                sigs[i][s] = L.net.checkers[s].sign_ring(ring, bodies, vals, i, prev=prevs[i])
            except (Silent, Refused):
                pass
    why = ring_cert_ok(P, R, ring, bodies, sigs, prevs)
    check("rules: the fresh ring is signed at every slot and its certificate checks", why is None, why)
    L.tick(1)
    ring3, bodies3, vals3 = ring_of(P, L, heads, owners, good, L.roster.current())
    why = rg.check_ring(P, ring3, bodies3, vals3, L.roster.current(), age=L.roster.age)
    check("rules: one epoch on, no ring can take those wires: they are past their deadline (they lapse)",
          why and "deadline" in why, why)
    s0 = signer_places(P, L.roster, heads[0])[0]
    ok, d = refuses(lambda: L.net.checkers[s0].sign_ring(ring, bodies, vals, 0, prev=prevs[0]), "deadline")
    check("rules: a place refuses to sign the old ring one epoch on", ok, d)

def part_lapse():
    P, L, ws = world(seed=31)
    L.tick(1)
    R = L.roster
    e = R.current()
    heads = [w.head for w in ws]
    pws = [dict(w, head=heads[i]) for i, w in enumerate(wires_for(heads, [500 * D] * 3, e, e))]
    pw = pws[0]
    s0 = signer_places(P, R, pw["head"])[0]
    ok, d = refuses(lambda: L.net.checkers[s0].sign_lapse(pw, e), "deadline")
    check("lapse: refused before the deadline has passed", ok, d)
    bad = dict(pw, deadline=e + 1)
    ok, d = refuses(lambda: L.net.checkers[s0].sign_lapse(bad, e + 2), "two epochs")
    check("lapse: a wire whose deadline runs past its key's two epochs gets no lapse", ok, d)
    noe = {k: v for k, v in pw.items() if k != "epoch"}
    ok, d = refuses(lambda: L.net.checkers[s0].sign_lapse(noe, e + 1), "key epoch")
    check("lapse: under rotation a wire naming no key epoch gets no lapse", ok, d)
    L.tick(1)
    now = R.current()
    got, why = lapse_sigs(L, P, pw, now)
    check("lapse: the epoch after the deadline every place signs it", len(got) == P.m, (len(got), why[:2]))
    dg = rg.lapse_digest(rg.wire_fields(pw))
    sd = ring_slot_digest(P, R, pw["head"], dg)
    x = got[s0]
    m = seat_signed(sd, s0, x["serial"], bytes.fromhex(x["sig"]))
    check("lapse: signed under the place's key of the wire's key epoch, not its newest key",
          verifies(R.key(e, s0), m[0], m[1]) and not verifies(R.key(now, s0), m[0], m[1]), f"key epoch {e}, now {now}")
    why = lapse_cert_ok(P, R, pw, pw["head"], got)
    check("lapse: the certificate checks (n of the head's places, under the wire's key epoch)", why is None, why)
    few = dict(list(got.items())[:P.n - 1])
    why = lapse_cert_ok(P, R, pw, pw["head"], few)
    check("lapse: n - 1 signatures do not make a lapse", why and f"only {P.n - 1}" in why, why)
    forged = dict(got, **{s0: dict(got[s0], sig="00" * 64)})
    for s in list(forged)[1:P.m - P.n + 1]:
        del forged[s]
    why = lapse_cert_ok(P, R, pw, pw["head"], forged)
    check("lapse: a forged signature does not count", why and "only" in why, why)
    newest = {}
    for s in list(got)[:P.n]:
        sk = L.net.checkers[s].key_for(now)
        newest[s] = {"serial": got[s]["serial"],
                     "sig": sk.sign(sig_msg(sd, s, got[s]["serial"])).signature.hex()}
    why = lapse_cert_ok(P, R, pw, pw["head"], newest)
    check("lapse: the same lapse signed with the places' newest keys is not counted (one wire, one key)",
          why and "only 0" in why, why)
    moved = dict(pw, epoch=now, deadline=now)
    why = lapse_cert_ok(P, R, moved, pw["head"], got)
    check("lapse: the signatures do not carry over to the wire posted under another key epoch",
          why and "only" in why, why)
    why = lapse_cert_ok(P, R, pw, pws[1]["head"], got)
    check("lapse: a certificate naming another head is refused", why and "head" in why, why)
    again = L.net.checkers[s0].sign_lapse(pw, now)
    check("lapse: asked again, a place gives the same signature", again == got[s0])

    pb = pws[1]
    L.tick(1)
    got_b, why_b = lapse_sigs(L, P, pb, R.current())
    check("lapse: once the wire's key is past its two epochs no place can sign its lapse (never under another key)",
          not got_b and all("retired" in w or "two epochs" in w for w in why_b), why_b[:1])
    e2 = R.current()
    again_w = dict(rg.post_pending_open(pb["head"], [(heads[2]["account"], 500 * D)], e2, epoch=e2), head=pb["head"])
    check("lapse: the payer posts it again under the new keys: a different wire (new id)",
          rg.wire_id(again_w) != rg.wire_id(pb) and rg.wire_key_ok(P, again_w, e2) is None)
    L.tick(1)
    got2, why2 = lapse_sigs(L, P, again_w, R.current())
    why = lapse_cert_ok(P, R, again_w, again_w["head"], got2)
    check("lapse: the wire posted again lapses under its own key epoch", why is None and len(got2) == P.m,
          (why, len(got2)))
    sd2 = ring_slot_digest(P, R, again_w["head"], rg.lapse_digest(rg.wire_fields(again_w)))
    y = next(iter(got2.items()))
    m2 = seat_signed(sd2, y[0], y[1]["serial"], bytes.fromhex(y[1]["sig"]))
    check("lapse: ... under the keys of the epoch it was posted in", verifies(R.key(e2, y[0]), m2[0], m2[1]))

def part_off():
    P, L, ws = world(rot=False, seed=37)
    R = L.roster
    h = ws[0].head
    pw = dict(rg.post_pending_open(h, [(ws[1].head["account"], 500 * D)], 100), head=h)
    got, why = lapse_sigs(L, P, pw, 101)
    check("off: rotation off, a wire with no key epoch lapses as before", len(got) == P.m, why[:1])
    why = lapse_cert_ok(P, R, pw, h, got)
    check("off: and its lapse certificate checks under the head's epoch keys", why is None, why)
    check("off: the wire's id is as before (no key epoch in it)",
          rg.wire_id(pw) == rg._h("pending-wire", {k: pw[k] for k in rg.WIRE_KEYS}).hex())

def main():
    part_rules()
    part_lapse()
    part_off()
    npass = sum(r["pass"] for r in OUT)
    print(f"\n{npass} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"pass": npass, "of": len(OUT), "checks": OUT},
              open(os.path.join(R0, "results", "key_rotation_lapse_test.json"), "w"), indent=1)
    return npass == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
