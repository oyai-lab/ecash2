import inspect
import os

TRIES = int(os.environ.get("GAPA_LAT_TRIES", "3"))
NAME = "latency.within_10_percent"

def _key(r):
    return r.get("check", r.get("name"))

def _default_n(f):
    try:
        p = inspect.signature(f).parameters.get("n")
        return p.default if p is not None and isinstance(p.default, int) else None
    except (TypeError, ValueError):
        return None

def run(f, RES, TIMES):
    n = _default_n(f)
    rounds = []
    for k in range(TRIES):
        start = len(RES)
        if k == 0 or n is None:
            f()
        else:
            f(n=n * (2 ** k))
        lat = [r for r in RES[start:] if _key(r) == NAME]
        ok = bool(lat) and lat[-1]["pass"]
        rounds.append({"round": k + 1, "n_an_arm": (n * (2 ** k)) if n else None,
                       "pass": ok, "detail": lat[-1]["detail"] if lat else "no latency check",
                       "times": TIMES.get("latency")})
        if ok or not lat or k == TRIES - 1:
            break
        del RES[start:]
    TIMES["latency_rounds"] = rounds
    if len(rounds) > 1:
        for r in RES:
            if _key(r) == NAME:
                r["detail"] = (r["detail"] + " | rounds: " +
                               "; ".join(f"{x['round']}: {x['detail'].split(' (')[0]}" for x in rounds))[:900]
    return rounds
