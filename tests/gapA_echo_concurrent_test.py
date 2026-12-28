import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import core
from ecash2.core import Lab, Params, acceptance_ok, default_params, forward_all
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapA", "gapA_echo_concurrent_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 6
K = 16

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    check("params.off_in_Params_16_in_default", Params().echo_concurrent == 0 and default_params().echo_concurrent == K)
    check("params.earlier_by_override", default_params(echo_concurrent=0).echo_concurrent == 0)
    for bad in (True, -1, 1025, 2.0):
        try:
            Params(echo_concurrent=bad)
            check(f"params.refused_{bad!r}", False, "accepted")
        except ValueError as e:
            check(f"params.refused_{bad!r}", "echo_concurrent" in str(e), e)

class Peers:

    def __init__(self, n=127, delay=0.0, hang=None):
        self.n, self.delay, self.hang = n, delay, hang
        self.got, self.now, self.most, self.last = set(), 0, 0, 0.0
        self.lock, self.stop = threading.Lock(), threading.Event()

    def sends(self):
        return [(lambda i=i: self.one(i)) for i in range(self.n)]

    def one(self, i):
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        try:
            if i == self.hang:
                self.stop.wait(30)
                return
            if self.delay:
                time.sleep(self.delay)
            with self.lock:
                self.got.add(i)
                self.last = time.monotonic()
        finally:
            with self.lock:
                self.now -= 1

def t_all_slow_bound_after():
    for name, k in (("off", 0), ("on", K)):
        P = Params(echo_concurrent=k)
        p = Peers()
        n = forward_all(P, p.sends())
        check(f"all.{name}_every_forward", n == 127 and len(p.got) == 127, (n, len(p.got)))
    t = {}
    for name, k in (("off", 0), ("on", K)):
        P = Params(echo_concurrent=k)
        p = Peers(delay=0.005)
        t0 = time.monotonic()
        forward_all(P, p.sends())
        t1 = time.monotonic()
        t[name] = {"s": round(t1 - t0, 4), "most_in_flight": p.most, "delivered": len(p.got)}
        if name == "on":
            check("bound.at_most_k_in_flight", p.most <= K, p.most)
            check("after.returns_after_last_forward", len(p.got) == 127 and t1 >= p.last, (len(p.got), t1 - p.last))
    TIMES["slow_127_forwards_5ms"] = t
    check("slow.on_faster_than_off", t["on"]["s"] * 4 < t["off"]["s"] and t["on"]["delivered"] == 127, t)

def t_window():
    P = Params(echo_concurrent=K)
    a, b = Peers(delay=0.02), Peers(delay=0.02)
    th = threading.Thread(target=forward_all, args=(P, a.sends()))
    t0 = time.monotonic()
    th.start()
    forward_all(P, b.sends())
    th.join()
    dt = time.monotonic() - t0
    TIMES["two_places_127_each_20ms"] = {"s": round(dt, 3), "most_a": a.most, "most_b": b.most}
    check("window.each_place_its_own_16", a.most == K and b.most == K and len(a.got) == len(b.got) == 127
          and dt < 1.0, TIMES["two_places_127_each_20ms"])

def t_inproc():
    P = Params(echo_concurrent=K)
    p = Peers(delay=0.001)
    forward_all(P, p.sends(), remote=False)
    check("inproc.one_by_one", p.most == 1 and len(p.got) == 127, p.most)
    lab = Lab(default_params(), seats=400, seed=3)
    check("inproc.lab_net_not_remote", lab.net.remote_calls is False)

def t_remote(n=3):

    orig = core.Checker.echo_digest_in
    st = {"now": 0, "most": 0}
    lk = threading.Lock()

    def slow(self, hd, bd, sender):
        with lk:
            st["now"] += 1
            st["most"] = max(st["most"], st["now"])
        try:
            time.sleep(0.002)
            return orig(self, hd, bd, sender)
        finally:
            with lk:
                st["now"] -= 1
    core.Checker.echo_digest_in = slow
    try:
        arms = {}
        lab_t = dict(call_timeout=60.0, epoch_seconds=60.0)
        for arm, P in (("off", default_params(echo_concurrent=0, **lab_t)), ("on", default_params(**lab_t))):
            lab = Lab(P, seats=400, seed=43)
            lab.net.remote_calls = True
            arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
        t = {"off": [], "on": []}
        most = {}
        for i in range(n):
            for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
                P, lab, a, b = arms[arm]
                st["most"] = 0
                t0 = time.perf_counter()
                c = a.pay([{"payee": b.account, "amount": 1_000}])
                t[arm].append(time.perf_counter() - t0)
                most[arm] = max(most.get(arm, 0), st["most"])
                c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
                assert acceptance_ok(P, lab.roster, c2) is None
        out = {arm: {"pay_median_s": round(statistics.median(t[arm]), 3), "most_in_flight": most[arm]} for arm in t}
        out["ratio_pay"] = round(out["on"]["pay_median_s"] / out["off"]["pay_median_s"], 3)
        TIMES["remote_2ms_forwards"] = out

        check("remote.pays_and_folds_with_forwards_at_once", most["on"] > most["off"], out)
    finally:
        core.Checker.echo_digest_in = orig

def t_hung():
    P = Params(echo_concurrent=K, call_timeout=0.5, query_timeout=0.2)
    p = Peers(delay=0.001, hang=5)
    t0 = time.monotonic()
    forward_all(P, p.sends())
    dt = time.monotonic() - t0
    p.stop.set()
    TIMES["hung_one_of_127"] = {"s": round(dt, 3), "delivered": len(p.got)}
    check("hung.bounded_by_call_timeout", 0.45 <= dt <= 1.5 and len(p.got) == 126, TIMES["hung_one_of_127"])

def pay_fold(P, seats=400, seed=21):
    lab = Lab(P, seats=seats, seed=seed)
    a, b = lab.open_account("a", 10_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    w1 = acceptance_ok(P, lab.roster, c)
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    return w1, acceptance_ok(P, lab.roster, c2), lab

def t_pay():
    P = default_params()
    w1, w2, lab = pay_fold(P)
    sent = sum(getattr(c, "echo_sent", 0) for c in lab.net.checkers.values())
    check("pay.default_on_pays_and_folds", w1 is None and w2 is None and sent > 0, (w1, w2, f"forwards {sent}"))

def t_latency(n=N):
    arms = {}
    for arm, P in (("off", default_params(echo_concurrent=0)), ("on", default_params())):
        lab = Lab(P, seats=400, seed=41)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp_, tf = ({"off": [], "on": []} for _ in range(2))
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp_[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": statistics.median(tp_[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp_}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_all_slow_bound_after, t_window, t_inproc, t_hung, t_remote, t_pay, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(e))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as fh:
    json.dump({"test": "gapA_echo_concurrent_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process; forward delay of the slow check ASSUMED",
               "internal": True}, fh, indent=1)
os._exit(0 if n_ok == len(RES) else 1)
