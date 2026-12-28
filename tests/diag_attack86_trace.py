import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, ".."))
import attacks as A
from ecash2 import core as C
from ecash2.core import binding_digest as bdg
K = int(sys.argv[1]); P = A.Params(**A.PROFILE); lab = A.lab_for(P)
TRACE = {"on": False}
def rto(P_, roster, rel, new_body, nul, spent_by=None):
    r = _rto(P_, roster, rel, new_body, nul, spent_by)
    if TRACE["on"]:
        sb = spent_by
        info = {}
        try:
            old, nh = rel["body"]["old_head"], new_body["old_head"]
            info["same_head"] = C.same_head(P_, old, nh)
            info["is_cert"] = isinstance(sb, C.Certificate)
            if info["is_cert"]:
                info["idx_later"] = nh["index"] > old["index"]
                info["spent_old"] = C.same_head(P_, sb.spent_head(), old)
                info["folds_nul"] = any(isinstance(d, dict) and d.get("nul") == nul.hex() for d in sb.body.get("folds", []))
                info["sigs"] = C.sigs_ok(P_, roster, sb); info["owner"] = C.owner_auth_ok(P_, sb)
                info["accept"] = C.acceptance_ok(P_, roster, sb, check_wires=False)
        except Exception as e:
            info["exc"] = repr(e)
        pass
    return r
_rto = C.release_target_ok; C.release_target_ok = rto
def redge(P_, roster, d, nul):
    try:
        r = _redge(P_, roster, d, nul)
    except Exception as e:
        if TRACE["on"]: print("  release_edge raised", repr(e), flush=True)
        raise
    return r
_redge = C.release_edge; C.release_edge = redge
_fits = None
for _n in dir(C):
    _o = getattr(C, _n)
    if isinstance(_o, type) and hasattr(_o, "_defense_fits"):
        _cls = _o; break
_fits = _cls._defense_fits
def fits(self, nul, blob):
    r = _fits(self, nul, blob)
    if TRACE["on"]:
        ents = self._stored_defense(nul, blob)
        sizes = [len(C.canon(e)) for e in ents]
        deep = [C.nest_ok(e, C.check_depth(self.P)) for e in ents]
        print("  _defense_fits ->", r, "seat", self.seat, "entries", len(ents), "bytes", sizes, "depth_ok", deep,
              "limit bytes", self.P.defense_entry_bytes, "depth", C.check_depth(self.P), flush=True)
    return r
_cls._defense_fits = fits
alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
t = time.time()
deep = A._forwarded(lab, K, bob.account); print("forwarded", round(time.time()-t, 1), flush=True)
c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
cr = bob.claimed(lab.credit(c, 0))
b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
bob.approvals(cr, A.fold_binding(P, bob.head, bdg(b0)))
rel = bob.abandon(b0)
b1 = bob.pay([{"payee": alice.account, "amount": 20_000}], [lab.credit(deep, 0)])
print("b1 ok", round(time.time()-t, 1), "b1 spent head", b1.spent_head(), flush=True)
TRACE["on"] = True
try:
    bob.pay([], [dict(cr, releases=[rel], spent_by=b1)]); print("nw ok", flush=True)
except Exception as e:
    print("nw ERR", type(e).__name__, getattr(e, "why", e), flush=True)
