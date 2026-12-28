import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import AuctionKey, Counter, Funds
from ecash2.prefund_zk import HiddenFunds

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "counter_funds_test.json")
NC = 3

def check(name, ok, d=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(d)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(d) if d != "" else ""), flush=True)

def start():
    z = [0] * NC
    a, b, w = list(z), list(z), list(z)
    a[0], b[1], w[0] = 5_000_000, 4_000_000, 1_000_000
    return {"a": a, "b": b, "w": w, "poor": list(z)}

def refused(name, fn, word):
    try:
        fn()
        check(name, False, "accepted")
    except ValueError as x:
        check(name, word in str(x), x)

def run(kind, F):
    S = start()
    f = F(S, penalty=0.01, net_release=True, min_fine=1)
    k = Counter(allowance_usd=0.0, funds=f)
    check(f"{kind}.book_is_funded", k.book.funds is f)
    refused(f"{kind}.unfunded_payment_refused", lambda: k.convert("poor", 0, 1, 1_000), "not funded")
    refused(f"{kind}.unfunded_bid_refused", lambda: k.book.commit("poor", 1, 0, 1_000), "not funded")
    c1 = k.convert("a", 0, 1, 2_000_000)
    check(f"{kind}.payment_queued_and_locked", not c1.instant and c1.bid[0] in f.locks, c1.bid[0][:12])
    cb, ob = k.book.commit("b", 1, 0, 1_500_000)
    cw, ow = k.book.commit("w", 0, 1, 500_000)
    bad = (ow[0], ow[1], ow[2], ow[3], ow[4], "00" * 16)
    p, nets, counter = k.auction(extra=[(cb, ob), (cw, bad)])
    a = k.last
    check(f"{kind}.bad_opening_dropped_and_fined", a.fined == [cw] and len(a.dropped) == 1, (a.fined, a.dropped))
    fine = 5_000 if kind == "plain" else f.open_late(cw, 500_000, f._open[cw][1])
    check(f"{kind}.fine_is_share_of_lock", fine == 5_000 and f.burned[0] == 5_000, (fine, f.burned[0]))
    want = {x: [S[x][i] + nets.get(x, [0] * NC)[i] for i in range(NC)] for x in ("a", "b")}
    check(f"{kind}.balances_are_start_plus_nets", all(f.bal[x] == want[x] for x in want) and not f.locks,
          {x: f.bal[x][:2] for x in want})
    check(f"{kind}.something_traded", nets.get("a", [0] * NC)[0] < 0 and nets.get("a", [0] * NC)[1] > 0, nets.get("a"))
    tot = [sum(f.bal[x][i] for x in f.bal) + counter[i] + f.burned[i] for i in range(NC)]
    check(f"{kind}.money_conserved", tot == [sum(v[i] for v in S.values()) for i in range(NC)], (tot[:2], counter[:2]))
    if kind == "hidden":
        check(f"{kind}.ledger_opens_after_settlement", all(f.ledger_opens(x) for x in f.bal))
    check(f"{kind}.next_book_is_funded", k.book.funds is f)
    left = f.bal["a"][0]
    refused(f"{kind}.sold_sum_cannot_back_next_payment", lambda: k.convert("a", 0, 1, left + 1), "not funded")
    c2 = k.convert("a", 0, 1, left)
    check(f"{kind}.what_is_left_backs_next_payment", c2.bid[0] in f.locks)

def sealed(kind, F):

    S = start()
    S["v"] = [800_000, 0, 0]
    f = F(S, penalty=0.01, net_release=True, min_fine=1)
    key = AuctionKey()
    k = Counter(allowance_usd=0.0, funds=f, auction_key=key)
    k.convert("a", 0, 1, 2_000_000)
    k.book.commit("b", 1, 0, 1_500_000)
    cw, _ = k.book.commit("w", 0, 1, 500_000)
    cv, ov = k.book.commit("v", 0, 1, 400_000)
    k.book.sealed[cw] = b"\x00" * 80
    k.book.sealed[cv] = AuctionKey.seal(key.pk, (ov[0], ov[1], ov[2], 300_000, ov[4], ov[5]))
    check(f"{kind}.sealed.bid_carries_box_not_amount", all(isinstance(x, bytes) for x in k.book.sealed.values())
          and len(k.book.sealed) == 4)
    p, nets, counter = k.auction()
    a = k.last
    why = {c: w for c, w in a.dropped}
    check(f"{kind}.sealed.opened_by_auction_without_bidders", len(a.bought) == 2
          and nets.get("a", [0] * NC)[0] < 0, len(a.bought))
    check(f"{kind}.sealed.not_decrypting_bid_dropped", "does not decrypt" in why.get(cw, ""), why.get(cw))
    check(f"{kind}.sealed.wrong_opening_dropped", "does not match" in why.get(cv, ""), why.get(cv))
    check(f"{kind}.sealed.both_fined", sorted(a.fined) == sorted([cw, cv]), a.fined)
    if kind == "hidden":
        fw, fv = f.open_late(cw, 500_000, f._open[cw][1]), f.open_late(cv, 400_000, f._open[cv][1])
    else:
        fw, fv = 1_000_000 - f.bal["w"][0], 800_000 - f.bal["v"][0]
    check(f"{kind}.sealed.fines", (fw, fv) == (5_000, 4_000), (fw, fv))
    tot = [sum(f.bal[x][i] for x in f.bal) + counter[i] + f.burned[i] for i in range(NC)]
    check(f"{kind}.sealed.money_conserved", tot == [sum(v[i] for v in S.values()) for i in range(NC)], tot[:2])
    check(f"{kind}.sealed.next_book_sealed", k.book.auction_pk == key.pk and k.book.funds is f)
    refused(f"{kind}.sealed.outside_openings_refused", lambda: k.auction(extra=[("x", ("x",))]), "extra")

def guards_and_off():
    S = start()
    refused("funds_need_net_release", lambda: Counter(funds=Funds(S)), "net_release")
    refused("funds_not_with_lay_off",
            lambda: Counter(currency_cap_usd=1000.0, lay_off=True, funds=Funds(S, net_release=True)), "lay_off")
    refused("sealed_not_with_lay_off",
            lambda: Counter(currency_cap_usd=1000.0, lay_off=True, auction_key=AuctionKey()), "lay_off")
    refused("open_sealed_needs_own_key", lambda: Counter(auction_key=AuctionKey()).book.open_sealed(AuctionKey()),
            "own auction key")
    k = Counter(allowance_usd=0.0)
    check("off.book_has_no_funds", k.book.funds is None and k.funds is None)
    c = k.convert("poor", 0, 1, 1_000)
    cb, ob = k.book.commit("b", 1, 0, 1_500)
    k.auction(extra=[(cb, ob)])
    check("off.unfunded_payment_taken_as_before", not c.instant and k.last.fined is None and k.book.funds is None)
    check("off.no_sealed_openings", k.book.auction_pk is None and not k.book.sealed)

for kind, F in (("plain", Funds), ("hidden", HiddenFunds)):
    run(kind, F)
    sealed(kind, F)
guards_and_off()
n = sum(x["pass"] for x in RES)
print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
json.dump({"test": "counter_funds_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
           "results": RES}, open(OUT, "w"), indent=1)
sys.exit(0 if n == len(RES) else 1)
