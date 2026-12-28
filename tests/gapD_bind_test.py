import json
import os
import random
import statistics
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import AuctionKey, Book, Funds, default_counter

D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "bind_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def main():
    t0 = time.time()
    check("off_in_Params", Params().auction_bind_boxes is False)
    check("off_in_intro126", default_params().auction_bind_boxes is False)
    check("takes_with_intro126_open_amounts", Params(**seed_preset("intro126", auction_bind_boxes=True, counter_hidden=False)).auction_bind_boxes)
    check("needs_funded_counter", refused(auction_bind_boxes=True) is not None)
    check("not_with_counter_hidden", refused(funded_counter=True, counter_hidden=True, auction_bind_boxes=True)
          is not None)
    from ecash2.desk import Desk
    lab = Lab(Params(**seed_preset("intro126", auction_bind_boxes=True, counter_hidden=False)), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.box_keys is not None)

    k = AuctionKey()
    res = {}
    for bound in (False, True):
        f = Funds({"h": [10**6, 0, 0]}, penalty=0.01, net_release=True, min_fine=1)
        sk = SigningKey.generate()
        bk = Book(funds=f, auction_pk=k.pk, bidder_keys={"h": bytes(sk.verify_key)} if bound else None)
        ch, _ = bk.commit("h", 0, 1, 500, signer=sk if bound else None)
        bk.sealed[ch] = b"\x00" * 80
        bk.close()
        why = bk.open_sealed(k)
        fined = bk.penalize_unopened()
        res[bound] = (why, fined, list(f.burned), list(f.bal["h"]), dict(f.locks))
    check("book.as_built_replaced_box_fines_honest_bid", res[False][1] and res[False][2][0] == 5, res[False][2:4])
    check("book.bound_replaced_box_not_judged", res[True][1] == [] and res[True][2] == [0, 0, 0]
          and res[True][3] == [10**6, 0, 0] and not res[True][4] and "not signed by its bidder" in res[True][0][0][1],
          res[True][:4])
    f = Funds({"h": [10**6, 0, 0]}, penalty=0.01, net_release=True, min_fine=1)
    sk = SigningKey.generate()
    bk = Book(funds=f, auction_pk=k.pk, bidder_keys={"h": bytes(sk.verify_key)})
    ch, _ = bk.commit("h", 0, 1, 500, signer=sk)
    bk.sealed[ch] = b"\x00" * 80
    bk.box_sig[ch] = sk.sign(ch.encode() + bk.sealed[ch]).signature
    bk.close()
    bk.open_sealed(k)
    check("book.own_bad_box_still_fined", bk.penalize_unopened() == [ch] and f.burned[0] == 5, f.burned)
    for name, kw in (("no_key", {}), ("other_key", {"signer": SigningKey.generate()})):
        bk = Book(funds=Funds({"h": [10**6, 0, 0]}), auction_pk=k.pk, bidder_keys={"h": bytes(sk.verify_key)})
        try:
            bk.commit("h", 0, 1, 500, **kw)
            check(f"book.commit_refused_{name}", False)
        except ValueError as e:
            check(f"book.commit_refused_{name}", True, e)

    def run(on, seed=5, n=30):
        r = random.Random(seed)
        who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(n)}
        c = default_counter({w: list(v) for w, v in who.items()}, bind_boxes=on)
        keys = {w: SigningKey.generate() for w in who}
        if on:
            for w, s in keys.items():
                c.register(w, bytes(s.verify_key))
        for w in who:
            si = r.randrange(3)
            ti = (si + r.randrange(1, 3)) % 3
            c.book.commit(w, si, ti, r.randrange(1, 2_000) * (D if si != 2 else 1_000), None,
                          signer=keys[w] if on else None)
        c.funds.bal.setdefault("desk:p", [0, 0, 0])[0] += 50 * D
        c.queue("desk:p", 0, 1, 50 * D)
        c.quote(0, 1, 600 * D)
        t1 = time.perf_counter()
        c.auction()
        return c, time.perf_counter() - t1

    a, _ = run(False)
    b, _ = run(True)
    check("counter.same_nets_as_off", a.last.nets == b.last.nets and list(a.posted) == list(b.posted)
          and b.last.fined == [], dict(fined=b.last.fined))
    try:
        b.register("b0", bytes(SigningKey.generate().verify_key))
        check("counter.key_not_replaced", False)
    except ValueError as e:
        check("counter.key_not_replaced", True, e)

    times = {False: [], True: []}
    for r in range(8):
        for o in ((False, True) if r % 2 == 0 else (True, False)):
            times[o].append(run(o, seed=4000 + r, n=60)[1])
    o0, o1 = statistics.median(times[False]), statistics.median(times[True])
    check("timing.measured", True, dict(auction_ms_off=round(o0 * 1e3, 1), auction_ms_on=round(o1 * 1e3, 1),
                                        ratio=round(o1 / o0, 3), rounds=8, bids=61))
    TIMING.update(auction_ms_off=o0 * 1e3, auction_ms_on=o1 * 1e3, ratio=o1 / o0)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_bind_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
