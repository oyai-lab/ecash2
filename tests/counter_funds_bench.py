import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.auctionkey import ThresholdAuctionKey
from ecash2.exchange import AuctionKey, Counter, Funds

B = int(sys.argv[1]) if len(sys.argv) > 1 else 200
R = int(sys.argv[2]) if len(sys.argv) > 2 else 7
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "counter_funds_bench.json")

def main():
    arms = ("off", "funds", "sealed", "threshold")
    res = {a: {"commit": [], "auction": []} for a in arms}
    for r in range(R):
        for a in (arms if r % 2 == 0 else arms[::-1]):

            S = {f"u{i}": [10**9, 10**9, 0] for i in range(B)}
            kw = {}
            if a != "off":
                kw["funds"] = Funds(S, net_release=True, min_fine=1)
            if a == "sealed":
                kw["auction_key"] = AuctionKey()
            if a == "threshold":
                kw["auction_key"] = ThresholdAuctionKey(7, 5)
            k = Counter(allowance_usd=0.0, **kw)
            t0 = time.perf_counter()
            ops = [k.book.commit(f"u{i}", i % 2, 1 - i % 2, 1_000_000 + 1_000 * i) for i in range(B)]
            t1 = time.perf_counter()
            k.auction() if a in ("sealed", "threshold") else k.auction(extra=ops)
            t2 = time.perf_counter()
            assert len(k.last.bought) == B, (a, len(k.last.bought), k.last.dropped[:2])
            res[a]["commit"].append(t1 - t0)
            res[a]["auction"].append(t2 - t1)
    out = {"bids": B, "rounds": R, "basis": "MEASURED", "machine": f"{os.cpu_count()} cores", "arms": {}}
    for a in arms:
        out["arms"][a] = {x: round(statistics.median(v) * 1000, 2) for x, v in res[a].items()}
        out["arms"][a]["unit"] = "ms median per interval"
    for a in ("funds", "sealed", "threshold"):
        out["arms"][a]["auction_ratio_to_off"] = round(out["arms"][a]["auction"] / out["arms"]["off"]["auction"], 3)
    print(json.dumps(out, indent=1))
    json.dump(out, open(OUT, "w"), indent=1)

main()
