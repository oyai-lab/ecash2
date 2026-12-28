import copy, json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2 import ring as rg
from ecash2.core import (Checker, H, Params, Proof, Refused, Roster, account_of, canon, fee_for, ring_cert_ok,
                         signer_places)

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f, tag=None):
    try:
        f()
    except Refused as e:
        return (tag is None or tag in str(e)), str(e)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    return False, "no refusal"

def world(on=True, seats=12, hidden=False):
    P = Params(n=4, m=5, v=2)
    P.ring_settle = on
    P.ring_hidden = hidden
    P.fixes["ring_prev"] = False

    R = Roster()
    cs = {f"s{i:02d}": Checker(f"s{i:02d}", P, R, None, None) for i in range(seats)}
    keys = {s: c.vk.hex() for s, c in cs.items()}
    R.new_epoch(keys, require_pop=False)
    R.new_epoch(keys, require_pop=False)
    return P, R, cs

KEYS = {}

def funded(P, name, dollars):

    sk = SigningKey.generate()
    acct = account_of(bytes(sk.verify_key))
    KEYS[acct] = sk
    g = {"account": acct, "index": 0, "balance": 0, "fee_credit": 0, "epoch": 1, "beacon": os.urandom(16).hex(),
         "genesis": True}
    fee = fee_for(P, [])
    w = dollars + P.open_fee + fee
    new = {"account": acct, "index": 1, "balance": dollars, "fee_credit": P.open_fee, "epoch": 1, "beacon": g["beacon"]}
    body = {"old_head": g, "new_head": new, "outputs": [], "folds": [{"kind": "wire", "nul": "open-" + name,
            "amount": w}], "fee": fee, "epoch": 1, "roster": "", "places": H("places", canon([])).hex()}
    why = Proof.check(P, body, [w])
    assert why is None, why
    return new

def build(P, R, heads, amounts, deadline=100, forced=None):
    k = len(heads)
    wires = [rg.post_pending_open(heads[i], [(heads[(i + 1) % k]["account"], amounts[i])], deadline) for i in range(k)]
    ring = {"wires": wires, "links": [[[i, 0], (i + 1) % k, ""] for i in range(k)]}
    bodies, vals = [], []
    for i, h in enumerate(heads):
        places = signer_places(P, R, h) if R is not None else []
        extra = {"epoch": h["epoch"], "roster": R.digest(h["epoch"]) if R is not None else "",
                 "places": H("places", canon(places)).hex()}
        b, v = rg.ring_body_open(P, ring, i, h, extra=extra, new_balance=(forced or {}).get(i))
        bodies.append(b)
        vals.append(v)
    ring["auth"] = [rg.authorize(KEYS[h["account"]], b) for h, b in zip(heads, bodies)]
    return ring, bodies, vals

def main():
    P, R, cs = world()
    heads = [funded(P, n, 10_000_000) for n in ("alice", "bob", "carol")]
    amounts = [500_000_000] * 3

    for h in heads:
        try:
            rg.ring_body_open(P, {"wires": [rg.post_pending_open(h, [("x", 500_000_000)], 100)], "links": []}, 0, h)
            check("a payer cannot pay $500 alone", False)
        except ValueError:
            check("a payer cannot pay $500 alone", True)

    t0 = time.time()
    ring, bodies, vals = build(P, R, heads, amounts)
    t_build = time.time() - t0
    check("switch off: the ring is refused", rg.check_ring(Params(), ring, bodies, vals, 50) == "ring settlement is off")
    t0 = time.time()
    why = rg.check_ring(P, ring, bodies, vals, 1)
    t_check = time.time() - t0
    check("open default: a pure ring of three $500 wires, $10 each on hand, settles", why is None, why)
    fee = fee_for(P, bodies[0]["outputs"])
    check("each new balance is the old one less the part of the fee the fee credit does not cover (net zero)",
          all(b["new_head"]["balance"] == h["balance"] - max(0, fee - h["fee_credit"]) for b, h in zip(bodies, heads)),
          [b["new_head"]["balance"] for b in bodies])
    check("every amount of the ring is in the clear (par. 13c)",
          all(all("amount" in o and "payee" in o for o in b["outputs"]) and all("amount" in d for d in b["folds"])
              for b in bodies))
    check("every body passes the ordinary open statement alone",
          all(Proof.check(P, b, v) is None for b, v in zip(bodies, vals)))
    HP = copy.deepcopy(P)
    HP.ring_hidden = True
    why = rg.check_ring(HP, ring, bodies, vals, 1)
    check("with ring_hidden on, an open ring is refused", why is not None and "form" in why, why)

    try:
        build(P, R, heads, [520_000_000, 500_000_000, 500_000_000])
        check("a payer whose net is below zero cannot make its ring body", False)
    except ValueError:
        check("a payer whose net is below zero cannot make its ring body", True)
    r2, b2, v2 = build(P, R, heads, [520_000_000, 500_000_000, 500_000_000], forced={0: 0})
    why = rg.check_ring(P, r2, b2, v2, 1)
    check("a forged net position (balance claimed 0, truly -$10) is refused", why is not None, why)
    b3 = copy.deepcopy(bodies)
    b3[0]["new_head"]["balance"] += 1
    why = rg.check_ring(P, ring, b3, vals, 1)
    check("a balance one micro-dollar too high is refused", why is not None and "add up" in why, why)

    def refused(name, mutate, now=1, tag=None):
        r, b = copy.deepcopy(ring), copy.deepcopy(bodies)
        mutate(r, b)
        why = rg.check_ring(P, r, b, vals, now)
        check(name, why is not None and (tag is None or tag in why), why)

    refused("K5: past a wire's deadline", lambda r, b: None, now=101, tag="deadline")
    refused("K1: a body spends another slot", lambda r, b: r["wires"][1].__setitem__("index", 7), tag="slot")
    refused("K1: a body's outputs differ from the posted ones",
            lambda r, b: b[0]["outputs"][0].__setitem__("amount", 400_000_000), tag="outputs")
    refused("K1: an account twice", lambda r, b: r["wires"][2].__setitem__("account", r["wires"][0]["account"]),
            tag="twice")
    refused("K3: an output linked twice", lambda r, b: r["links"].append(copy.deepcopy(r["links"][0])), tag="twice")
    refused("K3: a link dropped (its credit would vanish)", lambda r, b: r["links"].pop(0), tag="folds")
    refused("K3: a link to itself", lambda r, b: r["links"][0].__setitem__(1, 0), tag="itself")
    refused("K2: a link to the wrong payee", lambda r, b: r["links"][0].__setitem__(1, 2), tag="payee")
    refused("K2: a fold of another amount", lambda r, b: b[1]["folds"][0].__setitem__("amount", 600_000_000),
            tag="folds")
    refused("K2: an extra fold not of the ring",
            lambda r, b: b[1]["folds"].append({"kind": "credit", "nul": "00" * 32, "amount": 5}), tag="folds")
    refused("K2: a wire fold slipped in",
            lambda r, b: b[1]["folds"].append({"kind": "wire", "nul": "w", "amount": 5}), tag="not a ring credit")
    refused("form: a hidden-shaped output in an open ring",
            lambda r, b: r["wires"][0]["outputs"].__setitem__(0, {"tag": "t", "c": "00", "sealed": "s"}), tag="form")
    refused("form: an output of no value", lambda r, b: r["wires"][0]["outputs"][0].__setitem__("amount", 0),
            tag="form")
    refused("K6: no owner authorizations", lambda r, b: r.pop("auth"), tag="K6")
    refused("K6: one body's authorization signed by another account's owner",
            lambda r, b: r["auth"].__setitem__(0, rg.authorize(KEYS[heads[1]["account"]], b[0])), tag="K6")
    refused("K6: an authorization for another body", lambda r, b: r["auth"].__setitem__(0, r["auth"][1]), tag="K6")
    refused("one wire only", lambda r, b: (r["wires"].__delitem__(slice(1, None)), b.__delitem__(slice(1, None)),
                                         r["links"].clear()), tag="one body")

    msk = SigningKey.generate()
    macct = account_of(bytes(msk.verify_key))
    KEYS[macct] = msk
    mh = funded(P, "mallory", 5_000_000)
    wa = rg.post_pending_open(heads[0], [(mh["account"], 9_000_000)], 100)
    wm = rg.post_pending_open(mh, [(heads[0]["account"], 1_000_000)], 100)
    rm = {"wires": [wa, wm], "links": [[[0, 0], 1, ""], [[1, 0], 0, ""]]}
    bm = [rg.ring_body_open(P, rm, 0, heads[0])[0], rg.ring_body_open(P, rm, 1, mh)[0]]
    vm = [[d["amount"] for d in b["folds"]] for b in bm]
    check("without K6 the stranger's ring would pass K1 to K5", rg._check_ring(P, rm, bm, vm, 1, (1, 1), False)
          in (None, "K6: one owner authorization for each ring body"))
    rm["auth"] = [rg.authorize(msk, bm[0]), rg.authorize(KEYS[mh["account"]], bm[1])]
    why = rg.check_ring(P, rm, bm, vm, 1)
    check("K6: a stranger cannot settle another's head in a ring of his making", why is not None and "K6" in why, why)

    t0 = time.time()
    sigs = []
    for i, b in enumerate(bodies):
        sigs.append({s: cs[s].sign_ring(ring, bodies, vals, i) for s in signer_places(P, R, b["old_head"])})
    t_sign = time.time() - t0
    check("every place of every wire's draw signs the open ring", all(len(x) == P.m for x in sigs),
          [len(x) for x in sigs])
    check("the ring certificate checks (n of m on each wire's slot)", ring_cert_ok(P, R, ring, bodies, sigs) is None)
    why = R.record_ring(P, ring, bodies, vals, sigs)
    check("the consortium records the open ring and consumes its three ring credits",
          why is None and len(R.ring_consumed) == 3, why)
    pl = signer_places(P, R, heads[0])
    bad = copy.deepcopy(bodies)
    bad[1]["folds"][0]["amount"] += 1
    check("a seat refuses an open ring that fails K2", *refuses(lambda: cs[pl[0]].sign_ring(ring, bad, vals, 0),
                                                                "ring refused"))
    HPw, HR, hcs = world(hidden=True)
    hp = signer_places(HPw, HR, heads[0])
    check("a seat with ring_hidden on refuses an open ring",
          *refuses(lambda: hcs[hp[0]].sign_ring(ring, bodies, vals, 0), "form"))
    pw = dict(ring["wires"][0], head=heads[0])
    P4, R4, cs4 = world()
    p4 = signer_places(P4, R4, heads[0])
    check("after the deadline a place signs the lapse of an open wire", "sig" in cs4[p4[0]].sign_lapse(pw, 101))
    check("slot: then it refuses the ring", *refuses(lambda: cs4[p4[0]].sign_ring(ring, bodies, vals, 0),
                                                     "already spent"))

    check("timing", True, f"build 3 bodies {t_build:.3f} s, check the ring {t_check:.3f} s, "
                          f"{sum(len(x) for x in sigs)} ring signatures {t_sign:.1f} s")
    npass = sum(r["pass"] for r in OUT)
    print(f"\n{npass} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"pass": npass, "of": len(OUT), "checks": OUT, "build_s": t_build, "check_s": t_check,
               "sign_s": t_sign}, open(os.path.join(R0, "results", "ring_open_test.json"), "w"), indent=1)
    return npass == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
