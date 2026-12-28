import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nacl.secret import SecretBox
from ecash2 import zk
from ecash2.auctionkey import AuctionShort, ThresholdAuctionKey, partial_ok, seal, _k
from ecash2.exchange import AuctionKey, Counter, Funds
from ecash2.prefund_zk import HiddenFunds

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "auction_key_test.json")
NC = 3

def check(name, ok, d=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(d)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(d) if d != "" else ""), flush=True)

def start():
    return {"a": [5_000_000, 0, 0], "b": [0, 4_000_000, 0], "w": [1_000_000, 0, 0], "v": [800_000, 0, 0]}

def t_key():
    K = ThresholdAuctionKey(7, 5)
    o = ("a", 0, 1, 123, None, "ab" * 16)
    box = seal(K.pk, o)
    check("key.pk_is_g1_point", len(K.pk) == 48)
    check("key.t_nodes_open", K.unseal(box) == o)
    nd = K.nodes[0]
    part = nd.partial(box)
    check("key.honest_partial_proof_ok", partial_ok(nd.i, nd.Y, box, part))
    bad = (zk.pt_bytes(zk.pt(part[0]) + zk.G), *part[1:])
    check("key.wrong_partial_refused", not partial_ok(nd.i, nd.Y, box, bad))
    check("key.partial_for_other_node_refused", not partial_ok(2, K.Y[2], box, part))
    try:
        SecretBox(_k(zk.pt(part[0]))).decrypt(box[zk.PT:])
        check("key.one_node_alone_cannot_open", False)
    except Exception:
        check("key.one_node_alone_cannot_open", True)
    K.silent = {1, 2, 3}
    try:
        K.unseal(box)
        check("key.fewer_than_t_waits", False)
    except AuctionShort as e:
        check("key.fewer_than_t_waits", True, e)
    K.silent = {1, 2}
    check("key.any_t_open", K.unseal(box) == o)

def t_counter(kind, F):
    S = start()
    f = F(S, penalty=0.01, net_release=True, min_fine=1)
    K = ThresholdAuctionKey(7, 5)
    k = Counter(allowance_usd=0.0, funds=f, auction_key=K)
    k.convert("a", 0, 1, 2_000_000)
    k.book.commit("b", 1, 0, 1_500_000)
    cw, _ = k.book.commit("w", 0, 1, 500_000)
    cv, ov = k.book.commit("v", 0, 1, 400_000)
    k.book.sealed[cw] = zk.pt_bytes(zk.G * zk.rand_scalar()) + os.urandom(60)
    k.book.sealed[cv] = seal(K.pk, (ov[0], ov[1], ov[2], 300_000, ov[4], ov[5]))
    K.silent, K.lying = {1, 2}, {3}
    bal0 = {x: list(f.bal[x]) for x in f.bal}
    try:
        k.auction()
        check(f"{kind}.short_auction_waits", False)
    except AuctionShort as e:
        check(f"{kind}.short_auction_waits", True, e)
    check(f"{kind}.short_auction_judges_no_bid", {x: f.bal[x] for x in f.bal} == bal0 and len(f.locks) == 4
          and all(v is None for v in k.book.commits.values()) and f.burned == [0, 0, 0], f.burned)
    check(f"{kind}.lying_node_named", any(i == 3 for i, _ in K.bad_partials), K.bad_partials[:2])
    K.silent = {1}
    p, nets, counter = k.auction()
    a = k.last
    why = dict(a.dropped)
    check(f"{kind}.opened_after_wait", len(a.bought) == 2 and nets.get("a", [0] * NC)[0] < 0, len(a.bought))
    check(f"{kind}.not_decrypting_bid_fined", cw in a.fined and "does not decrypt" in why.get(cw, ""), why.get(cw))
    check(f"{kind}.wrong_opening_fined", cv in a.fined and "does not match" in why.get(cv, ""), why.get(cv))
    tot = [sum(f.bal[x][i] for x in f.bal) + counter[i] + f.burned[i] for i in range(NC)]
    if kind == "hidden":
        f.open_late(cw, 500_000, f._open[cw][1])
        f.open_late(cv, 400_000, f._open[cv][1])
        tot = [sum(f.bal[x][i] for x in f.bal) + counter[i] + f.burned[i] for i in range(NC)]
    check(f"{kind}.money_conserved", tot == [sum(v[i] for v in S.values())
                                                                             for i in range(NC)], tot[:2])
    check(f"{kind}.fines", f.burned[0] == 9_000, f.burned)

def t_onekey_unchanged():
    k = Counter(allowance_usd=0.0, funds=Funds(start(), net_release=True), auction_key=AuctionKey())
    k.convert("a", 0, 1, 2_000_000)
    k.book.commit("b", 1, 0, 1_500_000)
    k.auction()
    check("onekey.still_opens", len(k.last.bought) == 2 and len(k.book.auction_pk) == 32)

t_key()
for kind, F in (("plain", Funds), ("hidden", HiddenFunds)):
    t_counter(kind, F)
t_onekey_unchanged()
n = sum(x["pass"] for x in RES)
print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
json.dump({"test": "auction_key_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
           "results": RES}, open(OUT, "w"), indent=1)
sys.exit(0 if n == len(RES) else 1)
