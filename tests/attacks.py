import dataclasses
import copy
import json
import contextlib
import os
import random
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (DoubleSpendCaught, Lab, Memory, Params, Refused, Stall, Silent, burn, cert_valid,
                            conflict_signers, false_proof_signers, deser, signer_places, verifier_places, H,
                            consume_msg, consume_conflict_signers, consume_quorum_ok, credit_nullifier, head_digest,
                            check_epoch, wire_verifier_places, sig_msg)
from ecash2 import bls, hidden
from ecash2.core import Certificate, fold_binding, binding_digest, valid_signers, ser
from ecash2.core import Proof, wires_recorded, accept_msg, acceptance_ok
from ecash2.core import canon as core_canon
from ecash2.core import consume_at

PROFILE = dict(n=75, m=81, v=24, u=20)

SIGNERS = os.environ.get("ECASH2_SIGNERS", "")
if SIGNERS:
    PROFILE["n"], PROFILE["m"] = map(int, SIGNERS.split(":"))
HIDDEN = os.environ.get("ECASH2_HIDDEN", "")
PQ = COMPACT = False
if HIDDEN:
    assert HIDDEN in ("coin", "banknote"), HIDDEN

    PROFILE.update(hidden_amounts=True, profile=HIDDEN, call_timeout=60.0)

    HIDDEN_STAKE = 22_000_000 if HIDDEN == "coin" else 2_000_000_000
    if HIDDEN == "banknote":

        import dataclasses
        hidden.PROFILES["banknote"] = dataclasses.replace(
            hidden.PROFILES["banknote"], bands=((1, 10_000_000),) + hidden.PROFILES["banknote"].bands)

    PQ = os.environ.get("ECASH2_PQ", "") == "1"
    if PQ:
        PROFILE.update(pq_seal=True, pq_owner=True)

    COMPACT = os.environ.get("ECASH2_COMPACT", "") == "1"
    if COMPACT:
        PROFILE.update(compact_proofs=True)

    BAL48 = os.environ.get("ECASH2_BAL48", "") == "1"
    if BAL48:
        PROFILE.update(bal_bits=48)
    _OpenLab = Lab

    class Lab(_OpenLab):
        def __init__(self, P, *a, stake=None, **k):
            super().__init__(P, *a, stake=HIDDEN_STAKE if stake is None else stake, **k)
            if STAGE1:
                self.P.stage1_floor = STAGE1_FLOOR

STAGE1 = os.environ.get("ECASH2_STAGE1", "") == "1"
STAGE1_FLOOR = 1
if STAGE1:
    assert HIDDEN == "banknote", "ECASH2_STAGE1 needs ECASH2_HIDDEN=banknote"
    PROFILE.update(stage1_floor=STAGE1_FLOOR)

BATCH_SIGS = os.environ.get("ECASH2_BATCH_SIGS", "") == "1"
if BATCH_SIGS:
    PROFILE.update(batch_signatures=True)

SIG_QUEUE = os.environ.get("ECASH2_SIG_QUEUE", "") == "1"
if SIG_QUEUE:
    assert BATCH_SIGS, "ECASH2_SIG_QUEUE needs ECASH2_BATCH_SIGS=1"
    PROFILE.update(signature_queue=4096)

CREDIT_LIFE = os.environ.get("ECASH2_CREDIT_LIFE", "") == "1"
if CREDIT_LIFE:
    PROFILE.update(credit_life=True)

SEAT_LOT = os.environ.get("ECASH2_SEAT_LOT", "") == "1"
if SEAT_LOT:
    PROFILE.update(seat_lot=True)
WIRE_GF_ALL = os.environ.get("ECASH2_WIRE_GF_ALL", "") == "1"
if WIRE_GF_ALL:
    PROFILE.update(wire_gf_all=True)

STRIKE = os.environ.get("ECASH2_STRIKE", "") == "1"
if STRIKE:
    PROFILE.update(strike=True, strike_gap=0.0)
    from ecash2 import core as _core_mod, strike as _strike_mod
    _lab_init_before_strike = _core_mod.Lab.__init__

    def _lab_init_strike(self, P, *a, **k):
        _lab_init_before_strike(self, P, *a, **k)
        if getattr(P, "strike", False):
            _strike_mod.StrikeBook(P, self.roster)
    _core_mod.Lab.__init__ = _lab_init_strike

VOUCH_K = os.environ.get("ECASH2_VOUCH_K", "")
if VOUCH_K:
    PROFILE.update(vouch_k=int(VOUCH_K), vouch_checkers=os.environ.get("ECASH2_VOUCH_CHECKERS", "") == "1")

EPOCH_RAND = os.environ.get("ECASH2_EPOCH_RAND", "") == "1"
if EPOCH_RAND:
    PROFILE.update(epoch_rand=True)

SLASH = os.environ.get("ECASH2_SLASH", "") == "1"
if SLASH:
    PROFILE.update(slash_hold=True)

RELEASE_CARRIED = os.environ.get("ECASH2_RELEASE_CARRIED", "") == "1"
if RELEASE_CARRIED:
    PROFILE.update(release_carried=True)

BALANCED = os.environ.get("ECASH2_BALANCED", "") == "1"
BALANCED_CONTROL = os.environ.get("ECASH2_BALANCED_CONTROL", "") == "1"
if BALANCED or BALANCED_CONTROL:
    assert not (BALANCED and BALANCED_CONTROL), "ECASH2_BALANCED and ECASH2_BALANCED_CONTROL exclude each other"
    PROFILE.update(v=24, u=22, balanced_ops=0 if BALANCED_CONTROL else 12)
    if not SIGNERS:
        PROFILE.update(n=44, m=48)

NO_CAP = os.environ.get("ECASH2_NO_CAP", "") == "1"
if NO_CAP:
    PROFILE.update(no_cap=True)

PAYER_CONVICT = os.environ.get("ECASH2_PAYER_CONVICT", "") == "1"
if PAYER_CONVICT:
    PROFILE.update(payer_convict=PAYER_CONVICT)
STOP_Q = os.environ.get("ECASH2_STOP_AT_QUORUM", "") == "1"
if STOP_Q:
    PROFILE.update(stop_at_quorum=True)

STOP_C = os.environ.get("ECASH2_STOP_CHECKERS", "") == "1"
if STOP_C:
    PROFILE.update(stop_checkers=True)

DISTINCT_NODES = os.environ.get("ECASH2_DISTINCT_NODES", "") == "1"
if DISTINCT_NODES:
    PROFILE.update(distinct_nodes=True)

SEED = os.environ.get("ECASH2_SEED", "")
SEED_CONTROL = os.environ.get("ECASH2_SEED_CONTROL", "") == "1"
if SEED:
    from ecash2.core import seed_preset as _seed_preset
    import ecash2.core as _core_s

    PROFILE.update(_seed_preset(SEED, signers=os.environ.get("ECASH2_SEED_SIGNERS", "v3791")))

    if PROFILE.get("epoch_seconds") and PROFILE["epoch_seconds"] < PROFILE.get("call_timeout", 0):
        PROFILE["epoch_seconds"] = PROFILE["call_timeout"]
    if SEED_CONTROL:
        PROFILE.update(seed_table=False, table_cap=0, miss_reports=False, min_fee=Params().min_fee)

    if os.environ.get("ECASH2_SEED_STALE_BOUND") and not SEED_CONTROL:
        PROFILE.update(seed_stale_bound=int(os.environ["ECASH2_SEED_STALE_BOUND"]))
    if os.environ.get("ECASH2_SEED_RESIGN", "") == "1" and not SEED_CONTROL:
        PROFILE.update(seed_resign=True)

    if os.environ.get("ECASH2_FOLD_RELEASE", "") == "1" and not SEED_CONTROL:
        PROFILE.update(fold_release=True)

    if os.environ.get("ECASH2_FOLD_PARALLEL", "") == "1" and not SEED_CONTROL:
        PROFILE.update(fold_parallel=True)

    if os.environ.get("ECASH2_ROUND_RELEASE", "") == "1" and not SEED_CONTROL:
        PROFILE.update(round_release=True)

    if os.environ.get("ECASH2_RELEASE_WALLET", "") == "1" and not SEED_CONTROL:
        PROFILE.update(release_all_refusals=True, release_keep_sent=True)

    if os.environ.get("ECASH2_CALL_TIMEOUT"):
        PROFILE.update(call_timeout=float(os.environ["ECASH2_CALL_TIMEOUT"]))

    if os.environ.get("ECASH2_NO_PROOF", "") == "1" and not SEED_CONTROL:
        import atexit
        _np_n, _np_post = [0], _core_s.Params.__post_init__
        _np_stop = os.environ.get("ECASH2_OBJECTION_STOP", "") == "1"
        _np_early = os.environ.get("ECASH2_EARLY_CHECK", "") == "1"
        _np_shape = os.environ.get("ECASH2_SIGNER_SHAPE", "") == "1"

        def _post_no_proof(self):
            if self.seed_table and not self.signer_no_proof:
                self.signer_no_proof, self.objection_stop = True, _np_stop
                self.early_check, self.signer_shape = _np_early, _np_shape
                _np_n[0] += 1
            _np_post(self)

        _core_s.Params.__post_init__ = _post_no_proof
        atexit.register(lambda: print(f"signer_no_proof (rule; objection_stop {_np_stop}, early_check "
                                      f"{_np_early}, signer_shape {_np_shape}) on in {_np_n[0]} Params of this run",
                                      flush=True))

    if os.environ.get("ECASH2_CHAIN_SEED", "") == "1" and not SEED_CONTROL:
        import atexit
        _cs_n, _cs_post = [0], _core_s.Params.__post_init__
        _cs_canon = os.environ.get("ECASH2_CANONICAL", "") == "1"

        def _post_chain(self):
            if self.seed_table and not self.chain_seed:
                self.chain_seed, self.canonical_jury = True, _cs_canon
                _cs_n[0] += 1
            _cs_post(self)

        _core_s.Params.__post_init__ = _post_chain
        atexit.register(lambda: print(f"chain_seed on in {_cs_n[0]} Params of "
                                      f"this run", flush=True))

    if os.environ.get("ECASH2_POP_KEEP", "") == "1" and not SEED_CONTROL:
        import atexit
        _pk_n, _pk_post = [0], _core_s.Params.__post_init__

        def _post_pop_keep(self):
            if not self.pop_keep:
                self.pop_keep = True
                _pk_n[0] += 1
            _pk_post(self)

        _core_s.Params.__post_init__ = _post_pop_keep
        atexit.register(lambda: print(f"pop_keep on in {_pk_n[0]} Params of this run", flush=True))

    if os.environ.get("ECASH2_CAUGHT_CLOSE", "") == "1" and not SEED_CONTROL:
        import atexit
        _cc_n, _cc_post = [0], _core_s.Params.__post_init__

        def _post_caught(self):
            if self.seed_table and not self.caught_close:
                self.payer_convict, self.caught_close = True, True
                _cc_n[0] += 1
            if self.caught_close and os.environ.get("ECASH2_CAUGHT_RETURN", "") == "1":
                self.caught_return = True
            _cc_post(self)

        _core_s.Params.__post_init__ = _post_caught
        atexit.register(lambda: print(f"caught_close on in {_cc_n[0]} Params of this run", flush=True))

    if os.environ.get("ECASH2_ECHO_WAIT") and not SEED_CONTROL:
        import atexit
        _ew = os.environ["ECASH2_ECHO_WAIT"]
        _ew_w, _ew_n, _ew_post = (-1.0 if _ew == "delta" else float(_ew)), [0], _core_s.Params.__post_init__
        _ew_ov = os.environ.get("ECASH2_ECHO_OVERLAP", "") == "1"

        def _post_echo(self):
            if self.seed_table and not self.echo_wait:
                self.echo_wait, self.echo_w, self.echo_overlap = True, _ew_w, _ew_ov
                _ew_n[0] += 1
            _ew_post(self)

        _core_s.Params.__post_init__ = _post_echo
        atexit.register(lambda: print(f"echo_wait (rule E) on in {_ew_n[0]} Params of this run", flush=True))
    _seed_min = PROFILE["m"] + PROFILE["v"] + 35

    _seed_min = max(_seed_min, PROFILE.get("wire_jury", 0) + 35)
    _seed_init, _seed_sp, _seed_vp = _core_s.Lab.__init__, signer_places, verifier_places

    def _lab_init_seed(self, P, seats=300, *a, **k):
        _seed_init(self, P, max(seats, _seed_min), *a, **k)

    def _seed_wait(roster, head):
        if isinstance(head, dict) and type(head.get("round")) is int:
            roster.slot_wait(head["round"] + 1)

    def signer_places(P, roster, head):
        _seed_wait(roster, head)
        return _seed_sp(P, roster, head)

    def verifier_places(P, roster, head):
        _seed_wait(roster, head)
        return _seed_vp(P, roster, head)

    _core_s.Lab.__init__ = _lab_init_seed
    _core_s.Lab.places = lambda self, wallet: signer_places(self.P, self.roster, wallet.head)

    if os.environ.get("ECASH2_TIERS", "") == "1" and not SEED_CONTROL:
        PROFILE.update(tier_pools=True)
        from ecash2 import pools as _pools_t
        _tiers_init = _core_s.Lab.__init__

        def _lab_init_tiers(self, P, *a, **k):
            _tiers_init(self, P, *a, **k)
            if getattr(P, "tier_pools", False) and getattr(self.roster, "tier_pools", None) is None:
                _pools_t.lab_tiers(self, fit=True)

        _core_s.Lab.__init__ = _lab_init_tiers

SEED_STAGE_TRIES = int(os.environ.get("ECASH2_SEED_STAGE_TRIES", "600"))

def seed_small_lab(P, seats, seed, stake=22_000_000):

    if getattr(P, "wire_jury", 0) > seats:
        P.wire_jury = 0
    lab = Lab.__new__(Lab)
    (_seed_init if SEED else Lab.__init__)(lab, P, seats, seed=seed, stake=stake)
    if getattr(P, "tier_pools", False) and getattr(lab.roster, "tier_pools", None) is None:

        from ecash2 import pools as _pools_s
        _pools_s.lab_tiers(lab, fit=True)
    return lab

def tier_pair(lab, seats):

    tp = getattr(lab.roster, "tier_pools", None)
    if tp is None:
        return seats[0], seats[1]
    e = lab.roster.current()
    mine = [s for s in seats if tp.tier_of_seat(lab.roster, e, s) == tp.default_tier]
    return (mine[0], mine[1]) if len(mine) >= 2 else (seats[0], seats[1])

def seed_stage(P, lab, payer, holds):

    funds, n, fresh = balance(payer), 0, False
    for k in range(SEED_STAGE_TRIES):
        try:
            if fresh:
                n += 1
                payer = lab.open_account(f"stage{n}", funds)
                fresh = False
            payer.pay([])
        except (Refused, Stall):
            fresh = True
            continue
        if getattr(payer, "accept_error", None) is None and \
                holds(signer_places(P, lab.roster, payer.head), verifier_places(P, lab.roster, payer.head)):
            return k + 1, payer
    return None, None

EVIDENCE_LOCK = os.environ.get("ECASH2_EVIDENCE_LOCK", "") == "1"
if EVIDENCE_LOCK:
    PROFILE.update(evidence_lock=True)
AUDIT_RATE = float(os.environ.get("ECASH2_AUDIT_RATE", "0"))
HUNT_RATE = float(os.environ.get("ECASH2_HUNT_RATE", "0"))
if AUDIT_RATE:
    PROFILE.update(audit_rate=AUDIT_RATE)
if HUNT_RATE:
    PROFILE.update(hunt_rate=HUNT_RATE)

FOLD_RELY = os.environ.get("ECASH2_FOLD_RELY", "") == "1"
if FOLD_RELY:
    PROFILE.update(fold_rely=True, fold_check_mean=float(os.environ.get("ECASH2_FOLD_CHECK_MEAN", "2")))

if os.environ.get("ECASH2_PAYEE_VOUCH", "") == "1":
    PROFILE.update(payee_vouch=True)
if os.environ.get("ECASH2_STRIKE_VERIFIER", "") == "1":
    assert STRIKE, "ECASH2_STRIKE_VERIFIER needs ECASH2_STRIKE=1"
    PROFILE.update(strike_verifier=True, strike_vouch=True, strike_wire=True)

KEY_ROTATION = os.environ.get("ECASH2_KEY_ROTATION", "") == "1"
if KEY_ROTATION:
    PROFILE.update(key_rotation=True)
LIST_ONLY = os.environ.get("ECASH2_LIST", "") == "1"

SLICE = os.environ.get("ECASH2_SLICE", "")
SLICE_RANGE = range(*map(int, SLICE.split(":"))) if SLICE and SLICE != "post" else None
POST = os.environ.get("ECASH2_POST", "")
POST_RANGE = range(*map(int, POST.split(":"))) if POST else None
assert POST_RANGE is None or SLICE == "post", "ECASH2_POST needs ECASH2_SLICE=post"
_n_run = [0]
results = []

REPLAY = os.environ.get("ECASH2_REPLAY", "")

def recorded(name, fix, attack):
    sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "formal"))
    import replay

    def go(P):
        with replay.Recorder() as rec:
            try:
                return attack(P)
            finally:
                with open(REPLAY, "a") as f:
                    f.write(json.dumps({"attack": name, "fix": list(fix), "fix_on": all(P.fixes[x] for x in fix),
                                        "ledgers": list(rec.ledgers().values())}) + "\n")
    return go

def _canonical() -> bool:

    try:
        return bool(getattr(Params(**PROFILE), "canonical_jury", False))
    except Exception:
        return False

def _twice_on(twice):

    if not twice:
        return None
    try:
        PP = Params(**PROFILE)
    except Exception:
        return None
    for flag, why, marker in twice:
        if getattr(PP, flag, False):
            return flag, why, marker
    return None

def _dn_on():

    return DISTINCT_NODES or bool(PROFILE.get("distinct_nodes"))

def run(name, fix, attack, hidden_na=None, stage1_defends=None, rot_defends=None, pc_defends=None,
        rc_defends=None, rc_hearing=False, dn_defends=None,
        bal_defends=None, fr_defends=None, cj_defends=None, twice=None):

    i = _n_run[0]
    _n_run[0] += 1
    if LIST_ONLY:
        print(f"{i}\t{name}\t{','.join(fix)}")
        return
    if SLICE and (SLICE == "post" or i not in SLICE_RANGE):
        return
    if RELEASE_CARRIED and rc_hearing:
        attack = lambda PP, _w=name: rc_no_hearing(PP, _w)
    attack = recorded(name, fix, attack) if REPLAY else attack
    t = time.time()
    tw = _twice_on(twice)
    if tw is not None:

        flag, why, marker = tw
        arms = []
        for PP in (Params(**PROFILE), Params(**PROFILE).off(*fix)):
            try:
                arms.append(attack(PP))
            except Exception as e:
                arms.append((True, f"ERROR {type(e).__name__}: {getattr(e, 'why', e)}"))
        passed = all(ok is False for ok, _ in arms) and marker in arms[1][1]
        results.append({"attack": name, "fix": list(fix), "defended_twice": f"{flag}: {why}",
                        "with_fix": ("SUCCEEDED: " if arms[0][0] else "failed: ") + arms[0][1],
                        "fix_off": ("SUCCEEDED: " if arms[1][0] else "failed: ") + arms[1][1], "pass": passed,
                        "seconds": round(time.time() - t, 1)})
        print(f"[{f'PASS (defended twice: {flag})' if passed else 'FAIL'}] {name} ({time.time() - t:.1f} s)\n   "
              f"with fix: {results[-1]['with_fix']}\n   fix off:  {results[-1]['fix_off']}", flush=True)
        return
    if (HIDDEN and hidden_na) or (STAGE1 and stage1_defends) or (KEY_ROTATION and rot_defends) or (PAYER_CONVICT and pc_defends) or \
            (RELEASE_CARRIED and rc_defends) or (_dn_on() and dn_defends) or (BALANCED and bal_defends) or (FOLD_RELY and fr_defends) or (cj_defends and _canonical()):
        kind, label = ("no_hidden_form", "no hidden form") if HIDDEN and hidden_na else \
            ("stage1_defends", "stage one defends") if STAGE1 and stage1_defends else \
            ("rotation_defends", "rotation defends") if KEY_ROTATION and rot_defends else \
            ("distinct_nodes_defends", "distinct nodes defend") if _dn_on() and dn_defends else \
            ("payer_convict_defends", "payer conviction defends") if PAYER_CONVICT and pc_defends else \
            ("release_carried_defends", "release carried defends") if RELEASE_CARRIED and rc_defends else \
            ("balanced_defends", "the balanced draw defends") if BALANCED and bal_defends else \
            ("fold_rely_defends", "fold reliance defends") if FOLD_RELY and fr_defends else \
            ("canonical_jury_defends", "the canonical jury defends")
        arms = []
        for PP in (Params(**PROFILE), Params(**PROFILE).off(*fix)):
            try:
                arms.append(attack(PP))
            except Exception as e:
                arms.append((True, f"ERROR {type(e).__name__}: {getattr(e, 'why', e)}"))
        passed = all(ok is False for ok, _ in arms)
        results.append({"attack": name, "fix": list(fix), kind: hidden_na or stage1_defends or rot_defends or pc_defends or rc_defends or dn_defends or bal_defends or fr_defends or cj_defends,
                        "with_fix": ("SUCCEEDED: " if arms[0][0] else "failed: ") + arms[0][1],
                        "fix_off": ("SUCCEEDED: " if arms[1][0] else "failed: ") + arms[1][1], "pass": passed,
                        "seconds": round(time.time() - t, 1)})
        print(f"[{f'PASS ({label})' if passed else 'FAIL'}] {name} ({time.time() - t:.1f} s)\n   "
              f"with fix: {results[-1]['with_fix']}\n   fix off:  {results[-1]['fix_off']}", flush=True)
        return
    try:
        on_ok, on_detail = attack(Params(**PROFILE))
    except Exception as e:
        on_ok, on_detail = True, f"ERROR {type(e).__name__}: {getattr(e, 'why', e)}"
    try:
        off_ok, off_detail = attack(Params(**PROFILE).off(*fix))
    except Exception as e:
        off_ok, off_detail = False, f"ERROR {type(e).__name__}: {getattr(e, 'why', e)}"

    passed = on_ok is not None and off_ok is not None and (not on_ok) and bool(off_ok)
    results.append({"attack": name, "fix": list(fix), "with_fix": ("SUCCEEDED: " if on_ok else "failed: ") + on_detail,
                    "fix_off": ("succeeded: " if off_ok else "FAILED: ") + off_detail, "pass": passed,
                    "seconds": round(time.time() - t, 1)})
    print(f"[{'PASS' if passed else 'FAIL'}] {name} ({time.time() - t:.1f} s)\n   with fix: {results[-1]['with_fix']}"
          f"\n   fix off:  {results[-1]['fix_off']}", flush=True)

def wrong(detail):

    raise AssertionError("not the claimed outcome: " + detail)

def verdict(out):

    bad = [d for x, d in out if x is None]
    if bad:
        wrong("; ".join(bad))
    return any(x for x, _ in out), "; ".join(d for _, d in out)

@contextlib.contextmanager
def all_replies(P):

    grace = P.stage1_grace
    if STAGE1:
        P.stage1_grace = P.call_timeout
    try:
        yield
    finally:
        P.stage1_grace = grace

def few(P):

    return min(5, P.m - P.n)

def rot_quorum(lab, ss, nul, consumer, bind):

    from ecash2.core import consume_msg, consume_at
    ke = lab.roster.current() if getattr(lab.roster, "bls_rotation", False) else None

    es = lab.roster.current() if getattr(lab.P, "sign_epoch", False) else None
    msg = consume_at(lab.P, consume_msg(nul, consumer, bind, ke), es)
    agg = bls.aggregate([bls.sign(lab.net.checkers[s].bsk_for(ke) if ke is not None else lab.net.checkers[s].bsk, msg)
                         for s in ss])
    xs = {"epoch": ke} if ke is not None else {}
    if es is not None:
        xs["es"] = es
    return agg, xs

def rot_register(lab, seat, vk=None, bls_key=None, pick=None):

    from nacl.signing import SigningKey
    from ecash2.core import rotate_msg
    r = lab.roster
    now, nxt = r.current(), r.current() + 1
    last = r.epochs[-1]
    for c in lab.checkers:
        if c.seat != seat and c.seat in last and c.seat not in r.tombstoned:
            c.rotate_key()
    if pick is not None:
        vk, bls_key = pick(nxt)
    x = lab.net.checkers[seat]
    cur = x.key_for(now)
    own = SigningKey.generate()
    obk = bls.keygen()

    def announce(v, bk):
        r.announce_key(seat, v, cur.sign(rotate_msg(seat, nxt, v, bk[0])).signature, nxt, bk)

    why = None
    v, bk = vk or own.verify_key.encode(), bls_key or (obk[1], obk[2])
    try:
        announce(v, bk)
    except Refused as e:
        why = getattr(e, "why", str(e))
        v, bk = own.verify_key.encode(), (obk[1], obk[2])
        announce(v, bk)
    if v == own.verify_key.encode():
        x.ring[nxt] = own
        x.held.add(v)
    if bk == (obk[1], obk[2]):
        x.bring[nxt] = obk
    r.new_epoch(dict(last), {c.seat: (c.bpk, c.bpop) for c in lab.checkers}, lab.P.fixes["proof_of_possession"],
                lab.P.fixes["tombstone"], lab.P.fixes["bls_key_unique"], lab.P.fixes["sign_key_unique"])
    e = r.current()
    for c in lab.checkers:
        if e in c.ring:
            c.sk = c.ring[e]
        if e in c.bring:
            c.bsk, c.bpk, c.bpop = c.bring[e]
        c.retire_keys()
    return why

def lab_for(P, seats=300, rotten=0.0, seed=7):
    return Lab(P, seats=seats, rotten=rotten, seed=seed)

def lab_wide(P, **k):

    return lab_for(P, **k) if P.m - P.n < 10 else lab_for(P, seats=4 * P.m + 2 * P.v, **k)

def shape(lab, wallet, honest_places, honest_verifiers=None):

    if honest_verifiers is None:
        honest_verifiers = lab.P.v - lab.P.u + 1
    places = signer_places(lab.P, lab.roster, wallet.head)
    for i, s in enumerate(places):
        lab.net.checkers[s].behavior = "honest" if i in honest_places else "rotten"
    ver = verifier_places(lab.P, lab.roster, wallet.head)
    for i, s in enumerate(ver):
        lab.net.checkers[s].behavior = "honest" if i < honest_verifiers else "rotten"
    return places, ver

def fork(wallet, outputs, avoid=(), skip_refusers=True, accept=True):

    req = wallet.build(outputs, [])
    cert = wallet.collect(req, avoid=avoid, skip_refusers=skip_refusers)
    try:
        if accept:
            wallet.acceptance(cert)
    except (Refused, Silent, Stall):
        pass
    return cert

def hidden_cheat(w, outputs, **cheat):

    P, old = w.P, w.head
    keys = getattr(w.roster, "payee_keys", {})
    pay = [(keys[o["payee"]], o["payee"], o["amount"]) for o in outputs]
    extra = {"epoch": old["epoch"], "roster": w.roster.digest(old["epoch"]),
             "places": H("places", core_canon(signer_places(P, w.roster, old))).hex()}
    prof, more = hidden.PROFILES[P.profile], {}
    if getattr(P, "seed_table", False):
        from ecash2.core import fee_for, hidden_toll_min, table_cap_units, named_signer_places
        rate = w.rate(None)
        prof = hidden.in_units(prof, rate)
        if hidden_toll_min(P, rate) > prof.toll:
            prof = hidden.replace(prof, toll=hidden_toll_min(P, rate))
        extra["places"] = H("places", core_canon(named_signer_places(P, w.roster, old))).hex()
        more = {"fee": fee_for(P, outputs, rate), "tcap": table_cap_units(P, rate)}
        if not getattr(P, "chain_seed", False) and type(old.get("round")) is int:
            more["head_round"] = w.roster.slot_round()
    body, proofs, _, _, _ = hidden.make_payment(prof, old, w.bal_open, w.fc_open, [], [], pay,
                                                extra=extra, epoch=w.roster.current(), compact=P.compact_proofs,
                                                bal_bits=P.bal_bits, **more, **cheat)
    body["zk"] = proofs
    return Certificate(body, {}, [], w.last.light() if w.last else None, [])

def balance(w):
    return w.balance()

def fee_credit(w):

    return w.fc_open.v if w.P.hidden_amounts else w.head["fee_credit"]

def credit_replay(P):
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    got = []
    try:
        bob.pay([], [lab.credit(c, 0)])
        got.append("single fold accepted")
    except (Refused, Stall, DoubleSpendCaught) as e:
        got.append(f"single fold refused ({getattr(e, 'why', e)})")
    try:
        bob.pay([], [lab.credit(c, 0), lab.credit(c, 0)])
        got.append("twice in one fold accepted")
    except (Refused, Stall, DoubleSpendCaught) as e:
        got.append(f"twice in one fold refused ({getattr(e, 'why', e)})")
    try:
        bob.pay([], [lab.credit(c, 0)])
        got.append("again in a later fold accepted")
    except (Refused, Stall, DoubleSpendCaught) as e:
        got.append(f"again in a later fold refused ({getattr(e, 'why', e)})")
    carol = lab.open_account("carol", 0)
    try:
        want = balance(bob)
        c2 = bob.pay([{"payee": carol.account, "amount": want}])
        carol.pay([], [lab.credit(c2, 0)])
        moved = c2.body["outputs"][0].get("amount", want)
    except (Refused, Stall, DoubleSpendCaught) as e:
        moved = 0
        got.append(f"onward spend refused ({getattr(e, 'why', e)})")
    minted = moved - 1_000_000
    return minted > 0, f"bob spent {moved / 1e6:.2f} onward of 1.00 dollars paid; " + "; ".join(got)

def double_spend_rotten_overlap(P):
    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)

    places, ver = shape(lab, alice, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    amt = 1_000_000
    a = fork(alice, [{"payee": bob.account, "amount": amt}], skip_refusers=False)
    b = fork(alice, [{"payee": carol.account, "amount": amt}], avoid=honest)
    both = conflict_signers(P, lab.roster, a, b)
    bob.pay([], [lab.credit(a, 0)])
    outcome = []
    try:
        carol.pay([], [lab.credit(b, 0)])
        outcome.append("carol credited with the second copy")
    except (Refused, DoubleSpendCaught) as e:
        who = "an honest source signer" if isinstance(e, DoubleSpendCaught) else "an honest verifier"
        outcome.append(f"carol's fold refused by {who} ({getattr(e, 'why', e)})")
        if e.evidence is not None:
            r = burn(lab.roster, both, amt)
            outcome.append(f"evidence burned {r['seats_burned']} seats who signed both "
                           f"({r['to_fund'] / 1e6:.0f} dollars to the fund); carol never counted the refused copy")
    double = balance(bob) > 0 and balance(carol) > 0
    return double, f"two certificates formed ({len(both)} seats signed both); " + "; ".join(outcome)

def double_spend_rotten_overlap_trials(P, trials=8):

    wins, notes = 0, []
    for _ in range(trials):
        ok, detail = double_spend_rotten_overlap(Params(**{k: getattr(P, k) for k in ("n", "m", "v", "u", "hidden_amounts", "profile", "call_timeout")}, fixes=dict(P.fixes)))
        wins += ok
        notes.append(detail)
    return wins > 0, f"double spend credited in {wins} of {trials} trials; first: {notes[0]}"

def double_spend_typical(P):

    lab = lab_for(P, rotten=1 / 3, seed=11)
    alice, bob, carol = (lab.open_account(n, 5_000_000 if n == "alice" else 0) for n in ("alice", "bob", "carol"))
    places = signer_places(P, lab.roster, alice.head)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    try:
        fork(alice, [{"payee": carol.account, "amount": 1_000_000}], avoid=honest)
        return True, f"second copy certified on a typical head ({len(honest)} honest places)"
    except Stall as e:
        return False, f"second copy stalls: {e} ({len(honest)} of {P.m} places honest)"

def mint_invalid_proof(P):
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 1_000_000), lab.open_account("bob", 0)
    places, ver = shape(lab, alice, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    if P.hidden_amounts:
        fake = hidden.PROFILES[P.profile].cap - 1_000_000
        req = hidden_cheat(alice, [{"payee": bob.account, "amount": fake}], new_bal_value=0)
    else:
        fake = 1_000_000_000
        req = alice.build([{"payee": bob.account, "amount": fake}], [])
        req.body["new_head"]["balance"] = 0
    cert = alice.collect(req, avoid=honest, skip_refusers=True)
    out = []
    try:
        bob.pay([], [lab.credit(cert, 0)])
        out.append("bob credited")
    except Refused as e:
        out.append(f"bob's fold refused by an honest verifier ({e.why})")
        if e.evidence:
            s = false_proof_signers(P, lab.roster, cert)
            r = burn(lab.roster, s, 0)
            out.append(f"{r['seats_burned']} signatures on a false proof burned ({r['burned'] / 1e6:.0f} dollars)")
    return balance(bob) >= fake, f"false proof certified by {len(cert.sigs)} rotten signers; " + "; ".join(out)

def blank_memory_replacement(P):

    lab = lab_for(P) if P.m - P.n < 10 else lab_for(P, seats=4 * P.m + P.v)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    k = max(10, P.m - P.n + 1)

    places = signer_places(P, lab.roster, alice.head)
    pver = set(verifier_places(P, lab.roster, alice.last.spent_head()))
    idx = [i for i, s in enumerate(places) if s not in alice.last.sigs and s not in pver][:k]

    assert len(idx) == k, f"test setup: {len(idx)} places fit, {k} needed (more than m - n)"
    places, _ = shape(lab, alice, honest_places=idx, honest_verifiers=P.v)
    honest = [places[i] for i in idx]
    a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    lab.eject(honest)
    try:
        b = fork(alice, [{"payee": carol.account, "amount": 1_000_000}], skip_refusers=True)
        fresh = [s for s in honest if s in b.sigs]
        return True, f"second copy certified; {len(fresh)} of its signatures from blank replacements"
    except Stall as e:
        return False, f"second copy stalls: {e}; the replacements serve only heads made after they joined"

def rotten_next_hides_skip(P):
    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    places = signer_places(P, lab.roster, alice.head)
    for s in places:
        lab.net.checkers[s].behavior = "rotten"
    h = places[10]
    lab.net.checkers[h].behavior = "honest"
    g = places[20:20 + few(P)]
    lab.set_behavior(g, "silent")
    with all_replies(P):
        a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    assert h in a.sigs
    lab.set_behavior(g, "honest")
    try:
        with all_replies(P):
            b = fork(alice, [{"payee": carol.account, "amount": 1_000_000}], avoid=[h], skip_refusers=False)
        return True, (f"second copy certified; {sum(s in b.sigs for s in g)} honest signers trusted the rotten "
                      f"next checker and never asked the skipped place")
    except DoubleSpendCaught as e:
        return False, f"caught: an honest signer queried the skipped place itself and got its signature ({e})"

def targeted_silence(P):
    lab = lab_for(P, rotten=1 / 3, seed=5)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    places = signer_places(P, lab.roster, alice.head)
    a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    signed_a = [s for s in a.sigs if lab.net.checkers[s].behavior == "honest"]
    lab.set_behavior(signed_a, "silent")
    try:
        b = fork(alice, [{"payee": carol.account, "amount": 1_000_000}], skip_refusers=True)
        return True, (f"second copy certified after walking {len(b.skips)} skips past the silenced seats "
                      f"to {len(b.sigs)} signers")
    except Stall as e:
        return False, f"second copy stalls ({e}); the {len(signed_a)} silenced seats cannot be walked past"

def silence_liveness(P):

    rows = []
    for k in range(0, P.m - P.n + 4):
        lab = lab_for(P, seed=k)
        w = lab.open_account("w", 2_000_000)
        to = lab.open_account("to", 0)
        places = signer_places(P, lab.roster, w.head)
        lab.set_behavior(places[:k], "silent")
        try:
            w.pay([{"payee": to.account, "amount": 1}])
            rows.append((k, "paid"))
        except Stall:
            lab.eject(places[:k])
            w2 = lab.open_account("w2", 2_000_000)
            try:
                w2.pay([{"payee": to.account, "amount": 1}])
                rows.append((k, "stalls; new heads pay after ejection"))
            except Stall:
                rows.append((k, "stalls; new heads stall too"))
    return rows

def empty_flood(P):
    P.open_fee, P.min_fee, P.chain_cap = 100, 10, 50
    P.n, P.m, P.v, P.u = 10, 12, 3, 3
    P.balanced_ops = 0
    if P.hidden_amounts:
        hidden.PROFILES["flood"] = hidden.Profile("flood", toll=P.min_fee, cap=10_000_000, out_bits=24,
                                                  open_fee=P.open_fee)
        P.profile = "flood"

    lab = Lab(P, seats=60, seed=7, stake=10 ** 12) if P.hidden_amounts else lab_for(P, seats=60)
    f = lab.open_account("flooder", 0)
    made, why = 0, ""
    for _ in range(200):
        try:
            f.pay([])
            made += 1
        except (Refused, Stall) as e:
            why = getattr(e, "why", str(e))
            break
    hidden.PROFILES.pop("flood", None)
    cost = 100 + 10
    return made >= 200, (f"{made} empty payments, then refused ({why}); each head cost at least {P.min_fee} "
                         f"micro-dollars" if made < 200 else f"{made} empty payments for nothing")

def seed_grinding(P, tries=2000):

    from ecash2.core import head_digest
    lab = lab_for(P, rotten=1 / 3, seed=9)
    w = lab.open_account("grinder", 5_000_000)
    rot = lambda head: sum(lab.net.checkers[s].behavior == "rotten" for s in signer_places(P, lab.roster, head))
    base = dict(w.head, index=w.head["index"] + 1)
    single = rot(base)
    if P.hidden_amounts:
        vary = lambda i: dict(base, balance_c=hidden.cx(hidden.zk.commit(w.balance())[0]))
    else:
        vary = lambda i: dict(base, balance=base["balance"] - i)
    best = max(rot(vary(i)) for i in range(tries))
    return best > single, f"rotten places: {single} of {P.m} on one draw, best of {tries} free variants {best}"

def late_credit(P):
    if getattr(P, "late_fold", False):
        P = dataclasses.replace(P, late_fold=False)

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.tick(P.fold_window + 1)
    try:
        bob.pay([], [lab.credit(c, 0)])
        return True, f"credit folded {P.fold_window + 1} epochs after payment, past its window of {P.fold_window}"
    except (Refused, Stall) as e:
        return False, f"credit refused {P.fold_window + 1} epochs on ({getattr(e, 'why', e)})"

def exposure_overrun(P):
    lab = Lab(P, seats=300, seed=4)
    alice, bob = lab.open_account("alice", 1_000_000), lab.open_account("bob", 0)

    for c in lab.checkers:
        c.open.clear()

    if P.hidden_amounts:
        prof = hidden.PROFILES[P.profile]
        lock = min((b[1] for b in prof.bands if b[0] <= 10_000 <= b[1]), default=prof.cap)
        stake = int(2.7 * lab.checkers[0].exposure(lock))
    else:
        stake = 60_000
        full = alice.head["balance"] + alice.head.get("fee_credit", 0)
        if lab.checkers[0].exposure(full) > stake:
            stake = int(1.35 * lab.checkers[0].exposure(full))

    for c in lab.checkers:
        lab.roster.stake[c.seat] = stake
    paid, why = 0, ""

    for _ in range(8 if P.hidden_amounts else 40):
        try:
            alice.pay([{"payee": bob.account, "amount": 10_000}])
            paid += 1
        except (Refused, Stall) as e:
            why = getattr(e, "why", str(e))
            break
    worst = max(c.exposure() / max(1, lab.roster.stake[c.seat]) for c in lab.checkers)
    if not P.fixes["exposure_lock"] or paid >= 1:
        pass
    else:
        return True, f"no payment fitted the stake at all: the test exercises nothing ({why}; head {alice.head.get('balance')} + {alice.head.get('fee_credit')})"
    return worst > 1.0, (f"{paid} payments of $0.01 from a $1 balance inside one window, then {'stalled (' + why + ')' if why else 'no stall'}; "
                         f"the most exposed seat's open heads need {worst:.1f} times its stake")

def refold_rotten_verifiers(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    for s in verifier_places(P, lab.roster, alice.head):
        lab.net.checkers[s].behavior = "rotten"
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    bob.pay([], [lab.credit(c, 0)])
    try:
        bob.pay([], [lab.credit(c, 0)])
        return True, f"bob folded the credit twice; holds {balance(bob) / 1e6:.2f} of 1.00 dollars paid"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, (f"second fold refused by the paying head's honest signers ({getattr(e, 'why', e)}); "
                       f"bob holds {balance(bob) / 1e6:.2f}")

def rogue_key_quorum(P):

    P.n, P.m, P.v, P.u = 4, 5, 2, 2
    P.balanced_ops = 0
    if getattr(P, "seed_table", False):
        P.seed_table = P.miss_reports = False
        P.table_cap = 0
    for trial in range(40):
        lab = seed_small_lab(P, 36, 100 + trial)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        nxt = dict(alice.head, index=alice.head["index"] + 1)
        places = signer_places(P, lab.roster, nxt)
        x, targets = places[-1], places[:P.n - 1]
        if x in verifier_places(P, lab.roster, nxt):
            continue
        break
    for s in verifier_places(P, lab.roster, nxt):
        lab.net.checkers[s].behavior = "rotten"
    lab.net.checkers[x].behavior = "rotten"
    why_rot, held = None, {}
    if KEY_ROTATION:
        def pick(nxt):
            held["rk"], held["r"] = bls.rogue_key([bytes.fromhex(lab.roster.announced_bls[nxt][t][0]) for t in targets])
            return None, (held["rk"], bls.sign(held["r"], b"no proof of possession can be made for this key"))
        why_rot = rot_register(lab, x, pick=pick)
        rk, r = held["rk"], held["r"]
    else:
        e0 = lab.roster.current()
        rk, r = bls.rogue_key([lab.roster.bls_key(e0, t) for t in targets])
        junk = bls.sign(r, b"no proof of possession can be made for this key")
        lab.rekey_bls(x, rk, junk)
    registered = lab.roster.bls_key(lab.roster.current(), x) == rk
    alice.pay([])
    if signer_places(P, lab.roster, alice.head) != places:
        raise RuntimeError("lab setup: places moved; the test cannot run")
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    bob.pay([], [lab.credit(c, 0)])
    fold = lab.credit(c, 0)
    ch = bob.bind([], [fold])
    ke = lab.roster.current() if KEY_ROTATION else None

    es = lab.roster.current() if getattr(P, "sign_epoch", False) else None
    forged = bls.sign(r, consume_at(P, consume_msg(credit_nullifier(c, 0), bob.account, ch, ke), es))
    fold["consume"] = {"signers": targets + [x], "agg": forged.hex(), "consumer": bob.account, "consumer_head": ch.hex()}
    if ke is not None:
        fold["consume"]["epoch"] = ke
    if es is not None:
        fold["consume"]["es"] = es
    try:
        bob.pay([], [bob.verifier_approvals(fold)], ready=True)
        return True, (f"rogue key {'registered' if registered else 'refused'}; forged quorum over {P.n - 1} honest "
                      f"signers who never approved; bob holds {balance(bob) / 1e6:.2f} of 1.00 dollars")
    except (Refused, Stall) as e:
        return False, (f"rogue key {'registered' if registered else 'refused at registration (' + (why_rot or lab.roster.refused_keys[-1][2]) + ')'}"
                       f"; forged refold refused ({getattr(e, 'why', e)})")

def unaccepted_branch(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, dave = lab.open_account("bob", 0), lab.open_account("dave", 0)
    start = balance(alice)
    places, ver = shape(lab, alice, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    alice.acceptance(a)
    bob.pay([], [lab.credit(a, 0)])
    b = fork(alice, [], avoid=honest)
    try:
        alice.acceptance(b)
        note = "copy b accepted"
    except Refused as e:
        note = f"copy b refused acceptance ({e.why})"
    alice.advance(b)
    try:
        c = alice.pay([{"payee": dave.account, "amount": 1_000_000}])
        dave.pay([], [lab.credit(c, 0)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"{note}; spending onward from b refused ({getattr(e, 'why', e)})"
    made = balance(alice) + balance(bob) + balance(dave) - start
    return balance(dave) > 0 and made > 0, (f"{note}; alice spent onward from b; bob and dave both paid; "
                                            f"{made / 1e6:.2f} dollars more than alice had")

def payee_checks():
    P = Params(**PROFILE)
    lab = lab_for(P, seed=9)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    first = bob.deliver_early(c, 0, 1_000_000)
    try:
        bob.deliver_early(c, 0, 1_000_000)
        twice = "delivered twice"
    except Refused as e:
        twice = e.why

    places, ver = shape(lab, alice, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    b = fork(alice, [{"payee": carol.account, "amount": 1_000_000}], avoid=honest)
    alice.acceptance(a)
    bob.pay([], [lab.credit(a, 0)])
    early = carol.deliver_early(b, 0, 1_000_000)
    try:
        carol.pay([], [lab.credit(b, 0)])
        fold = "carol's fold accepted"
    except (Refused, DoubleSpendCaught) as e:
        fold = f"carol's fold refused ({getattr(e, 'why', e)})"

    alice.advance(b)
    lab.set_behavior(signer_places(P, lab.roster, alice.head), "rotten")

    if getattr(P, "fold_release", False):
        d = alice.collect(alice.build([{"payee": carol.account, "amount": 1}], []))
    else:
        d = alice.pay([{"payee": carol.account, "amount": 1}])
    try:
        carol.deliver_early(d, 0, 1)
        pre = "delivered"
    except Refused as e:
        pre = e.why
    ok = (first == "deliver" and "already delivered" in twice and early == "deliver" and "refused" in fold
          and "acceptance" in pre)
    detail = {"reservation": f"first delivery: {first}; second against the same credit: {twice}",
              "stated_risk": f"conflicting copy b passed carol's own checks (delivered: {early}); later {fold}; "
                             f"this is the risk the payee takes by delivering early",
              "unaccepted": f"a certified payment from unaccepted copy b (its signers rotten): {pre}"}
    print(f"[{'PASS' if ok else 'FAIL'}] payee's choice: early delivery checks")
    for k, v in detail.items():
        print(f"   {k}: {v}")
    return ok, detail

def consume_checks():
    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    places = signer_places(P, lab.roster, alice.head)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.net.checkers[places[0]].bad_consume = True
    bob.single_checks = 0
    cr = bob.claimed(lab.credit(c, 0))
    fold = bob.approvals(cr)
    collector_ok = places[0] not in fold["consume"]["signers"] and bob.single_checks > 0

    bad = dict(fold, consume=dict(fold["consume"], agg=bls.sign(lab.net.checkers[places[1]].bsk, b"x").hex()))
    calls = {"fav": 0, "single": 0}
    fav0, ver0 = bls.fast_aggregate_verify, bls.verify
    bls.fast_aggregate_verify = lambda *a: (calls.__setitem__("fav", calls["fav"] + 1), fav0(*a))[1]
    bls.verify = lambda *a: (calls.__setitem__("single", calls["single"] + 1), ver0(*a))[1]
    why = consume_quorum_ok(P, lab.roster, c, credit_nullifier(c, 0), bad["consume"], bob.account, bob.bind([], [cr]))
    bls.fast_aggregate_verify, bls.verify = fav0, ver0
    load_ok = why == "consumption aggregate fails; refused whole" and calls == {"fav": 1, "single": 0}
    bob.pay([], [fold], ready=True)

    lab2 = lab_for(P, seed=8)
    a2, b2 = lab2.open_account("alice", 5_000_000), lab2.open_account("bob", 0)
    pl = signer_places(P, lab2.roster, a2.head)
    lab2.set_behavior(pl, "rotten")
    lab2.set_behavior(verifier_places(P, lab2.roster, a2.head), "rotten")
    c2 = a2.pay([{"payee": b2.account, "amount": 1_000_000}])
    q1 = b2.approvals(b2.claimed(lab2.credit(c2, 0)))
    b2.pay([], [q1], ready=True)
    q2 = b2.approvals(b2.claimed(lab2.credit(c2, 0)))
    b2.pay([], [q2], ready=True)
    both = consume_conflict_signers(P, lab2.roster, c2, 0, q1["consume"], q2["consume"])
    r = burn(lab2.roster, both, 0)
    ev_ok = len(both) >= 2 * P.n - P.m and r["seats_burned"] == len(both)
    ok = collector_ok and load_ok and ev_ok
    detail = {"collector": f"bad approval found by {bob.single_checks} single checks on the collector, dropped, fold "
                           f"completed with {len(fold['consume']['signers'])} approvals",
              "load_rule": f"tampered aggregate: '{why}' after {calls['fav']} aggregate check and {calls['single']} single checks",
              "evidence": f"two consumption quorums for one credit: {len(both)} keys in both lists burned "
                          f"({r['burned'] / 1e6:.0f} dollars); at least 2n - m = {2 * P.n - P.m}"}
    print(f"[{'PASS' if ok else 'FAIL'}] consumption quorum checks")
    for k, v in detail.items():
        print(f"   {k}: {v}")
    return ok, detail

def durable_claim():
    d = tempfile.mkdtemp()
    m = Memory(os.path.join(d, "seat.db"))
    r1 = m.claim(b"head-1", b"body-A", lambda s: b"sigA")
    m.close()
    m2 = Memory(os.path.join(d, "seat.db"))
    r2 = m2.claim(b"head-1", b"body-B", lambda s: b"sigB")
    r3 = m2.claim(b"head-1", b"body-A", lambda s: b"sigA2")
    ok = r1[0] == "new" and r2[0] == "conflict" and r2[3] == b"body-A" and r3[0] == "same" and r3[2] == b"sigA"
    print(f"[{'PASS' if ok else 'FAIL'}] durable claim survives a restart: second body refused with the first as "
          f"evidence; an honest retry gets the same signature")
    return ok

def numeric_head_alias(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    head, last = dict(alice.head), alice.last
    opens = (alice.bal_open, alice.fc_open) if P.hidden_amounts else None
    alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    bob.pay([], [lab.credit(alice.last, 0)])
    alice.head, alice.last = dict(head, index=float(head["index"])), last
    if opens:
        alice.bal_open, alice.fc_open = opens
    try:
        c2 = alice.pay([{"payee": carol.account, "amount": 1_000_000}])
        carol.pay([], [lab.credit(c2, 0)])
        return True, f"head spent twice with every checker honest: bob {balance(bob) / 1e6:.2f}, carol {balance(carol) / 1e6:.2f}"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"re-encoded head refused ({getattr(e, 'why', e)})"

def output_index_alias(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    bob.pay([], [lab.credit(c, 0)])
    try:
        bob.pay([], [lab.credit(c, -1)])
        return balance(bob) > 1_000_000, f"same output folded again as index -1: bob holds {balance(bob) / 1e6:.2f} of 1.00"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"index -1 refused ({getattr(e, 'why', e)}); bob holds {balance(bob) / 1e6:.2f}"

def opening_without_acceptance(P):

    from ecash2.core import Wallet, genesis_head, fee_for
    lab = lab_for(P)
    bob = lab.open_account("bob", 0)
    w = Wallet(P, lab.roster, lab.net, "minter")
    wire = lab.wire(w.account, P.open_fee + P.min_fee)
    if w.head is None:
        w.head = genesis_head(w.account, lab.roster.current(), lab.roster.issue_beacon(P, w.account, wire),
                              P.hidden_amounts)
    lab.set_behavior(signer_places(P, lab.roster, w.head), "rotten")
    from ecash2.core import binding_digest, fold_binding
    req = w.build([], [wire], fee=fee_for(P, []))
    if P.hidden_amounts:
        from ecash2.core import fold_descriptor
        (_, nb, _), = w._hbuilt.values()
        d = fold_descriptor(wire, P)
        extra = {k: req.body[k] for k in ("epoch", "roster", "places")}
        body, proofs, nb, nf, _ = hidden.make_payment(hidden.PROFILES[P.profile], w.head, w.bal_open, w.fc_open, [],
                                                      [(d["nul"], d["amount"])], [], fee=req.body["fee"],
                                                      new_bal_value=nb.v + 50_000_000, extra=extra,
                                                      epoch=req.body["new_head"]["epoch"],
                                                      compact=P.compact_proofs, bal_bits=P.bal_bits)
        body["zk"] = proofs
        w._hbuilt = {"cheat": (body, nb, nf)}
        req = Certificate(body, {}, [], None, [wire])
        amount = min(20_000_000, hidden.PROFILES[P.profile].cap // 2)
    else:
        req.body["new_head"]["balance"] += 50_000_000
        amount = 20_000_000
    fold = w.approvals(wire, fold_binding(P, w.head, binding_digest(req.body)))
    req.folds = [fold]
    w.collect(req)
    w.advance(req)
    try:
        w.acceptance(req)
        accepted = "accepted"
    except (Refused, Silent) as e:
        accepted = f"refused by its verifiers ({getattr(e, 'why', e)})"
    try:
        c = w.pay([{"payee": bob.account, "amount": amount}])
        bob.pay([], [lab.credit(c, 0)])
        return True, f"opening {accepted}; ${amount / 1e6:.0f} of the invented $50 reached bob through honest checkers"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"opening {accepted}; spending from it refused ({getattr(e, 'why', e)})"

def duplicate_fold_past_verifiers(P):

    lab = lab_for(P)
    alice, bob, carol = (lab.open_account(n, 5_000_000 if n == "alice" else 0) for n in ("alice", "bob", "carol"))
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.set_behavior(signer_places(P, lab.roster, bob.head), "rotten")
    f = bob.claimed(lab.credit(c, 0))
    binding = bob.bind([], [f, f])
    fa = bob.approvals(f, binding)
    req = bob.collect(bob.build([], [fa, fa]))
    bob.advance(req)
    try:
        bob.acceptance(req)
        accepted = "accepted by bob's verifiers"
    except (Refused, Silent) as e:
        return False, f"doubled fold refused by bob's honest verifiers ({getattr(e, 'why', e)})"
    try:
        c2 = bob.pay([{"payee": carol.account, "amount": 2_000_000}])
        carol.pay([], [lab.credit(c2, 0)])
        return True, f"{accepted}; carol holds {balance(carol) / 1e6:.2f} from a credit of 1.00"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"{accepted}; spending it refused ({getattr(e, 'why', e)})"

def approvals_reused_across_forks(P):

    lab = lab_wide(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol, dave = (lab.open_account(n, 0) for n in ("bob", "carol", "dave"))
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.set_behavior(signer_places(P, lab.roster, bob.head), "rotten")
    lab.set_behavior(verifier_places(P, lab.roster, bob.head), "rotten")
    head, last = dict(bob.head), bob.last
    f = bob.claimed(lab.credit(c, 0))
    out = []
    for payee in (carol, dave):
        bob.head, bob.last = dict(head), last
        try:
            pay = [{"payee": payee.account, "amount": 1_000_000 - P.min_fee}]
            fa = bob.approvals(f, bob.bind(pay, [f]))
            cert = bob.collect(bob.build(pay, [fa]))
            bob.advance(cert)
            bob.acceptance(cert)
            payee.pay([], [lab.credit(cert, 0)])
            out.append(payee)
        except (Refused, Stall, DoubleSpendCaught) as e:
            note = f"fork to {'dave' if payee is dave else 'carol'} refused ({getattr(e, 'why', e)})"
            return False, note + f"; carol holds {balance(carol) / 1e6:.2f}"
    return len(out) == 2, f"one credit of 1.00 folded in two forks: carol {balance(carol) / 1e6:.2f}, dave {balance(dave) / 1e6:.2f}"

def epoch_backdating(P):

    lab = lab_for(P)
    lab.tick(1)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    if P.hidden_amounts:
        req = alice.build([{"payee": bob.account, "amount": 1_000_000}], [], epoch=lab.roster.current() + 50)
    else:
        req = alice.build([{"payee": bob.account, "amount": 1_000_000}], [])
        req.body["new_head"]["epoch"] = lab.roster.current() + 50
    try:
        cert = alice.collect(req)
        alice.advance(cert)
        alice.acceptance(cert)
        lab.tick(P.fold_window + 2)
        bob.pay([], [lab.credit(cert, 0)])
        return True, f"head dated 50 epochs ahead certified; its credit folded {P.fold_window + 2} epochs on, past the window"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"head dated in a future epoch refused ({getattr(e, 'why', e)})"

def free_candidate_wallets(P, tries=400):

    from ecash2.core import Wallet
    lab = lab_for(P, rotten=1 / 3, seed=9)
    best, seen = -1, 0
    for i in range(tries):
        w = Wallet(P, lab.roster, lab.net, f"cand{i}")
        if w.head is None:
            continue
        seen += 1
        best = max(best, sum(lab.net.checkers[s].behavior == "rotten" for s in signer_places(P, lab.roster, w.head)))
    if seen == 0:
        return False, f"{tries} wallets made for free: none has places until its opening wire is paid"
    return True, f"{seen} free candidate wallets inspected; best opening has {best} rotten of {P.m} places"

def fee_credit_to_balance(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 0), lab.open_account("bob", 0)
    outs = [{"payee": bob.account, "amount": P.open_fee // 2}]
    if P.hidden_amounts:
        req = hidden_cheat(alice, outs, new_fc_value=0, forge=True)
    else:
        req = alice.build(outs, [], new_fee_credit=0)
        old = req.body["old_head"]
        req.body["new_head"]["balance"] = old["balance"] + old["fee_credit"] - req.body["fee"] - outs[0]["amount"]
    try:
        c = alice.collect(req)
        alice.advance(c)
        alice.acceptance(c)
        bob.pay([], [lab.credit(c, 0)])
        return True, f"prepaid fee credit paid out as cash: bob holds {balance(bob) / 1e6:.2f}"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"refused ({getattr(e, 'why', e)})"

def cap_split_across_outputs(P):

    lab = Lab(P, seats=300, seed=7, stake=10 ** 12)
    cap = hidden.PROFILES[P.profile].cap if P.hidden_amounts else P.payment_cap
    bands = hidden.PROFILES[P.profile].bands if P.hidden_amounts else ()
    band, each = None, cap
    if bands:
        band = min(bands, key=lambda b: b[1] - b[0])
        each = band[1] * 3 // 5
        cap = band[1]
    alice, bob = lab.open_account("alice", 3 * max(cap, each)), lab.open_account("bob", 0)
    outs = [{"payee": bob.account, "amount": each}] * 2
    try:
        if P.hidden_amounts:
            c = alice.collect(hidden_cheat(alice, outs, cap_each=True,
                                           **({"band": band} if band else {})))
            alice.advance(c)
            alice.acceptance(c)
            bob.pay([], [lab.credit(c, 0), lab.credit(c, 1)])
            if balance(bob) != 2 * each:
                wrong(f"bob holds {balance(bob) / 1e6:.2f}")
        else:
            alice.pay(outs)
        return True, f"one payment moved {2 * each / 1e6:.0f} dollars against a cap of {cap / 1e6:.0f}"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"refused ({getattr(e, 'why', e)})"

def framing_by_padding(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    places, ver = shape(lab, alice, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    with all_replies(P):
        a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    b = fork(alice, [{"payee": carol.account, "amount": 1_000_000}], avoid=honest)
    victim = honest[0]
    b.sigs[victim] = {"serial": 1, "sig": "00" * 64}
    named = conflict_signers(P, lab.roster, a, b) or []
    return victim in named, (f"honest seat {victim} {'named' if victim in named else 'not named'} among "
                             f"{len(named)} seats to burn")

def burned_seat_still_drawn(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    burned = signer_places(P, lab.roster, alice.head)[:10]
    burn(lab.roster, burned, 0)
    if KEY_ROTATION:
        for x in burned:
            try:
                lab.net.checkers[x].rotate_key()
            except (Silent, Refused):
                pass
    lab.tick(1)
    hits = 0
    for i in range(5):
        try:
            w = lab.open_account(f"new{i}", 0)
        except Stall:
            hits += 1
            continue
        hits += len(set(burned) & set(signer_places(P, lab.roster, w.head) + verifier_places(P, lab.roster, w.head)))
    tp = getattr(lab.roster, "tier_pools", None)
    if tp is not None:
        e = lab.roster.current()
        tiered = sum(1 for x in burned if x in lab.roster.epochs[e] and tp.tier_of_seat(lab.roster, e, x) is not None)
        return hits > 0, (f"burned seats drawn {hits} times on 5 heads made after the burn; {tiered} of {len(burned)} "
                          f"burned seats hold a tier")
    return hits > 0, f"burned seats drawn {hits} times on 5 heads made after the burn"

def delayed_payment_keeps_approvals():

    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob, carol = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0), lab.open_account("carol", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    f = bob.claimed(lab.credit(c, 0))
    fa = bob.approvals(f, bob.bind([], [f]))
    req = bob.build([], [fa])
    lab.tick(1)
    try:
        cert = bob.collect(req)
        bob.advance(cert)
        bob.acceptance(cert)
        c2 = bob.pay([{"payee": carol.account, "amount": 500_000}])
        carol.pay([], [lab.credit(c2, 0)])
        ok = cert.accept is not None and balance(carol) >= 500_000 - P.min_fee and \
            balance(bob) <= 1_000_000 - 500_000
        print(f"   bob {balance(bob) / 1e6:.2f}, carol {balance(carol) / 1e6:.2f}")
    except (Refused, Stall, DoubleSpendCaught, Silent) as e:
        print("   refused:", getattr(e, "why", e))
        ok = False
    print(f"[{'PASS' if ok else 'FAIL'}] a payment delayed into the next epoch keeps its approvals, is accepted and spends onward")
    return ok

def serialization_keeps_acceptance():
    from ecash2.core import ser, acceptance_ok
    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    back = deser(ser(c))
    ok = back.accept == c.accept and acceptance_ok(P, lab.roster, back) is None
    print(f"[{'PASS' if ok else 'FAIL'}] a certificate survives serialization with its acceptance")
    return ok

def junk_entry_hides_skip(P):

    from ecash2.core import valid_signers
    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    places = signer_places(P, lab.roster, alice.head)
    lab.set_behavior(places, "rotten")
    h = places[10]
    lab.net.checkers[h].behavior = "honest"
    g = places[20:20 + few(P)]
    lab.set_behavior(g, "silent")
    with all_replies(P):
        a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    assert h in a.sigs
    lab.set_behavior(g, "honest")
    req = alice.build([{"payee": carol.account, "amount": 1_000_000}], [])
    req.sigs[h] = {"serial": 1, "sig": "00" * 64}
    try:
        with all_replies(P):
            b = alice.collect(req, skip_refusers=False)
        for s in places:
            if len(valid_signers(P, lab.roster, b, places)) >= P.n:
                break
            if s not in b.sigs:
                b.sigs[s] = lab.net.checkers[s].sign(b)
        ok = cert_valid(P, lab.roster, b) is None
        return ok, f"second copy {'certified' if ok else 'not certified'}; honest signers {sum(s in b.sigs for s in g)} of {len(g)} never asked h"
    except DoubleSpendCaught as e:
        return False, f"caught: an honest signer found h's entry invalid, queried h and got its signature on the first copy"

def deep_answer_hides_skip(P):
    with all_replies(P):
        return _deep_answer_hides_skip(P)

def _deep_answer_hides_skip(P):

    import ecash2.core as core
    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    places = signer_places(P, lab.roster, alice.head)
    lab.set_behavior(places, "rotten")
    h = places[10]
    lab.net.checkers[h].behavior = "honest"
    g = places[20:20 + few(P)]
    lab.set_behavior(g, "silent")
    pad = {}
    for _ in range(P.max_depth + 50):
        pad = {"p": pad}
    req = alice.build([{"payee": bob.account, "amount": 1_000_000}], [])
    req.sigs["pad"] = pad
    note, padded_refused = "", False
    try:
        a = alice.collect(req, skip_refusers=False)
    except (Refused, Stall, DoubleSpendCaught) as e:
        padded_refused = True
        note = f"h refused the padded first copy ({str(getattr(e, 'why', e))[:60]}); "
        a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    if h not in a.sigs and not note:
        padded_refused = True
        note = "h refused the padded first copy; "
        a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    if P.fixes["answer_at_sign"]:
        if not padded_refused:
            raise AssertionError("on-arm: h signed the padded first copy")
        if h not in a.sigs:
            raise AssertionError("on-arm: h refused the padded copy but never signed the clean control")
        note += "h signed the clean control; "
    elif h not in a.sigs:
        raise AssertionError("off-arm: h never signed the padded first copy")
    lab.set_behavior(g, "honest")
    asked = {}
    orig = core.query_all

    def watched(P_, net, seats, account, index, *more):
        out = orig(P_, net, seats, account, index, *more)
        me = getattr(sys._getframe(1).f_locals.get("self"), "seat", None)
        if me in g:
            for s, ans in out:
                if s == h:
                    asked.setdefault(me, []).append(ans)
        return out
    core.query_all = watched
    try:
        b = fork(alice, [{"payee": carol.account, "amount": 1_000_000}], avoid=[h], skip_refusers=False)
    except DoubleSpendCaught:
        return False, note + "caught: an honest signer queried h and got its signature on the first copy"
    finally:
        core.query_all = orig
    ok = cert_valid(P, lab.roster, b) is None
    lim = core.check_depth(P)
    deep = [s for s in g if any(ans is not None and len(ans) == 5 and not core.blob_depth_ok(ans[3], lim)
                                for ans in asked.get(s, []))]
    signed = sum(s in b.sigs for s in g)
    detail = (f"second copy {'certified' if ok else 'not certified'}; {len(deep)} of {len(g)} honest signers queried h "
              f"and got its deep answer, {signed} of {len(g)} signed")
    if not (ok and len(deep) == len(g) and signed == len(g)):

        if ok:
            return True, note + detail + " (a second certificate on one head)"
        wrong(note + detail)
    return True, note + detail + " (read the deep answer as silence)"

def oversized_fold_past_verifiers(P):

    P2 = Params(**{k: getattr(P, k) for k in ("n", "m", "v", "u", "hidden_amounts", "profile", "call_timeout")}, fixes=dict(P.fixes))
    P2.max_fold = 2
    lab = lab_for(P2)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    credits = [bob.claimed(lab.credit(alice.pay([{"payee": bob.account, "amount": 100_000}]), 0))
               for _ in range(3)]
    lab.set_behavior(signer_places(P2, lab.roster, bob.head), "rotten")
    binding = bob.bind([], credits)
    folds = [bob.approvals(c, binding) for c in credits]
    req = bob.collect(bob.build([], folds))
    bob.advance(req)
    try:
        bob.acceptance(req)
        return True, f"a fold of {len(folds)} credits, over the limit of {P2.max_fold}, accepted by bob's verifiers"
    except (Refused, Silent) as e:
        return False, f"refused by bob's honest verifiers ({getattr(e, 'why', e)})"

def wire_replay(P):

    from ecash2.core import wire_verifier_places
    lab = lab_for(P)
    alice = lab.open_account("alice", 0)
    w = lab.wire(alice.account, 5_000_000)
    lab.set_behavior(wire_verifier_places(P, lab.roster, w["wire"]), "rotten")
    alice.pay([], [w])
    try:
        alice.pay([], [dict(w)])
        return True, f"one $5 wire folded twice: alice holds {balance(alice) / 1e6:.2f}"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"second fold of the wire refused ({getattr(e, 'why', e)}); alice holds {balance(alice) / 1e6:.2f}"

def backdated_opening(P):

    from ecash2.core import Wallet, genesis_head, fee_for
    lab = lab_for(P)

    e0 = lab.roster.current() if getattr(lab.roster, "tier_pools", None) is not None else 0
    lab.tick(2)
    w = Wallet(P, lab.roster, lab.net, "opener")
    wire = lab.wire(w.account, P.open_fee + P.min_fee)
    beacon = lab.roster.issue_beacon(P, w.account, wire) if w.head is None else w.head["beacon"]
    w.head = genesis_head(w.account, e0, beacon, P.hidden_amounts)
    try:
        w.pay([], [wire], fee=fee_for(P, []))
        return True, f"opening on epoch {e0}'s roster accepted, its beacon issued in epoch {lab.roster.current()}"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"backdated opening refused ({getattr(e, 'why', e)})"

def second_beacon_from_old_wire(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 0)
    top = lab.wire(alice.account, P.open_fee + P.min_fee)
    try:
        b = lab.roster.issue_beacon(P, alice.account, top)
        return True, f"a second beacon issued to an open account from a top-up wire ({b[:8]})"
    except Refused as e:
        return False, f"refused ({e.why})"

def epoch_only_forks(P):

    lab = lab_wide(P)
    lab.tick(1)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.set_behavior(signer_places(P, lab.roster, bob.head), "rotten")
    lab.set_behavior(verifier_places(P, lab.roster, bob.head), "rotten")
    head, last = dict(bob.head), bob.last
    f = bob.claimed(lab.credit(c, 0))
    pay = [{"payee": carol.account, "amount": 1_000_000 - P.min_fee}]
    now = lab.roster.current()
    folded = 0
    for ep in (now, now - 1):
        bob.head, bob.last = dict(head), last
        try:
            draft = bob.build(pay, [f])
            draft.body["new_head"]["epoch"] = ep
            fa = bob.approvals(f, fold_binding(P, bob.head, binding_digest(draft.body)))
            req = bob.build(pay, [fa])
            req.body["new_head"]["epoch"] = ep
            cert = bob.collect(req)
            bob.advance(cert)
            bob.acceptance(cert)
            carol.pay([], [lab.credit(cert, 0)])
            folded += 1
        except (Refused, Stall, DoubleSpendCaught) as e:
            return False, f"fork dated epoch {ep} refused ({getattr(e, 'why', e)}); carol holds {balance(carol) / 1e6:.2f}"
    return folded == 2, f"one credit of 1.00 folded in two forks differing only in epoch: carol holds {balance(carol) / 1e6:.2f}"

def account_past_lifetime(P):

    P.lifetime = 2
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.tick(P.lifetime + 1)
    try:
        alice.pay([{"payee": bob.account, "amount": 1_000_000}], [lab.wire(alice.account, 1_000_000)])
        return True, f"a fold certified {P.lifetime + 1} epochs after the beacon, past L = {P.lifetime}"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"refused ({getattr(e, 'why', e)})"

def late_opening(P):

    from ecash2.core import Wallet, fee_for
    P.lifetime = 2
    lab = lab_for(P)
    from ecash2.core import genesis_head
    w = Wallet(P, lab.roster, lab.net, "late")
    wire = lab.wire(w.account, P.open_fee + P.min_fee)
    e = lab.roster.current()
    beacon = lab.roster.issue_beacon(P, w.account, wire) if w.head is None else w.head["beacon"]
    w.head = genesis_head(w.account, e, beacon, P.hidden_amounts)
    lab.tick(P.lifetime + P.closing_window + 1)
    try:
        w.pay([], [wire], fee=fee_for(P, []))
        return True, f"opened {P.lifetime + P.closing_window + 1} epochs after its beacon"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"refused ({getattr(e, 'why', e)})"

def burn_without_tick(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    burned = signer_places(P, lab.roster, alice.head)[:10]
    burn(lab.roster, burned, 0)
    hits = 0
    for i in range(5):
        w = lab.open_account(f"new{i}", 0)
        hits += len(set(burned) & set(signer_places(P, lab.roster, w.head) + verifier_places(P, lab.roster, w.head)))
    return hits > 0, f"burned seats drawn {hits} times on 5 heads made right after the burn, no tick"

def opening_dated_one_back(P):

    from ecash2.core import Wallet, genesis_head, fee_for
    lab = lab_for(P)
    lab.tick(2)
    w = Wallet(P, lab.roster, lab.net, "opener")
    wire = lab.wire(w.account, P.open_fee + P.min_fee)
    beacon = lab.roster.issue_beacon(P, w.account, wire) if w.head is None else w.head["beacon"]
    w.head = genesis_head(w.account, lab.roster.current() - 1, beacon, P.hidden_amounts)
    try:
        w.pay([], [wire], fee=fee_for(P, []))
        return True, f"opening dated epoch {lab.roster.current() - 1} accepted, its beacon issued in epoch {lab.roster.current()}"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"refused ({getattr(e, 'why', e)})"

def wire_squatting_check():

    P = Params(**PROFILE)
    lab = lab_for(P)
    alice = lab.open_account("alice", 0)
    w = lab.wire(alice.account, 5_000_000)
    for junk in (b"\x01" * 32, b"\x02" * 32):
        for s in wire_verifier_places(P, lab.roster, w["wire"]):
            try:
                lab.net.checkers[s].approve(w, alice.account, junk)
            except (Refused, Silent):
                pass
    why = lab.roster.record_wires(P, alice.build([], [w]))
    before = balance(alice)
    try:
        alice.pay([], [w])
        ok = why is not None and balance(alice) >= before + 5_000_000 - P.min_fee
    except (Refused, Stall, DoubleSpendCaught) as e:
        print("   owner refused:", getattr(e, "why", e))
        ok = False
    print(f"[{'PASS' if ok else 'FAIL'}] approval requests and a bare claim by a stranger reserve nothing; "
          f"the owner folds the wire")
    return ok

def beacon_race_check(threads=16):

    import threading
    from ecash2.core import Wallet
    P = Params(**PROFILE)
    lab = lab_for(P)
    w = Wallet(P, lab.roster, lab.net, "racer")
    wire = lab.wire(w.account, P.open_fee + P.min_fee)
    wins, start = [], threading.Barrier(threads)

    def go():
        start.wait()
        try:
            wins.append(lab.roster.issue_beacon(P, w.account, wire))
        except Refused:
            pass
    ts = [threading.Thread(target=go) for _ in range(threads)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ok = len(wins) == 1
    print(f"[{'PASS' if ok else 'FAIL'}] {threads} concurrent beacon requests on one wire: {len(wins)} issued")
    return ok

def negative_epoch_check():
    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    bad = dict(alice.head, epoch=-1)
    try:
        signer_places(P, lab.roster, bad)
        ok = False
    except Refused:
        ok = True
    req = alice.build([{"payee": bob.account, "amount": 1_000_000}], [])
    req.body["new_head"]["epoch"] = -1
    try:
        got = alice.collect(req)
        ok = False
    except (Refused, Stall):
        pass
    print(f"[{'PASS' if ok else 'FAIL'}] heads naming epoch -1 refused, as old head and as new head")
    return ok

def false_proof_evidence_check():

    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    places = signer_places(P, lab.roster, bob.head)
    lab.set_behavior(places, "rotten")
    f = bob.claimed(lab.credit(c, 0))
    fa = bob.approvals(f, bob.bind([], [f, f]))
    cert = bob.collect(bob.build([], [fa, fa]))
    named = false_proof_signers(P, lab.roster, cert) or []
    honest = lab.open_account("dave", 0)
    clean = false_proof_signers(P, lab.roster, alice.last)
    rep_ = burn(lab.roster, named, 0) if named else {}
    burned = all(lab.roster.stake.get(x, 0) == 0 and x in lab.roster.tombstoned for x in named)
    from ecash2.core import valid_signers, ser
    exact = sorted(named) == valid_signers(P, lab.roster, cert)
    padded = deser(ser(cert))
    padded.body["folds"] = [dict(d, nul=[d["nul"]]) for d in padded.body["folds"]]

    padded = bob.collect(Certificate(padded.body, {}, [], padded.prev, padded.folds))
    try:
        named2 = false_proof_signers(P, lab.roster, padded) or []
        no_raise = len(named2) >= P.n and named2 == valid_signers(P, lab.roster, padded)
        if not no_raise:
            print(f"   malformed nullifier named {len(named2)} signers, not the valid signers")
    except Exception as e:
        no_raise = False
        print(f"   malformed nullifier raised {type(e).__name__}")
    ok = len(named) >= P.n and set(named) <= set(places) and exact and clean is None and burned and no_raise
    print(f"[{'PASS' if ok else 'FAIL'}] a doubled fold names exactly its {len(named)} valid signers; a valid "
          f"certificate names none; a malformed nullifier raises nothing")
    return ok

def framing_across_key_change_check():

    from nacl.signing import SigningKey
    from ecash2.core import valid_signers, sig_msg
    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    places = signer_places(P, lab.roster, c.spent_head())
    victim = next(s for s in places if s not in c.sigs)
    k2 = SigningKey.generate()
    if KEY_ROTATION:
        if rot_register(lab, victim, vk=k2.verify_key.encode()) is not None:
            raise RuntimeError("lab setup: the victim's next key was refused")
    else:
        ep = dict(lab.roster.epochs[-1])
        ep[victim] = k2.verify_key.encode().hex()
        nb = {ch.seat: (ch.bpk, ch.bpop) for ch in lab.checkers}
        lab.roster.new_epoch(ep, nb, P.fixes["proof_of_possession"], P.fixes["tombstone"])
    from ecash2.core import ser
    forged = deser(ser(c))
    from ecash2.core import at_epoch

    def entry(key, bd, seat, serial):

        if getattr(P, "sign_epoch", False):
            es = lab.roster.current()
            return (key.sign(at_epoch(sig_msg(bd, seat, serial), es)).signature + es.to_bytes(4, "big")).hex()
        return key.sign(sig_msg(bd, seat, serial)).signature.hex()

    forged.sigs[victim] = {"serial": 1, "sig": entry(k2, forged.digest(), victim, 1)}
    ok = victim not in valid_signers(P, lab.roster, forged)
    from ecash2.core import conflict_signers

    from ecash2.core import valid_signers, sigs_ok, canon
    other = deser(ser(c))
    e2 = lab.roster.current()
    oh = dict(other.body["old_head"], epoch=e2)
    pl2 = signer_places(P, lab.roster, oh)
    from ecash2.core import named_signer_places
    other.body = dict(other.body, old_head=oh, epoch=e2, roster=lab.roster.digest(e2),
                      places=H("places", canon(named_signer_places(P, lab.roster, oh))).hex())
    if KEY_ROTATION:
        other.body["new_head"] = dict(other.body["new_head"], epoch=e2)
    other.sigs = {}
    for i, seat in enumerate(pl2[:P.n]):
        key = k2 if seat == victim else lab.net.checkers[seat].sk
        other.sigs[seat] = {"serial": 5 + i, "sig": entry(key, other.digest(), seat, 5 + i)}
    isolated = sigs_ok(P, lab.roster, other) is None and \
        bool(set(valid_signers(P, lab.roster, c)) & set(valid_signers(P, lab.roster, other)))
    ok &= isolated and not conflict_signers(P, lab.roster, c, other)
    print(f"[{'PASS' if ok else 'FAIL'}] an entry forged with a seat's later key is not counted against it; a valid "
          f"certificate for another encoding of the head names no one (exact-head guard isolated: {isolated})")
    return ok

def verifier_quorum_checks():

    P = Params(**PROFILE)
    ok = True
    for silent, want in ((P.v - P.u, True), (P.v - P.u + 1, False)):
        lab = lab_for(P)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        lab.set_behavior(verifier_places(P, lab.roster, alice.head)[:silent], "silent")
        try:
            alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        except Refused as err:
            raise
        live = getattr(alice, "accept_error", None) is None
        print(f"   {silent} of {P.v} verifiers silent: payment {'accepted' if live else 'held: ' + alice.accept_error}")
        ok &= live == want
    for rotten, want in ((2 * P.u - P.v, True), (2 * P.u - P.v - 1, False)):
        lab = lab_for(P)
        alice = lab.open_account("alice", 5_000_000)
        bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
        lab.set_behavior(signer_places(P, lab.roster, alice.head), "rotten")
        ver = verifier_places(P, lab.roster, alice.head)
        lab.set_behavior(ver[:rotten], "rotten")
        honest = ver[rotten:]
        a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], accept=False)
        b = fork(alice, [{"payee": carol.account, "amount": 1_000_000}], accept=False)
        need = P.u - rotten
        both = True
        try:
            alice.acceptance(a, avoid=honest[need:])
            alice.skip_verifier_refusers = True
            alice.acceptance(b, avoid=honest[:need])
        except (Refused, Silent):
            both = False
        print(f"   {rotten} of {P.v} verifiers rotten: two forks {'both accepted' if both else 'not both accepted'}")
        ok &= both == want
    print(f"[{'PASS' if ok else 'FAIL'}] verifier quorum {P.u} of {P.v}: liveness with {P.v - P.u} silent, "
          f"safety below {2 * P.u - P.v} rotten")
    return ok

def lifetime_close_check():

    from ecash2.core import fee_for
    P = Params(**PROFILE)
    P.lifetime, P.payment_cap = 2, 3_000_000
    lock = getattr(P, "evidence_lock", False)
    if lock:
        from ecash2.core import evidence_epochs
        P.closing_window = 3 * (evidence_epochs(P) + 1)
    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    probe = lab.open_account("probe", 1_000_000) if lock else None

    inflator = lab.open_account("inflator", 5_000_000) if getattr(P, "echo_wait", False) else alice
    lab.tick(P.lifetime + 1)
    fresh = lab.open_account("alice2", 0)
    notes, ok, news = [], True, [fresh]
    if lock:
        try:
            probe.pay([{"payee": fresh.account, "amount": 10_000}])
            ok, _ = False, notes.append("S7: paid out inside the evidence period")
        except (Refused, Stall) as e:
            ok &= "evidence lock" in str(getattr(e, "why", e))
            notes.append("S7: payout inside the evidence period refused")
        lab.tick(max(0, alice.head["epoch"] + evidence_epochs(P) + 1 - lab.roster.current()))
    try:
        inflator.pay([{"payee": fresh.account, "amount": 10_000}], fee=balance(inflator) - 10_000 + fee_credit(inflator))
        ok, _ = False, notes.append("inflated fee accepted")
    except (Refused, Stall):
        notes.append("inflated fee refused")
    while balance(alice) > 0:
        if lock and alice.head["epoch"] + evidence_epochs(P) >= lab.roster.current():
            lab.tick(alice.head["epoch"] + evidence_epochs(P) + 1 - lab.roster.current())
        if lock and fresh.head["epoch"] + P.lifetime < lab.roster.current():
            fresh = lab.open_account(f"alice{len(news) + 2}", 0)
            news.append(fresh)
        amt = min(balance(alice), P.payment_cap)
        while amt + fee_for(P, [{"payee": fresh.account, "amount": amt}]) - \
                min(fee_credit(alice), fee_for(P, [{"payee": fresh.account, "amount": amt}])) > balance(alice):
            amt -= 1
        try:
            c = alice.pay([{"payee": fresh.account, "amount": amt}])
            fresh.pay([], [lab.credit(c, 0)])
            notes.append(f"paid out {amt / 1e6:.2f}")
        except (Refused, Stall, DoubleSpendCaught) as e:
            notes.append(f"payout refused ({getattr(e, 'why', e)})")
            ok = False
            break
    try:
        alice.pay([], fee=P.min_fee)
        ok, _ = False, notes.append("signed on an empty, expired account")
    except (Refused, Stall):
        notes.append("empty expired account refused")
    bob = lab.open_account("bob", 0)
    bob.head = dict(bob.head)
    late = lab.open_account("carl", 2_000_000)
    lab.tick(P.lifetime + P.closing_window + 1)
    try:
        late.pay([{"payee": bob.account, "amount": 1_000_000}])
        ok, _ = False, notes.append("paid past the closing window")
    except (Refused, Stall):
        notes.append("past the closing window refused")
    ok &= balance(alice) == 0 and sum(balance(f) for f in news) > 4_000_000
    print(f"[{'PASS' if ok else 'FAIL'}] past its lifetime an account pays out within W and then stops: "
          + "; ".join(notes))
    return ok

def lifetime_verifiers_check():

    P = Params(**PROFILE)
    P.lifetime = 2
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.tick(P.lifetime + 1)
    lab.set_behavior(signer_places(P, lab.roster, alice.head), "rotten")
    w = lab.wire(alice.account, 1_000_000)
    alice.pay([{"payee": bob.account, "amount": 1_000_000}], [w])
    err = getattr(alice, "accept_error", None)
    ok = err is not None and "lifetime" in err
    print(f"[{'PASS' if ok else 'FAIL'}] a head past its lifetime, certified by rotten signers, is refused "
          f"acceptance ({err})")
    return ok

def dated_before_burn(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    e = lab.roster.current()
    burn(lab.roster, signer_places(P, lab.roster, alice.head)[-few(P):], 0)
    try:
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}], epoch=e)
        return c.body["new_head"]["epoch"] == e, f"new head dated epoch {e}, before the burn's epoch {e + 1}"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"refused ({getattr(ex, 'why', ex)})"

def float_amount_framing(P):

    from ecash2.core import false_proof_signers, fold_binding, binding_digest
    lab = lab_for(P)
    if P.hidden_amounts:
        carol = lab.open_account("carol", 0)
        draft = carol.build([], [lab.wire(carol.account, 2_000_000)])
        body = copy.deepcopy(draft.body)
        body["folds"][0]["amount"] = float(body["folds"][0]["amount"])
        why = Proof.check(P, body, [body["folds"][0]["amount"]])
        if why is None:
            return True, "a hidden body with a float wire amount passed the proof check"
        return False, f"a float wire amount refused by the hidden checker ({why})"
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    f = lab.credit(c, 0)
    draft = bob.build([], [f])
    draft.body["folds"][0]["amount"] = float(draft.body["folds"][0]["amount"])
    fa = bob.approvals(f, fold_binding(P, bob.head, binding_digest(draft.body)))
    req = bob.build([], [fa])
    req.body["folds"][0]["amount"] = float(req.body["folds"][0]["amount"])
    try:
        cert = bob.collect(req)
    except (Refused, Stall) as e:
        return False, f"signing refused ({getattr(e, 'why', e)})"
    named = false_proof_signers(P, lab.roster, cert) or []
    return len(named) > 0, f"{len(named)} honest signers named burnable by a float amount"

def pay_across_epoch_check():

    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    orig = bob.approvals

    def slow(*a, **k):
        r = orig(*a, **k)
        lab.tick(1)
        return r
    bob.approvals = slow
    try:
        bob.pay([], [lab.credit(c, 0)])
        ok = getattr(bob, "accept_error", None) is None and balance(bob) >= 1_000_000 - P.min_fee
    except (Refused, Stall, DoubleSpendCaught) as e:
        print("   refused:", getattr(e, "why", e))
        ok = False
    print(f"[{'PASS' if ok else 'FAIL'}] a payment whose epoch turns while its approvals are gathered still goes through")
    return ok

def burn_repeat_check():
    P = Params(**PROFILE)
    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    seats = signer_places(P, lab.roster, alice.head)[:3]
    burn(lab.roster, seats, 0)
    e = lab.roster.current()
    burn(lab.roster, seats, 0)
    burn(lab.roster, seats, 0)
    ok = lab.roster.current() == e
    print(f"[{'PASS' if ok else 'FAIL'}] burning the same seats again leaves the epoch at {lab.roster.current()} (was {e})")
    return ok

def wire_epoch_check():
    P = Params(**PROFILE)
    lab = lab_for(P)
    alice = lab.open_account("alice", 0)
    ok = True
    for bad in (-1, lab.roster.current() + 5, 1.0, "0"):
        w = lab.wire(alice.account, 1_000_000)
        w = dict(w, wire=dict(w["wire"], epoch=bad))
        w["quorum"] = lab.sign_wire(w["wire"])
        try:
            alice.pay([], [w])
            ok = False
            print(f"   wire dated {bad!r} folded")
        except (Refused, Stall, DoubleSpendCaught):
            pass
    w = lab.wire(alice.account, 1_000_000)
    w["quorum"] = lab.sign_wire(w["wire"])
    try:
        alice.pay([], [w])
    except (Refused, Stall, DoubleSpendCaught) as e:
        ok = False
        print(f"   control wire refused ({getattr(e, 'why', e)})")
    print(f"[{'PASS' if ok else 'FAIL'}] wires dated -1, in the future, 1.0 or \"0\" are refused; the same wire "
          f"re-signed with its true epoch folds")
    return ok

def verifier_collection_checks():

    from ecash2.core import acceptance_ok
    P = Params(**PROFILE)
    ok = True
    for bad, want in ((P.v - P.u, True), (P.v - P.u + 1, False)):
        lab = lab_for(P)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        lab.set_behavior(verifier_places(P, lab.roster, c.spent_head())[:bad], "garbage")
        try:
            bob.pay([], [lab.credit(c, 0)])
            folded = True
        except (Refused, Stall):
            folded = False
        lab.set_behavior(verifier_places(P, lab.roster, c.spent_head())[:bad], "honest")
        lab.set_behavior(verifier_places(P, lab.roster, alice.head)[:bad], "garbage")
        alice.accept_error = None
        try:
            alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        except Refused as err:
            raise
        accepted = alice.accept_error is None
        print(f"   {bad} invalid verifiers: fold {'went through' if folded else 'held'}, "
              f"acceptance {'given' if accepted else 'held'}")
        ok &= folded == want and accepted == want
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    ver = verifier_places(P, lab.roster, c.spent_head())
    stranger = next(x for x in lab.roster.epochs[-1] if x not in ver)
    acc = dict(c.accept)
    for x in ver[:P.v - P.u + 1]:
        acc.pop(x, None)
    acc[stranger] = lab.net.checkers[stranger].sk.sign(__import__("ecash2.core", fromlist=["accept_msg"]).accept_msg(c.digest())).signature.hex()
    c.accept = acc
    ok &= acceptance_ok(P, lab.roster, c) is not None

    from ecash2.core import check_fold
    for beh in ("refuse", "nosig", "mislabel"):
        lab = lab_for(P)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        ver = verifier_places(P, lab.roster, c.spent_head())
        lab.set_behavior(ver[:P.v - P.u], beh)
        try:
            cr0 = bob.claimed(lab.credit(c, 0))
            f = bob.approvals(cr0, bob.bind([], [cr0]))
            labels = [a["seat"] for a in f["approvals"]]
            good = all(x in ver for x in labels) and len(labels) >= P.u
            bob.pay([], [f], ready=True)
            went = True
        except (Refused, Stall, DoubleSpendCaught) as e:
            went, good = False, False
            print(f"   {beh}: refused ({getattr(e, 'why', e)})")
        ok &= went and good
        print(f"   two verifiers '{beh}': fold went through: {went}; approvals labelled by the seats asked: {good}")

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    ver = verifier_places(P, lab.roster, alice.head)
    for x in ver[:P.v - P.u + 1]:
        orig = lab.net.checkers[x].accept

        def ev_accept(cert, _x=x, **_kw):
            raise Refused("test refusal with evidence", evidence=("test-evidence", _x))
        lab.net.checkers[x].accept = ev_accept
    alice.accept_error = None
    try:
        alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    except Refused as err:
        raise
    kept = len({e[1] for e in alice.evidence if isinstance(e, tuple) and e and e[0] == "test-evidence"})

    held = alice.accept_error is not None
    ok &= kept == P.v - P.u + 1 and held
    print(f"   evidence from {kept} refusing verifiers kept by the collector; acceptance held: {held}")

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    for x in verifier_places(P, lab.roster, c.spent_head())[:P.v - P.u + 1]:
        def ev_approve(fold, consumer, ch, _x=x):
            raise Refused("test refusal with evidence", evidence=("fold-evidence", _x))
        lab.net.checkers[x].approve = ev_approve
    try:
        bob.pay([], [lab.credit(c, 0)])
        fheld = False
    except (Refused, Stall, DoubleSpendCaught) as e:
        fheld = getattr(e, "evidence", None) is not None
    fkept = sum(1 for e in bob.evidence if isinstance(e, tuple) and e and e[0] == "fold-evidence")
    ok &= fkept == P.v - P.u + 1 and fheld
    print(f"   evidence from {fkept} refusing fold verifiers kept and attached: {fheld}")
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    ver = verifier_places(P, lab.roster, c.spent_head())
    raised, reached = False, True

    cr = bob.claimed(lab.credit(c, 0))
    d = binding_digest(bob.build([], [cr]).body)
    real = bob.approvals(cr, fold_binding(P, bob.head, d))
    for junk in ([{"seat": ver[0]}], None, [{"seat": ver[0], "sig": None}], "x", [["s"]]):
        try:
            why = check_fold(P, lab.roster, dict(real, approvals=junk), bob.account, bob.head, d)[0]
            reached &= isinstance(why, str) and "verifier approvals" in why
        except Exception as e:
            raised = True
            print(f"   check_fold raised {type(e).__name__} on {junk!r}")
    for junk in ({"signers": 5, "agg": "00"}, ["x"], {"signers": ["s"], "agg": 7},
                 dict(real["consume"], agg="zz"), dict(real["consume"], signers=[1, 2])):
        try:
            why = check_fold(P, lab.roster, dict(real, consume=junk), bob.account, bob.head, d)[0]
            reached &= isinstance(why, str)
        except Exception as e:
            raised = True
            print(f"   check_fold raised {type(e).__name__} on consume {junk!r}")
    from ecash2.core import acceptance_ok as _aok
    for junk in (["x"], "x", 5):
        c2 = deser(ser(c))
        c2.accept = junk
        try:
            reached &= isinstance(_aok(P, lab.roster, c2), str)
        except Exception as e:
            raised = True
            print(f"   acceptance_ok raised {type(e).__name__} on accept {junk!r}")
    good_fold = check_fold(P, lab.roster, real, bob.account, bob.head, d)[0] is None
    ok &= not raised and reached and good_fold
    print(f"   malformed approvals, consumption quorums and acceptances refused at their own checks: {reached}; "
          f"the untouched fold still passes: {good_fold}")
    print(f"[{'PASS' if ok else 'FAIL'}] collectors count valid approvals only: two invalid pass, three hold; "
          f"a stranger's acceptance counts for nothing; two refusals pass; malformed and mislabelled replies raise "
          f"nothing and count for nothing")
    return ok

def dated_before_burn_verifiers(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.set_behavior(signer_places(P, lab.roster, alice.head), "rotten")
    e = lab.roster.current()
    others = [x for x in lab.roster.epochs[-1] if x not in signer_places(P, lab.roster, alice.head) and
              x not in verifier_places(P, lab.roster, alice.head)][:3]
    burn(lab.roster, others, 0)
    alice.accept_error = None
    try:
        alice.pay([{"payee": bob.account, "amount": 1_000_000}], epoch=e)
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"not certified ({getattr(ex, 'why', ex)})"
    acc = alice.accept_error is None
    return acc, (f"head dated {e} before the burn certified by rotten signers and accepted by honest verifiers" if acc
                 else f"certified by rotten signers, then refused by honest verifiers ({alice.accept_error})")

def credit_squatting(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    mallory = lab.open_account("mallory", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    f = lab.credit(c, 0)
    junk = H("junk-binding", os.urandom(8))
    if P.hidden_amounts:
        f = bob.claimed(f)
    f_m = mallory.authorize(f, junk)
    took = 0
    for s in signer_places(P, lab.roster, c.spent_head()):
        try:
            lab.net.checkers[s].consume(f_m, bob.account, junk,
                                        lab.roster.current() if KEY_ROTATION else None,

                                        es=lab.roster.current() if getattr(P, "sign_epoch", False) else None)
            took += 1
        except (Refused, Silent):
            pass
    try:
        bob.pay([], [lab.credit(c, 0)])
        return False, f"the stranger's request was taken by {took} signers; bob's own fold went through"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return True, f"the stranger reserved bob's credit at {took} signers; bob's fold refused ({getattr(ex, 'why', ex)})"

def credit_from_unrecorded_wire(P):

    lab = lab_for(P)
    carol, bob = lab.open_account("carol", 0), lab.open_account("bob", 0)
    w = lab.wire(carol.account, 2_000_000)
    outs = [{"payee": bob.account, "amount": 1_000_000}]
    binding = carol.bind(outs, [w], epoch=lab.roster.current())
    fw = carol.approvals(w, binding)
    cert = carol.collect(carol.build(outs, [fw], epoch=lab.roster.current()))
    try:
        bob.pay([], [lab.credit(cert, 0)])
        return True, "the credit of a transition whose wire was never recorded folded at bob"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"refused ({getattr(ex, 'why', ex)})"

def zero_value_outputs(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    try:
        if P.hidden_amounts:
            outs = [{"payee": bob.account, "amount": 0}]
            if hidden.PROFILES[P.profile].bands:
                outs.append({"payee": bob.account, "amount": 1})

            c = alice.collect(hidden_cheat(alice, outs, zero_out=True))
            if getattr(P, "signer_no_proof", False):
                try:
                    alice.acceptance(c)
                except (Refused, Silent) as e:
                    return False, ("signers certified it (they do not check the proof); refused at acceptance: "
                                   f"{getattr(e, 'why', e)}")
                return True, "a payment of one zero-value output certified and accepted by the checkers"
            alice.advance(c)
            return True, "a payment of one zero-value output certified"
        c = alice.pay([{"payee": bob.account, "amount": 0}])
        if getattr(P, "signer_no_proof", False):
            why = acceptance_ok(P, lab.roster, c)
            if why is not None:
                return False, f"signers certified it (they do not check the proof); the checkers refused it ({why})"
            return True, "a payment of one zero-value output certified and accepted by the checkers"
        return True, "a payment of one zero-value output certified"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"refused ({getattr(ex, 'why', ex)})"

def stranger_spend(P):

    lab = lab_for(P)
    alice, mallory = lab.open_account("alice", 5_000_000), lab.open_account("mallory", 0)
    alice.pay([{"payee": mallory.account, "amount": 1_000}])
    thief = lab.open_account("thief", 0)
    to = thief.account
    thief.head, thief.last, thief.account = dict(alice.head), alice.last, alice.account
    if P.hidden_amounts:
        thief.bal_open, thief.fc_open = alice.bal_open, alice.fc_open

    try:
        thief.pay([{"payee": to, "amount": 2_000_000}])
        return True, "a stranger moved 2,000,000 out of alice's account through honest checkers"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"refused ({getattr(ex, 'why', ex)})"

def value_at_risk_understated(P):

    if P.hidden_amounts:
        return value_at_risk_hidden(P)
    lab = Lab(P, seats=300, seed=4)
    alice, bob = lab.open_account("alice", 1_000_000), lab.open_account("bob", 0)
    stake, full = 60_000, alice.head["balance"] + alice.head.get("fee_credit", 0)
    if lab.checkers[0].exposure(full) > stake:
        stake = int(1.35 * lab.checkers[0].exposure(full))
    for c in lab.checkers:
        c.open.clear()
        lab.roster.stake[c.seat] = stake
    paid, exact = 0, True
    for _ in range(10):
        head = dict(alice.head)
        try:
            c = alice.pay([{"payee": bob.account, "amount": 10_000}])
            paid += 1
            mine = H("claim", head["account"], head["index"])
            want = head["balance"] + head["fee_credit"] if P.fixes["full_value_at_risk"] else 10_000
            exact &= all(lab.net.checkers[s].open[mine][0] == want for s in valid_signers(P, lab.roster, c))
        except (Refused, Stall) as e:
            break
    if not exact:
        return True, "a signer reserved other than the value its signature put at risk"
    if paid == 0:
        return True, "no payment fitted the stake: the reservation was never checked"
    return paid > 2, (f"{paid} payments of $0.01 from a $1 balance certified inside one window; each signer "
                      f"reserved exactly the value at risk")

def value_at_risk_hidden(P):

    prof = hidden.PROFILES[P.profile]

    cap = min((b[1] for b in prof.bands if b[0] <= 10_000 <= b[1]), default=prof.cap)
    lab = Lab(P, seats=300, seed=4)
    alice, bob = lab.open_account("alice", 3_000_000), lab.open_account("bob", 0)
    for c in lab.checkers:
        c.open.clear()
        lab.roster.stake[c.seat] = 5 * cap // 2
    paid = 0
    for _ in range(3):
        head = dict(alice.head)
        try:
            c = alice.pay([{"payee": bob.account, "amount": 10_000}])
        except (Refused, Stall):
            break
        paid += 1
        mine = H("claim", head["account"], head["index"])
        low = [s for s in valid_signers(P, lab.roster, c) if lab.net.checkers[s].open[mine][0] < cap]
        if low:
            return True, f"{len(low)} signers reserved less than the cap, the most this transition can move"
    if paid < 2:
        return True, f"only {paid} payments certified with stakes of 2.5 caps: the reservation was not exercised"
    return False, (f"{paid} payments certified; each signer reserved the cap ({cap / 1e6:.0f} dollars), the most a "
                   f"hidden transition can move")

def burned_credit_folded(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.set_behavior(signer_places(P, lab.roster, alice.head), "rotten")
    e = lab.roster.current()
    others = [x for x in lab.roster.epochs[-1] if x not in signer_places(P, lab.roster, alice.head) and
              x not in verifier_places(P, lab.roster, alice.head)][:3]
    burn(lab.roster, others, 0)
    alice.accept_error = None
    try:
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}], epoch=e)
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"not certified ({getattr(ex, 'why', ex)})"
    if alice.accept_error is None:
        return False, "setup: the pre-burn transition was accepted"
    try:
        bob.pay([], [lab.credit(c, 0)])
        return True, "the credit of a pre-burn head folded at bob after its acceptance was refused"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"the credit refused ({getattr(ex, 'why', ex)})"

def forwarded_credit_expires(P):

    lab = lab_for(P)
    alice, bob, carol = (lab.open_account(x, f) for x, f in (("alice", 5_000_000), ("bob", 0), ("carol", 0)))
    c = alice.pay([{"payee": bob.account, "amount": 2_000_000}])
    lab.tick(1 if KEY_ROTATION else P.fold_window)
    c2 = bob.pay([{"payee": carol.account, "amount": 1_000_000}], [lab.credit(c, 0)])
    if getattr(bob, "accept_error", None):
        return False, f"setup: bob's payment not accepted ({bob.accept_error})"
    lab.tick(1)
    try:
        carol.pay([], [lab.credit(c2, 0)])
        return False, "carol folded bob's credit inside its own deadline"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return True, f"carol's fold of an accepted, in-deadline credit refused ({getattr(ex, 'why', ex)})"

def stranded_credit(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    outs = [{"payee": alice.account, "amount": 10_000}]
    stale_body = bob.build(outs, [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(stale_body)))
    try:
        rel = bob.abandon(stale_body)
    except Stall:
        rel = None
    f = dict(cr, releases=[rel] if rel else [])
    try:
        bob.pay([], [f])
        return False, "the stale transition was abandoned and the credit folded into a new transition"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return True, f"the credit stays bound to a transition that never happened ({getattr(ex, 'why', ex)})"

def release_elsewhere(P):

    from ecash2.core import abandon_msg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    t1 = bob.pay([], [lab.credit(c, 0)])
    b1 = fold_binding(P, t1.body["old_head"], binding_digest(t1.body))
    ver = verifier_places(P, lab.roster, t1.body["old_head"])
    rel = {"body": t1.body, "sigs": {x: lab.net.checkers[x].sk.sign(abandon_msg(b1)).signature.hex() for x in ver}}
    before = balance(bob)
    try:
        bob.pay([], [dict(lab.credit(c, 0), releases=[rel])])
        if not getattr(bob, "accept_error", None) and balance(bob) > before:
            return True, f"one credit folded twice and accepted: bob's balance went from {before} to {balance(bob)}"
        return False, f"the second fold was made but not accepted ({getattr(bob, 'accept_error', None)})"
    except (Refused, Stall, DoubleSpendCaught) as ex:
        return False, f"the second fold at another head refused ({getattr(ex, 'why', ex)})"

def aplaces(P, roster, head):

    return signer_places(P, roster, head) if P.fixes["abandon_by_signers"] else verifier_places(P, roster, head)

def aneed(P):
    return P.n if P.fixes["abandon_by_signers"] else P.u

def head_never_released_check():

    P = Params(**PROFILE)
    from ecash2.core import conflict_signers
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 3_000_000)
    stale = bob.collect(bob.build([{"payee": alice.account, "amount": 10_000}], []))
    try:
        rel = bob.abandon(stale.body, force=True)
    except Stall:
        print("[PASS] a signed transition cannot even be abandoned: its signers refuse (v2.1)")
        return True
    req = bob.build([{"payee": alice.account, "amount": 20_000}], [])
    req.releases = [rel]
    try:
        bob.collect(req)
        held = False
    except (Refused, Stall, DoubleSpendCaught):
        held = True
    ok = held
    print(f"[{'PASS' if ok else 'FAIL'}] an abandoned, signed transition keeps its head: a new body is refused: {held}")
    return ok

def accept_order_check():

    P = Params(**PROFILE)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 3_000_000)
    lab.set_behavior(signer_places(P, lab.roster, bob.head), "rotten")
    a = bob.collect(bob.build([{"payee": alice.account, "amount": 10_000}], []))
    b = bob.collect(bob.build([{"payee": alice.account, "amount": 20_000}], []))
    bob.acceptance(a)
    try:
        bob.acceptance(b)
        refused = False
    except (Refused, Silent, Stall):
        refused = True
    bb = fold_binding(P, b.body["old_head"], binding_digest(b.body))
    clean = all(lab.net.checkers[x].mem.lookup(H("fate", bb)) is None
                for x in verifier_places(P, lab.roster, b.body["old_head"]))
    try:
        bob.abandon(b.body, force=True)
        abandoned = True
    except Stall:
        abandoned = False
    ok = refused and clean and abandoned
    print(f"[{'PASS' if ok else 'FAIL'}] acceptance of a second body refused: {refused}; no verifier recorded a fate "
          f"for it: {clean}; that body can still be abandoned (by its signers under R1): {abandoned}")
    return ok

def release_durable_check():

    P = Params(**PROFILE)
    from ecash2.core import Memory
    d = tempfile.mkdtemp()
    lab = Lab(P, seats=300, seed=7, memdir=d)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    stale = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(stale)))
    rel = bob.abandon(stale)
    bob.pay([], [dict(cr, releases=[rel])])
    nul = credit_nullifier(c, 0, P)
    s0 = signer_places(P, lab.roster, c.spent_head())[0]
    chk = lab.net.checkers[s0]
    path = chk.mem.path if hasattr(chk.mem, "path") else None
    chk.mem.close()
    m2 = Memory(path)
    row = m2.lookup(H("gen", H("cnul", nul), 1))
    durable = row is not None and b"release" in (row[3] if isinstance(row[3], bytes) else str(row[3]).encode())
    m2.close()

    lab2 = lab_for(P)
    al, bo = lab2.open_account("alice", 5_000_000), lab2.open_account("bob", 0)
    c2 = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    others = [x for x in lab2.roster.epochs[-1] if x not in signer_places(P, lab2.roster, c2.spent_head()) and
              x not in verifier_places(P, lab2.roster, c2.spent_head()) and
              x not in signer_places(P, lab2.roster, bo.head) and x not in verifier_places(P, lab2.roster, bo.head)][:3]
    burn(lab2.roster, others, 0)
    try:
        bo.pay([], [lab2.credit(c2, 0)])
        folds = True
    except (Refused, Stall, DoubleSpendCaught) as e:
        folds = False
        print(f"   accepted credit refused after an unrelated burn: {getattr(e, 'why', e)}")
    ok = durable and folds
    print(f"[{'PASS' if ok else 'FAIL'}] a release survives a restart of the store: {durable}; an accepted credit "
          f"folds after an unrelated burn: {folds}")
    return ok

def abandonment_safety_check():

    P = Params(**PROFILE)
    from ecash2.core import abandonment_ok, abandon_msg, consume_conflict_signers, check_fold
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    mallory = lab.open_account("mallory", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    head = dict(bob.head)
    cert = bob.pay([], [lab.credit(c, 0)])
    b = fold_binding(P, head, binding_digest(cert.body))
    try:
        bob.abandon(cert.body, force=True)
        refused = False
    except Stall:
        refused = True
    ver = aplaces(P, lab.roster, head)
    few = {s: lab.net.checkers[s].sk.sign(abandon_msg(b)).signature.hex() for s in ver[:aneed(P) - 1]}
    weak = abandonment_ok(P, lab.roster, {"body": cert.body, "sigs": few}, bob.account, b) is not None

    ver2 = aplaces(P, lab.roster, bob.head)
    other = {s: lab.net.checkers[s].sk.sign(abandon_msg(b)).signature.hex() for s in ver2}
    swapped = abandonment_ok(P, lab.roster, {"body": cert.body, "sigs": other}, bob.account, b) is not None
    try:
        twice = bob.pay([], [dict(lab.credit(c, 0), releases=[{"body": cert.body, "sigs": other}])])
        no_double = False
    except (Refused, Stall, DoubleSpendCaught):
        no_double = True

    pend = bob.build([{"payee": alice.account, "amount": 1_000}], []).body
    pb = fold_binding(P, pend["old_head"], binding_digest(pend))
    owner = {"vk": mallory.owner.verify_key.encode().hex(),
             "sig": mallory.owner.sign(abandon_msg(pb)).signature.hex()}
    took = 0
    for s in aplaces(P, lab.roster, pend["old_head"]):
        try:
            lab.net.checkers[s].abandon(pend, owner)
            took += 1
        except (Refused, Silent):
            pass
    no_block = took == 0

    lab2 = lab_for(P)
    al, bo = lab2.open_account("alice", 5_000_000), lab2.open_account("bob", 0)
    c2 = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    cr = bo.claimed(lab2.credit(c2, 0))
    stale = bo.build([{"payee": al.account, "amount": 10_000}], [cr]).body
    fa = bo.approvals(cr, fold_binding(P, bo.head, binding_digest(stale)))
    rel = bo.abandon(stale)
    new = bo.pay([], [dict(cr, releases=[rel])])
    qb = new.folds[0]["consume"]
    named = consume_conflict_signers(P, lab2.roster, c2, 0, fa["consume"], qb) or []
    excused = consume_conflict_signers(P, lab2.roster, c2, 0, fa["consume"], qb,
                                       defense=[{"rel": rel, "body": new.body}]) is None
    junk_def = consume_conflict_signers(P, lab2.roster, c2, 0, fa["consume"], qb,
                                        defense=[{"body": "zz"}, {"body": new.body, "sigs": {}}]) or []
    evidence_ok = len(named) >= 2 * P.n - P.m and excused and junk_def == named
    if P.release_carried:

        evidence_ok = isinstance(qb.get("rel"), list) and bool(qb["rel"]) and named == [] and excused and \
            junk_def == []

    raised = False
    for junk in ([{"body": "zz"}], [{"body": {"x": 1}, "sigs": 5}], "x", [None]):
        try:
            lab2.net.checkers[signer_places(P, lab2.roster, c2.spent_head())[0]]._released(junk, bo.account, b"x" * 32,
                                                                                         "nul")
        except Exception as e:
            raised = True
            print(f"   malformed release raised {type(e).__name__}")

    from ecash2.core import fate_conflict_signers
    from ecash2.core import valid_signers
    vb = sorted(valid_signers(P, lab.roster, cert)) if P.fixes["abandon_by_signers"] else verifier_places(P, lab.roster, head)
    both = vb[:2 * P.n - P.m] if P.fixes["abandon_by_signers"] else vb[:2 * P.u - P.v]
    forged = {"body": cert.body, "sigs": {x: lab.net.checkers[x].sk.sign(abandon_msg(b)).signature.hex() for x in both}}
    fate_named = fate_conflict_signers(P, lab.roster, cert, forged) == sorted(both)
    fate_clean = fate_conflict_signers(P, lab.roster, cert, {"body": cert.body, "sigs": {}}) == []
    ok = refused and weak and swapped and no_double and no_block and evidence_ok and not raised and fate_named \
        and fate_clean
    print(f"   a seat that both accepted and abandoned is named: {fate_named}; no one else: {fate_clean}")
    print(f"[{'PASS' if ok else 'FAIL'}] an accepted transition cannot be abandoned: {refused}; {aneed(P) - 1} abandonments "
          f"release nothing: {weak}; a certificate from another head releases nothing and the second fold is refused: "
          f"{swapped and no_double}; a stranger's abandonment taken by {took} verifiers; evidence named {len(named)}, "
          f"excused only by the true release: {evidence_ok}; malformed releases raise nothing: {not raised}")
    return ok

def reservation_race(P):

    import threading
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    small = bob.sign_owner(bob.build([{"payee": alice.account, "amount": 10_000}], []))
    big_bind = bob.bind([{"payee": alice.account, "amount": 20_000}], [cr])
    big = bob.sign_owner(bob.build([{"payee": alice.account, "amount": 20_000}], [bob.approvals(cr, big_bind)]))
    s = signer_places(P, lab.roster, bob.head)[0]
    chk = lab.net.checkers[s]
    chk.open.clear()
    h = bob.head
    v_small = h["balance"] + h["fee_credit"]
    v_big = v_small + 1_000_000
    lab.roster.stake[s] = chk.exposure(v_small) * 1.01
    started, go = threading.Event(), threading.Event()

    def hook(amount):
        if amount == v_small:
            started.set()
            go.wait(1.5)
    chk.pre_claim = hook
    out = {}

    def run_small():
        try:
            out["small"] = chk.sign(small)
        except (Refused, Silent) as e:
            out["small"] = e

    def run_big():
        try:
            out["big"] = chk.sign(big)
        except (Refused, Silent) as e:
            out["big"] = e
    ta = threading.Thread(target=run_small)
    ta.start()
    started.wait(5)
    tb = threading.Thread(target=run_big)
    tb.start()
    tb.join(0.8)
    go.set()
    ta.join(5)
    tb.join(5)
    chk.pre_claim = None
    if ta.is_alive() or tb.is_alive() or "small" not in out or "big" not in out:
        raise RuntimeError("reservation_race: a request did not finish")
    if not isinstance(out.get("big"), dict):
        mine = H("claim", h["account"], h["index"])
        if not isinstance(out.get("small"), dict) or chk.open.get(mine, (0,))[0] != v_small:
            raise RuntimeError(f"reservation_race: the smaller request was not signed and reserved ({out.get('small')})")
    if isinstance(out.get("big"), dict):
        return True, (f"the larger request (value {v_big}) was signed against the smaller reservation "
                      f"(value {v_small}); the stake covers only the smaller")
    return False, f"the larger request refused ({getattr(out.get('big'), 'why', out.get('big'))})"

def reservation_race_hidden(P):

    import threading
    prof = hidden.PROFILES[P.profile]

    cap = min((b[1] for b in prof.bands if b[0] <= 10_000 <= b[1]), default=prof.cap)
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    small = bob.sign_owner(bob.build([{"payee": alice.account, "amount": 10_000}], []))
    big_bind = bob.bind([{"payee": alice.account, "amount": 20_000}], [cr])
    big = bob.sign_owner(bob.build([{"payee": alice.account, "amount": 20_000}], [bob.approvals(cr, big_bind)]))
    s = signer_places(P, lab.roster, bob.head)[0]
    chk = lab.net.checkers[s]
    chk.open.clear()
    h = bob.head
    mine = H("claim", h["account"], h["index"])
    lab.roster.stake[s] = chk.exposure(cap) * 1.01
    started, go, calls = threading.Event(), threading.Event(), []

    def hook(amount):
        calls.append(amount)
        if len(calls) == 1:
            started.set()
            go.wait(1.5)
    chk.pre_claim = hook
    out = {}

    def run_one(key, req):
        try:
            out[key] = chk.sign(req)
        except (Refused, Silent) as e:
            out[key] = e
    ta = threading.Thread(target=run_one, args=("small", small))
    ta.start()
    started.wait(30)
    tb = threading.Thread(target=run_one, args=("big", big))
    tb.start()
    tb.join(0.8)
    go.set()
    ta.join(120)
    tb.join(120)
    chk.pre_claim = None
    if ta.is_alive() or tb.is_alive() or "small" not in out or "big" not in out:
        raise RuntimeError("reservation_race_hidden: a request did not finish")
    signed = [k for k in ("small", "big") if isinstance(out[k], dict)]
    held = chk.open.get(mine, (0,))[0]
    if not signed:
        wrong(f"neither request signed ({out['small']}; {out['big']})")
    if len(signed) == 2:
        return True, "both requests for one head were signed"
    if held < cap:
        return True, f"the {signed[0]} request was signed while this seat held {held} for the head, under the cap {cap}"
    loser = "big" if signed == ["small"] else "small"
    return False, (f"the {signed[0]} request signed, the {loser} refused "
                   f"({getattr(out[loser], 'why', out[loser])}); this seat holds the cap ({cap / 1e6:.0f} dollars) "
                   f"for the head, every hidden reservation is the cap")

def bogus_skip_answer(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    s = signer_places(P, lab.roster, alice.head)[0]
    lab.net.checkers[s].behavior = "lie_skip"
    try:
        alice.pay([{"payee": bob.account, "amount": 10_000}])
        return False, "the payment was signed; the made-up answer was treated as silence"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"one lying place stopped the honest signers ({getattr(e, 'why', e)})"

def abandoned_draft_head_spent(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(b0)))
    rel = bob.abandon(b0)
    b1 = bob.pay([{"payee": alice.account, "amount": 20_000}])
    if getattr(bob, "accept_error", None):
        raise RuntimeError(f"setup: B1 not accepted ({bob.accept_error})")
    before = balance(bob)
    try:
        bob.pay([], [dict(cr, releases=[rel], spent_by=b1)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"the credit is stranded ({getattr(e, 'why', e)})"
    if getattr(bob, "accept_error", None):
        return True, f"the fold was signed but not accepted ({bob.accept_error})"
    return False, f"the credit folded at bob's next head: balance {before} to {balance(bob)}, accepted"

def release_elsewhere_13(P):

    from ecash2.core import abandon_msg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    ver = verifier_places(P, lab.roster, bob.head)
    rotten, h12, h34 = ver[:2 * P.u - P.v], ver[2 * P.u - P.v:P.u], ver[P.u:]
    lab.set_behavior(rotten, "rotten")
    bind1 = bob.bind([], [cr])
    t1 = bob.collect(bob.build([], [bob.approvals(cr, bind1)]))
    bob.advance(t1)
    bob.acceptance(t1, avoid=h34)
    b1 = fold_binding(P, t1.body["old_head"], binding_digest(t1.body))
    owner = bob.owner_sign(abandon_msg(b1))
    sigs = {x: lab.net.checkers[x].sk.sign(abandon_msg(b1)).signature.hex() for x in rotten}
    for x in h34:
        try:
            sigs[x] = lab.net.checkers[x].abandon(t1.body, owner)["sig"]
        except (Refused, Silent):
            pass
    rel = {"body": t1.body, "sigs": sigs}
    lab.set_behavior(rotten, "honest")
    before = balance(bob)
    for extra in ({}, {"spent_by": t1}):
        try:
            bob.pay([], [dict(lab.credit(c, 0), releases=[rel], **extra)])
        except (Refused, Stall, DoubleSpendCaught):
            continue
        if not getattr(bob, "accept_error", None) and balance(bob) > before:
            return True, f"one credit folded twice and accepted: bob's balance went from {before} to {balance(bob)}"
    return False, f"the second fold at another head refused ({len(sigs)} abandonments gathered)"

def defense_other_head(P):

    from ecash2.core import consume_msg, consume_conflict_signers, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    fa = bob.approvals(cr, fold_binding(P, bob.head, bdg(b0)))
    rel = bob.abandon(b0)
    t1 = bob.pay([], [dict(cr, releases=[rel])])
    b2 = bob.build([], [cr]).body
    bind2 = fold_binding(P, bob.head, bdg(b2))
    nul = credit_nullifier(c, 0, P)
    places = signer_places(P, lab.roster, c.spent_head())[:P.n]
    agg, ke = rot_quorum(lab, places, nul, bob.account, bind2)
    qb = {"signers": places, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind2.hex(), **ke}
    from ecash2.core import consume_burn
    r = consume_burn(P, lab.roster, lab.net, c, 0, fa["consume"], qb,
                     defense=[rel, {"rel": rel, "body": b2}, {"rel": rel, "body": b2, "spent_by": t1}])
    excused = r["excused"] or not (r["burned"] > 0 and r["named"])
    return excused, ("the abandonment of B0 excused a third quorum, for another head" if excused else
                     "the third quorum, for another head, is named for burning")

def lawful_release_burned(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    stale = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    fa = bob.approvals(cr, fold_binding(P, bob.head, bdg(stale)))
    rel = bob.abandon(stale)
    new = bob.pay([], [dict(cr, releases=[rel])])
    r = consume_burn(P, lab.roster, lab.net, c, 0, fa["consume"], new.folds[0]["consume"], defense=None)
    if r["excused"]:
        return False, f"{len(r['named'])} seats named and excused by the releases in their own stores"
    return True, f"{len(r['named'])} honest seats burned after a lawful release"

def v19_checks():

    from ecash2.core import Memory, Checker, abandonment_ok, abandon_msg, consume_conflict_signers, acceptance_ok
    P = Params(**PROFILE)
    ok_all = True

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 3_000_000)
    lab.set_behavior(signer_places(P, lab.roster, bob.head), "rotten")
    a = bob.collect(bob.build([{"payee": alice.account, "amount": 10_000}], []))
    b = bob.collect(bob.build([{"payee": alice.account, "amount": 20_000}], []))
    rel_a = bob.abandon(a.body, force=True)
    named = conflict_signers(P, lab.roster, a, b, defense=[rel_a]) or []
    v = lab.net.checkers[verifier_places(P, lab.roster, bob.head)[0]]
    v._claim_head(a)
    try:
        v._claim_head(b)
        vheld = False
    except Refused:
        vheld = True
    ok = len(named) >= 2 * P.n - P.m and vheld
    ok_all &= ok
    print(f"[{'PASS' if ok else 'FAIL'}] two certificates for one head name {len(named)} signers whatever the defense; "
          f"a verifier's head claim holds after an abandonment: {vheld}")

    try:
        bob.abandon(b.body)
        guard = False
    except Refused:
        guard = True
    ok_all &= guard
    print(f"[{'PASS' if guard else 'FAIL'}] a wallet will not abandon a transition it sent to signers: {guard}")

    d = tempfile.mkdtemp()
    lab = Lab(P, seats=300, seed=7, memdir=d)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    stale = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(stale)))
    rel = bob.abandon(stale)
    bob.pay([], [dict(cr, releases=[rel])])
    nul = credit_nullifier(c, 0, P)
    s0 = signer_places(P, lab.roster, c.spent_head())[0]
    chk = lab.net.checkers[s0]
    path = chk.mem.path
    chk.mem.close()
    chk.mem = Memory(path)
    defs = chk.defenses(nul)
    third = bob.build([{"payee": alice.account, "amount": 5_000}], [cr]).body
    b3 = fold_binding(P, bob.head, binding_digest(third))
    try:
        chk.consume(bob.authorize(cr, b3), bob.account, b3)
        gen_held = False
    except Refused:
        gen_held = True
    ok = len(defs) == 1 and defs[0]["rel"]["body"] == stale and gen_held
    ok_all &= ok
    print(f"[{'PASS' if ok else 'FAIL'}] after a restart the checker presents its release ({len(defs)}) and refuses a "
          f"third binding: {gen_held}")

    lab2 = lab_for(P)
    al, bo = lab2.open_account("alice", 5_000_000), lab2.open_account("bob", 0)
    c2 = al.pay([{"payee": bo.account, "amount": 1_000_000}])
    others = [x for x in lab2.roster.epochs[-1] if x not in signer_places(P, lab2.roster, c2.spent_head()) and
              x not in verifier_places(P, lab2.roster, c2.spent_head()) and
              x not in signer_places(P, lab2.roster, bo.head) and x not in verifier_places(P, lab2.roster, bo.head)][:3]
    burn(lab2.roster, others, 0)
    bo.accept_error = None
    try:
        t = bo.pay([], [lab2.credit(c2, 0)])
        acc = bo.accept_error is None and acceptance_ok(P, lab2.roster, t) is None
    except (Refused, Stall, DoubleSpendCaught):
        acc = False
    ok_all &= acc
    print(f"[{'PASS' if acc else 'FAIL'}] after an unrelated burn the credit folds and the fold is accepted: {acc}")

    al2, bo2 = lab2.open_account("alice2", 5_000_000), lab2.open_account("bob2", 0)
    c3 = al2.pay([{"payee": bo2.account, "amount": 1_000_000}])
    cr3 = bo2.claimed(lab2.credit(c3, 0))
    st = bo2.build([{"payee": al2.account, "amount": 10_000}], [cr3]).body
    fa = bo2.approvals(cr3, fold_binding(P, bo2.head, binding_digest(st)))
    rl = bo2.abandon(st)
    nw = bo2.pay([], [dict(cr3, releases=[rl])])
    qb = nw.folds[0]["consume"]
    n0 = consume_conflict_signers(P, lab2.roster, c3, 0, fa["consume"], qb)
    n1 = consume_conflict_signers(P, lab2.roster, c3, 0, fa["consume"], qb, defense=None)
    n2 = consume_conflict_signers(P, lab2.roster, c3, 0, fa["consume"], qb,
                                  defense=[{"rel": rl, "body": nw.body}])
    ok = n0 is not None and n0 == n1 and n2 is None
    if P.release_carried:
        ok = n0 is None and n1 is None and n2 is None
    ok_all &= ok
    print(f"[{'PASS' if ok else 'FAIL'}] defense=None names {len(n1 or [])} as no defense does; the true release with "
          f"its fold answers the evidence: {n2 is None}")
    return ok_all

def release_chain_stranded(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(b0)))
    rel0 = bob.abandon(b0)
    c0 = bob.pay([{"payee": alice.account, "amount": 20_000}])
    b1 = bob.build([{"payee": alice.account, "amount": 10_000}], [dict(cr, releases=[rel0], spent_by=c0)]).body
    bob.approvals(dict(cr, releases=[rel0], spent_by=c0, release_body=b1),
                  fold_binding(P, bob.head, binding_digest(b1)))
    rel1 = bob.abandon(b1)
    c1 = bob.pay([{"payee": alice.account, "amount": 30_000}])
    if getattr(bob, "accept_error", None):
        raise RuntimeError(f"setup: C1 not accepted ({bob.accept_error})")
    before = balance(bob)
    try:
        bob.pay([], [dict(cr, releases=[rel0, rel1], spent_by=[c0, c1])])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"the credit is stranded after two recoveries ({getattr(e, 'why', e)})"
    if getattr(bob, "accept_error", None):
        return True, f"the fold was signed but not accepted ({bob.accept_error})"
    return False, f"the credit folded after two recoveries: balance {before} to {balance(bob)}, accepted"

def chain_framing(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    q0 = bob.approvals(cr, fold_binding(P, bob.head, bdg(b0)))["consume"]
    rel0 = bob.abandon(b0)
    b1 = bob.build([{"payee": alice.account, "amount": 20_000}], [dict(cr, releases=[rel0])]).body
    bob.approvals(dict(cr, releases=[rel0], release_body=b1), fold_binding(P, bob.head, bdg(b1)))
    rel1 = bob.abandon(b1)
    t2 = bob.pay([], [dict(cr, releases=[rel0, rel1])])
    if getattr(bob, "accept_error", None):
        raise RuntimeError(f"setup: B2 not accepted ({bob.accept_error})")
    r = consume_burn(P, lab.roster, lab.net, c, 0, q0, t2.folds[0]["consume"], defense=None)
    if r["excused"]:
        return False, f"{len(r['named'])} named seats excused by the chain of releases in their stores"
    return True, f"{len(r['named'])} honest seats burned (stake {r['burned']}) after two lawful releases"

def unavailable_defender(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    lab.set_behavior(signer_places(P, lab.roster, c.spent_head()), "silent")
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, nw.folds[0]["consume"])
    lab.set_behavior(signer_places(P, lab.roster, c.spent_head()), "honest")
    if r["burned"]:
        return True, f"{len(r['named'])} honest seats burned (stake {r['burned']}) while every holder of the release was silent"
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, nw.folds[0]["consume"])
    if not r2["excused"]:
        return True, f"the holders answered within the period and were still burned (stake {r2['burned']})"
    return False, f"burn deferred while {len(r.get('missing', []))} seats could not be asked; once they answer: excused"

def forged_skip_body(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    s = signer_places(P, lab.roster, alice.head)[0]
    lab.net.checkers[s].behavior = "forge_skip"
    try:
        alice.pay([{"payee": bob.account, "amount": 10_000}])
        return False, "the payment was signed; the unauthorized body proved nothing"
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"one seat stopped the honest signers with a body it signed itself ({getattr(e, 'why', e)})"

def _forced(fn, *off):

    def g(P):
        for f in off:
            P.fixes[f] = False
        return fn(P)
    g.__name__ = fn.__name__
    return g

def one_seat_blocks_credit(P, behaviors=None):

    out = []

    for beh in (behaviors or ("block_consume", "refuse_consume", "none_consume")):
        lab = lab_for(P)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        lab.net.checkers[signer_places(P, lab.roster, c.spent_head())[0]].behavior = beh
        before = balance(bob)
        try:
            bob.pay([], [lab.credit(c, 0)])
            if getattr(bob, "accept_error", None) or balance(bob) <= before:
                out.append((True, f"{beh}: made but not accepted ({getattr(bob, 'accept_error', None)})"))
            else:
                out.append((False, f"{beh}: folded and accepted ({before} to {balance(bob)})"))
        except Exception as e:
            out.append((True, f"{beh}: blocked ({type(e).__name__}: {getattr(e, 'why', e)})"))
    return any(x for x, _ in out), "; ".join(d for _, d in out)

def timer_from_presenter(P):

    from ecash2.core import consume_msg, consume_burn, binding_digest as bdg

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    lab.set_behavior(signer_places(P, lab.roster, c.spent_head()), "silent")
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, nw.folds[0]["consume"],
                     first_seen=lab.roster.current() - P.defense_period - 5)
    past = r["burned"] > 0

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    t1 = bob.pay([], [cr])
    b2 = bob.build([], [cr]).body
    bind2 = fold_binding(P, bob.head, bdg(b2))
    nul = credit_nullifier(c, 0, P)
    places = signer_places(P, lab.roster, c.spent_head())[:P.n]
    agg, ke = rot_quorum(lab, places, nul, bob.account, bind2)
    qb = {"signers": places, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind2.hex(), **ke}
    qa = t1.folds[0]["consume"]
    lab.net.checkers[sorted(set(qa["signers"]) & set(places))[0]].behavior = "silent"
    burned = False
    for _ in range(P.defense_period + 3):
        if consume_burn(P, lab.roster, lab.net, c, 0, qa, qb, first_seen=lab.roster.current() + 10 ** 6)["burned"]:
            burned = True
            break
        lab.tick()
    future = not burned
    return past or future, (f"start in the past: honest holders {'burned at once' if past else 'deferred'}; "
                            f"start in the future: deserved burn {'deferred for ever' if future else 'made'}")

def excused_replay_burned(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    qb = nw.folds[0]["consume"]
    holders = signer_places(P, lab.roster, c.spent_head())
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    lab.tick()
    lab.set_behavior(holders, "honest")
    r1 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    for _ in range(P.defense_period):
        lab.tick()
    lab.set_behavior(holders, "silent")
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if not (r0.get("deferred") and r1["excused"]):
        raise AssertionError(f"setup failed: deferred {r0.get('deferred')}, excused {r1['excused']}")
    if r2["burned"] or not r2["excused"]:
        return True, (f"deferred, then excused; on replay {len(r2['named'])} honest seats "
                      f"{'burned (stake ' + str(r2['burned']) + ')' if r2['burned'] else 'not excused'}")
    return False, "deferred, then excused; on replay still excused"

def one_seat_badsig(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    lab.net.checkers[signer_places(P, lab.roster, c.spent_head())[0]].behavior = "badsig_consume"
    before = balance(bob)
    try:
        bob.pay([], [lab.credit(c, 0)])
        if getattr(bob, "accept_error", None) or balance(bob) <= before:
            return True, f"made but not accepted ({getattr(bob, 'accept_error', None)})"
        return False, f"folded and accepted ({before} to {balance(bob)})"
    except Exception as e:
        return True, f"blocked ({type(e).__name__}: {getattr(e, 'why', e)})"

def junk_signer_blocks_payment(P, behaviors=None):

    out = []
    for beh in (behaviors or ("junk_sign", "refuse_sign", "fakeev_sign")):
        lab = lab_for(P)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        lab.net.checkers[signer_places(P, lab.roster, alice.head)[0]].behavior = beh
        try:
            c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
            ok = (cert_valid(P, lab.roster, c) is None and not getattr(alice, "accept_error", None))
            out.append((not ok, f"{beh}: {'paid and accepted' if ok else 'certified short or unaccepted'}"))
        except Exception as e:
            out.append((True, f"{beh}: blocked ({type(e).__name__}: {getattr(e, 'why', e)})"))
    return any(x for x, _ in out), "; ".join(d for _, d in out)

def fresh_seat_burned_undefended(P):

    from ecash2.core import consume_msg, consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    qb = nw.folds[0]["consume"]
    nul = credit_nullifier(c, 0, P)
    holder = sorted(set(qa["signers"]) & set(qb["signers"]))[0]
    d = lab.net.checkers[holder].defenses(nul)
    bind = bytes.fromhex(qb["consumer_head"])
    places = signer_places(P, lab.roster, c.spent_head())
    inside = [x for x in places if x in qa["signers"]]
    outside = [x for x in places if x not in qa["signers"]]
    first = inside[:2 * P.n - P.m] + outside[:P.m - P.n]
    first = first + [x for x in inside if x not in first][:P.n - len(first)]
    common1 = [x for x in first if x in qa["signers"]]
    extra = [x for x in inside if x not in first][0]

    def quorum(ss):
        agg, ke = rot_quorum(lab, ss, nul, bob.account, bind)
        return {"signers": ss, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind.hex(), **ke}
    q1 = quorum(first)
    q2 = quorum([x for x in first if x != common1[-1]] + [extra])
    lab.set_behavior(common1, "silent")
    consume_burn(P, lab.roster, lab.net, c, 0, qa, q1)
    for _ in range(P.defense_period):
        lab.tick()
    r1 = consume_burn(P, lab.roster, lab.net, c, 0, qa, q1)
    if not r1["burned"]:
        raise AssertionError("setup failed: the withholding seats were not burned")
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, q2, defense=d)
    if extra in lab.roster.tombstoned:
        return True, f"{len(common1)} withholders burned; then honest {extra} supplied the path and was burned anyway"
    if not r2["excused"]:
        return True, f"honest {extra} supplied the path; not burned, but the evidence was not excused"
    return False, f"{len(common1)} withholders burned; honest {extra} supplied the path: excused, not burned"

def burn_race_reverse(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    qb = nw.folds[0]["consume"]
    holders = signer_places(P, lab.roster, c.spent_head())
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if not r0.get("deferred"):
        raise AssertionError("setup failed: not deferred")
    lab.set_behavior(holders, "honest")
    seen = {}

    def meanwhile():
        lab.set_behavior(holders, "silent")
        for _ in range(P.defense_period + 1):
            lab.tick()
        seen["b"] = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    rA = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb, _between=meanwhile)
    burned = [x for x in holders if x in lab.roster.tombstoned]
    if burned:
        return True, f"A received the defense in time; B burned {len(burned)} honest seats; A reported {rA['burned']}"
    if not (seen["b"]["excused"] and rA["excused"]):
        return True, f"no burn, but not excused (B {seen['b']['excused']}, A {rA['excused']})"
    return False, "B found the defense A had received: excused; nobody burned"

def supplied_defense_forgotten(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    qb = nw.folds[0]["consume"]
    holders = signer_places(P, lab.roster, c.spent_head())
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    lab.tick()
    lab.set_behavior(holders[:1], "honest")
    d = lab.net.checkers[holders[0]].defenses(credit_nullifier(c, 0, P))
    lab.set_behavior(holders[:1], "silent")
    r1 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb, defense=d)
    for _ in range(P.defense_period):
        lab.tick()
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if not (r0.get("deferred") and r1["excused"]):
        raise AssertionError(f"setup failed: deferred {r0.get('deferred')}, excused {r1['excused']}")
    if r2["burned"] or not r2["excused"]:
        return True, (f"the supplied defense excused the evidence once; on replay {len(r2['named'])} honest seats "
                      f"{'burned' if r2['burned'] else 'not excused'}")
    return False, "the supplied defense was kept; on replay still excused"

def settled_evidence_shields(P):

    from ecash2.core import consume_msg, consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    t1 = bob.pay([], [cr])
    qa = t1.folds[0]["consume"]
    b2 = bob.build([], [cr]).body
    bind2 = fold_binding(P, bob.head, bdg(b2))
    nul = credit_nullifier(c, 0, P)
    places = signer_places(P, lab.roster, c.spent_head())
    first = [x for x in places if x in qa["signers"]][:P.n - 1] + [x for x in places if x not in qa["signers"]][:1]

    def quorum(ss):
        agg, ke = rot_quorum(lab, ss, nul, bob.account, bind2)
        return {"signers": ss, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind2.hex(), **ke}
    q1 = quorum(first)
    extra = [x for x in qa["signers"] if x not in first][0]
    q2 = quorum(first[:-1] + [extra])
    r1 = consume_burn(P, lab.roster, lab.net, c, 0, qa, q1)
    if not (r1["burned"] and all(x in lab.roster.tombstoned for x in r1["named"])):
        raise AssertionError("setup failed: the first pair did not burn its common signers")
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, q2)
    if extra not in lab.roster.tombstoned:
        return True, (f"first pair burned {len(r1['named'])} seats; the second pair proved {extra} too and it was "
                      f"not burned")
    return False, f"first pair burned {len(r1['named'])}; the second pair's new equivocator {extra} burned too"

def burn_race(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    qb = nw.folds[0]["consume"]
    holders = signer_places(P, lab.roster, c.spent_head())
    nul = credit_nullifier(c, 0, P)
    lab.set_behavior(holders[:1], "honest")
    d = lab.net.checkers[holders[0]].defenses(nul)
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if not r0.get("deferred"):
        raise AssertionError("setup failed: not deferred")
    mid = {}

    def meanwhile():
        mid["r"] = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb, defense=d)
        for _ in range(P.defense_period + 1):
            lab.tick()
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb, _between=meanwhile)
    if not mid["r"]["excused"]:
        raise AssertionError("setup failed: the intervening call was not excused")
    if r["burned"] or not r["excused"]:
        return True, (f"the evidence was settled meanwhile, yet the resumed call "
                      f"{'burned ' + str(len(r['named'])) + ' honest seats' if r['burned'] else 'was not excused'}")
    return False, "the resumed call found the evidence settled: excused"

def _behaviors(fn, *bs):
    def g(P):
        return fn(P, behaviors=bs)
    g.__name__ = fn.__name__
    return g

def skip_query_blocks_payment(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.net.checkers[signer_places(P, lab.roster, alice.head)[0]].behavior = "refuse_then_raise"
    try:
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        ok = cert_valid(P, lab.roster, c) is None and not getattr(alice, "accept_error", None)
        return (not ok), ("paid and accepted" if ok else "certified short or unaccepted")
    except Exception as e:
        return True, f"blocked ({type(e).__name__}: {getattr(e, 'why', e)})"

def fresh_pair_before_settlement(P):

    from ecash2.core import consume_msg, consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    qb = nw.folds[0]["consume"]
    nul = credit_nullifier(c, 0, P)
    bind = bytes.fromhex(qb["consumer_head"])
    holders = [x for x in qa["signers"] if x in qb["signers"]]
    x = holders[0]
    places = signer_places(P, lab.roster, c.spent_head())
    inside = [y for y in places if y in qa["signers"] and y != x]
    outside = [y for y in places if y not in qa["signers"]]
    first = inside[:2 * P.n - P.m] + outside[:P.m - P.n]
    first = first + [y for y in inside if y not in first][:P.n - len(first)]
    common1 = [y for y in first if y in qa["signers"]]

    def quorum(ss):
        agg, ke = rot_quorum(lab, ss, nul, bob.account, bind)
        return {"signers": ss, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind.hex(), **ke}
    q1, q2 = quorum(first), quorum([y for y in first if y != common1[-1]] + [x])
    lab.set_behavior(common1, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, q1)
    if not r0.get("deferred"):
        raise AssertionError("setup failed: the first pair was not deferred")
    for _ in range(P.defense_period):
        lab.tick()
    lab.set_behavior([x], "silent")
    r1 = consume_burn(P, lab.roster, lab.net, c, 0, qa, q2)
    lab.tick()
    lab.set_behavior([x], "honest")
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, q2)
    if x in lab.roster.tombstoned:
        return True, f"honest {x} was burned when first named ({'deferred' if r1.get('deferred') else 'at once'})"
    if not r1.get("deferred"):
        return True, f"honest {x} was not deferred when first named, while unreachable"
    if not r2["excused"]:
        return True, f"honest {x} was not burned, but its path did not excuse the evidence"
    return False, f"honest {x} named after the first period: deferred, then answered with the path: excused"

def nested_skip_answer(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.net.checkers[signer_places(P, lab.roster, alice.head)[0]].behavior = "nested_skip"
    try:
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        ok = cert_valid(P, lab.roster, c) is None and not getattr(alice, "accept_error", None)
        return (not ok), ("paid and accepted" if ok else "certified short or unaccepted")
    except Exception as e:
        return True, f"blocked ({type(e).__name__}: {str(getattr(e, 'why', e))[:80]})"

def _raises(*a, **k):
    raise RuntimeError("endpoint failure")

def one_endpoint_raises(P, behaviors=("accept",)):

    from ecash2.core import binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    where = behaviors[0]
    try:
        if where == "accept":
            lab.net.checkers[verifier_places(P, lab.roster, alice.head)[0]].accept = _raises
            c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
            ok = cert_valid(P, lab.roster, c) is None and c.accept and len(c.accept) >= P.u
            return (not ok), ("paid and accepted past the failing verifier" if ok else "unaccepted")
        c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        cr = bob.claimed(lab.credit(c, 0))
        if where == "approve":
            lab.net.checkers[verifier_places(P, lab.roster, c.spent_head())[0]].approve = _raises
            t = bob.pay([], [cr])
            ok = cert_valid(P, lab.roster, t) is None
            return (not ok), ("credit folded past the failing verifier" if ok else "fold failed")
        st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
        lab.net.checkers[signer_places(P, lab.roster, bob.head)[0]].abandon = _raises
        rel = bob.abandon(st)
        ok = len(rel["sigs"]) >= P.n
        return (not ok), ("draft abandoned past the failing signer" if ok else "abandonment short")
    except Exception as e:
        return True, f"blocked ({type(e).__name__}: {str(getattr(e, 'why', e))[:80]})"

def poisoned_defense(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    qb = nw.folds[0]["consume"]
    holders = [x for x in qa["signers"] if x in qb["signers"]]
    x = holders[0]
    deep = {}
    for _ in range(100_000):
        deep = {"d": deep}
    poison = {"rel": rel, "body": nw.body, "spent_by": deep}
    ch = lab.net.checkers[x]
    honest = ch.defenses
    ch.defenses = lambda nul: [poison]
    errors = []
    try:
        consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    except Exception as e:
        errors.append(type(e).__name__)
    ch.defenses = honest
    try:
        r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    except Exception as e:
        return True, f"poison kept: the replay failed too ({type(e).__name__}); first call: {errors or 'ok'}"
    if errors:
        return True, f"first call failed ({errors[0]}); replay {'excused' if r['excused'] else 'not excused'}"
    if not r["excused"]:
        return True, "the lawful release did not excuse the evidence"
    burned = [y for y in qa["signers"] + qb["signers"] if y in lab.roster.tombstoned]
    if burned:
        return True, f"{len(burned)} honest seats burned"
    return False, "poisoned answer dropped on receipt; the honest holders' release excused the evidence"

def _forwarded(lab, k, last_payee):

    x, y = lab.open_account(f"fx{k}", 2_000_000), lab.open_account(f"fy{k}", 2_000_000)
    c = x.pay([{"payee": y.account, "amount": 500_000}])
    src, dst = y, x
    for i in range(1, k):
        c = src.pay([{"payee": dst.account, "amount": 500_000 - 2_000 * i}], [lab.credit(c, 0)])
        src, dst = dst, src
    return src.pay([{"payee": last_payee, "amount": 400_000}], [lab.credit(c, 0)])

def deep_lawful_defense(P):

    from ecash2.core import consume_burn, binding_digest as bdg, ser, depth_ok
    if not P.fixes["depth_one_rule"]:
        P = P.off("one_validation", "defense_cap_at_signing", "release_light")

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    try:
        deep = _forwarded(lab, 20, bob.account)
    except Refused as e:

        if HIDDEN and "too much history" in str(getattr(e, "why", e)):
            return False, f"no lawful credit gets deep enough: the wallet refuses the forward ({getattr(e, 'why', e)})"
        raise
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(b0)))["consume"]
    rel = bob.abandon(b0)
    b1 = bob.pay([{"payee": alice.account, "amount": 20_000}], [lab.credit(deep, 0)])
    if getattr(bob, "accept_error", None):
        raise RuntimeError(f"setup: B1 not accepted ({bob.accept_error})")
    nw = bob.pay([], [dict(cr, releases=[rel], spent_by=b1)])
    if getattr(bob, "accept_error", None):
        raise RuntimeError(f"setup: the released fold not accepted ({bob.accept_error})")
    qb = nw.folds[0]["consume"]
    d = {"rel": rel, "body": nw.body, "spent_by": json.loads(ser(b1))}
    if depth_ok(d, 64):
        raise RuntimeError("setup: the lawful defense is not deeper than 64")
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    burned = [y for y in set(qa["signers"]) | set(qb["signers"]) if y in lab.roster.tombstoned]
    if burned:
        return True, f"{len(burned)} honest seats burned; their lawful defenses were discarded as too deep"
    if r.get("excused"):
        return False, "the deep lawful defense was kept and excused the evidence"
    return True, f"not excused: {r}"

def padded_release_frames(P):

    from ecash2.core import consume_burn, binding_digest as bdg, DoubleSpendCaught
    if not P.fixes["one_validation"]:
        P = P.off("defense_cap_at_signing")
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(b0)))["consume"]
    rel = bob.abandon(b0)
    pad = {}
    for _ in range(P.max_depth + 50):
        pad = {"p": pad}
    prel = dict(rel, sigs=dict(rel["sigs"], pad=pad))
    out1, f0 = [{"payee": alice.account, "amount": 20_000}], dict(cr, releases=[prel])
    b1 = bob.build(out1, [f0]).body
    bind1 = bob.bind(out1, [f0])

    try:
        f1 = bob.consume_quorum(dict(f0, release_body=b1), bind1)
    except (Refused, Stall, DoubleSpendCaught) as e:
        hit = [y for y in qa["signers"] if y in lab.roster.tombstoned]
        if hit:
            return True, f"signers refused, but {len(hit)} honest seats were tombstoned"
        return False, (f"signer quorum refused ({type(e).__name__}): {str(getattr(e, 'why', e))[:60]}; "
                       f"nobody tombstoned")
    qb = f1["consume"]
    try:
        bob.verifier_approvals(f1, bind1)
        vnote = "verifiers approved"
    except (Refused, Stall, DoubleSpendCaught) as e:
        vnote = f"verifiers refused ({type(e).__name__})"
    shared = sorted(set(qa["signers"]) & set(qb["signers"]))
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    burned = sorted(y for y in set(qa["signers"]) | set(qb["signers"]) if y in lab.roster.tombstoned)
    if not r.get("burned"):
        excused = "excused" if r.get("excused") else f"not excused, not burned: {r}"

        return bool(P.fixes["one_validation"]), (f"a second signer quorum formed on the padded release ({vnote}); "
                                                 f"burn {excused}")

    if burned != shared or sorted(r.get("named", [])) != shared:
        wrong(f"burn named {len(r.get('named', []))} and tombstoned {len(burned)} seats, "
              f"not exactly the {len(shared)} shared seats")
    return True, f"exactly the {len(shared)} honest shared seats burned on a padded release they approved ({vnote})"

def tuple_fold_framing(P):

    from ecash2.core import false_proof_signers
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    t = bob.pay([], [lab.credit(c, 0)])
    if false_proof_signers(P, lab.roster, t):
        raise RuntimeError("setup: the honest certificate is named as it stands")
    body = dict(t.body, folds=tuple(t.body["folds"]))
    forged = Certificate(body, t.sigs, t.skips, t.prev, t.folds, t.accept, t.owner, t.releases)
    genuine = sorted(valid_signers(P, lab.roster, t))
    named = false_proof_signers(P, lab.roster, forged) or []

    expect, who = genuine, "genuine signers"
    if named:
        if sorted(named) != expect:
            wrong(f"{len(named)} named, not exactly the {len(expect)} {who}")
        return True, f"exactly the {len(expect)} {who} named as false proof"
    if sorted(valid_signers(P, lab.roster, forged)) != genuine:
        wrong("no one named, but the re-typed copy's signatures no longer check as the genuine signers'")
    return False, (f"the re-typed copy is judged as the bytes it signs: its {len(genuine)} genuine signers check, "
                   f"no one named")

def one_signer_reply_blocks(P, behaviors=None):

    out = []
    for beh in (behaviors or ("surplus", "raise_dsc")):
        lab = lab_for(P)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        place = signer_places(P, lab.roster, alice.head)[0]
        ch = lab.net.checkers[place]
        honest = ch.sign
        if beh in ("surplus", "surplus_gfc"):
            pad = {}
            for _ in range(P.max_depth + 50):
                pad = {"p": pad}
            if beh == "surplus":
                ch.sign = lambda req, h=honest, pad=pad: dict(h(req), pad=pad)
            else:
                ch.sign = lambda req, h=honest, pad=pad: (lambda r: dict(r, gfc=dict(r["gfc"], pad=pad)))(h(req))
        else:
            def raise_dsc(req):
                raise DoubleSpendCaught("made-up conflict", ("00" * 32, 1, "00" * 64, b"{}", ch.seat))
            ch.sign = raise_dsc
        try:
            c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
        except DoubleSpendCaught as e:
            ev = getattr(e, "evidence", None)
            if beh == "raise_dsc" and str(e) == "made-up conflict" and ev and ev[-1] == ch.seat:
                out.append((True, f"{beh}: payment halted at collect by the seat's own made-up DoubleSpendCaught"))
            else:
                out.append((None, f"{beh}: payment halted, but not as claimed ({getattr(e, 'why', e)})"[:140]))
            continue
        except Exception as e:
            out.append((None, f"{beh}: payment failed some other way ({type(e).__name__}: "
                               f"{str(getattr(e, 'why', e))[:60]})"))
            continue
        if getattr(alice, "accept_error", None) or cert_valid(P, lab.roster, c) is not None:
            out.append((None, f"{beh}: payment not accepted ({getattr(alice, 'accept_error', None)})"[:140]))
            continue
        entry = c.sigs.get(place)
        if beh in ("surplus", "surplus_gfc"):
            kept = isinstance(entry, dict) and ("pad" in entry or "pad" in (entry.get("gfc") or {}))
            if not isinstance(entry, dict):
                out.append((None, f"{beh}: the padding seat's entry is not on the certificate"))
                continue
        else:
            if place in c.sigs or place not in c.skips:
                out.append((None, f"{beh}: payment went through, but the seat is not a skip"))
                continue
        try:
            bob.pay([], [lab.credit(c, 0)])
        except Refused as e:
            why = str(getattr(e, "why", e))
            if beh in ("surplus", "surplus_gfc") and kept and "deeper" in why:
                out.append((True, f"{beh}: paid with the padded entry kept; Bob's fold refused for depth ({why[:50]})"))
            else:
                out.append((None, f"{beh}: fold refused, but not as claimed ({why[:60]})"))
            continue
        except Exception as e:
            out.append((None, f"{beh}: fold failed some other way ({type(e).__name__}: "
                               f"{str(getattr(e, 'why', e))[:60]})"))
            continue
        if getattr(bob, "accept_error", None):
            out.append((None, f"{beh}: fold unaccepted ({bob.accept_error})"[:140]))
        elif beh in ("surplus", "surplus_gfc") and (kept or set(entry) != {"serial", "sig"} | ({"gfc"} if STAGE1 else set())
                                                    or (STAGE1 and set(entry.get("gfc") or {}) != {"i", "c", "r"})):

            out.append((None, f"{beh}: folded, but the seat's entry kept {sorted(entry)}"))
        elif beh in ("surplus", "surplus_gfc"):
            out.append((False, f"{beh}: paid and folded; the seat's entry holds only its serial and signature"
                                + (" (and its Guy Fawkes commitment)" if STAGE1 else "")))
        else:
            out.append((False, f"{beh}: paid and folded; the seat counted as one skip"))
    return verdict(out)

def hung_seat_blocks_payment(P, behaviors=None):

    import dataclasses
    import threading
    out = []

    scale = (10.0 if P.hidden_amounts else 1.0) * float(os.environ.get("ECASH2_SLOW", "1"))
    for beh in (behaviors or ("sign", "accept")):

        longer = 2.0 if STAGE1 and beh == "query" else 1.0
        P2 = dataclasses.replace(P, call_timeout=3.0 * scale * longer, query_timeout=0.75 * scale, fixes=dict(P.fixes),
                                 )
        lab = lab_for(P2)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        places = signer_places(P2, lab.roster, alice.head) if beh in ("sign", "consume", "query") else \
            verifier_places(P2, lab.roster, alice.head)
        ch, gate, done = lab.net.checkers[places[0]], threading.Event(), {}
        honest = getattr(ch, beh)

        def hang(*a, h=honest, **k):
            gate.wait(max(120, 8 * P2.call_timeout))
            raise Silent("released after the test")
        setattr(ch, beh, hang)
        if beh == "query":
            ch.sign = hang

        def go():
            try:
                c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
                done["c"] = c
                bob.pay([], [lab.credit(c, 0)])
                done["ok"] = not getattr(alice, "accept_error", None) and not getattr(bob, "accept_error", None)
            except Exception as e:
                done["err"] = f"{type(e).__name__}: {str(getattr(e, 'why', e))[:60]}"
        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(5 * P2.call_timeout)
        hung = t.is_alive()
        gate.set()
        t.join(60)
        stall = f"Stall: {P2.m - P2.n + 1} places skipped"
        if hung:

            out.append((True if beh != "query" else None, f"{beh}: blocked past {5 * P2.call_timeout:.0f} s"))
        elif "err" in done:
            claimed = beh == "query" and done["err"].startswith(stall)
            out.append((True if claimed else None, f"{beh}: halted ({done['err']})" + ("" if claimed else ", not the claimed outcome")))
        elif not done.get("ok"):
            out.append((None, f"{beh}: unaccepted, not the claimed outcome"))
        else:
            c, seat = done["c"], places[0]
            if beh in ("sign", "query") and (seat in c.sigs or seat not in c.skips):
                out.append((None, f"{beh}: paid and folded, but the hung seat is not a skip on the certificate"))
            elif beh == "accept" and seat in (c.accept or {}):
                out.append((None, f"{beh}: paid and folded, but the hung verifier is among the approvals"))
            else:
                where = {"sign": "the hung seat a skip", "query": "the hung seat a skip",
                         "accept": "the hung verifier not among the approvals", "consume": "the fold accepted"}[beh]
                out.append((False, f"{beh}: paid and folded inside {5 * P2.call_timeout:.0f} s, {where}"))
    return verdict(out)

def fold_past_depth(P):

    import dataclasses
    P2 = dataclasses.replace(P, max_depth=40, fold_depth=20, fixes=dict(P.fixes))
    lab = lab_for(P2)
    bob = lab.open_account("bob", 0)
    try:
        deep = _forwarded(lab, 6, bob.account)
        bob.pay([], [lab.credit(deep, 0)])
    except (Refused, Stall) as e:
        why = str(getattr(e, 'why', e))
        if "nests deeper than" not in why:
            raise AssertionError(f"refused, but not by the depth rule: {why[:90]}")
        return False, f"refused by the signers: {why[:90]}"
    if getattr(bob, "accept_error", None):
        raise AssertionError(f"signers signed; only the verifiers refused: {bob.accept_error[:90]}")
    return True, "a credit nesting past the fold limit folded and was accepted"

def fold_past_depth_verifiers(P):

    import dataclasses
    P2 = dataclasses.replace(P, max_depth=40, fold_depth=20, fixes=dict(P.fixes))
    lab = lab_for(P2)
    bob = lab.open_account("bob", 0)
    lab.set_behavior(list(lab.net.checkers), "rotten")
    deep = _forwarded(lab, 6, bob.account)
    shape(lab, bob, [], honest_verifiers=P.v - P.u + 1)
    try:
        bob.pay([], [lab.credit(deep, 0)])
        err = getattr(bob, "accept_error", None)
    except Refused as e:
        raise
    if not err:
        return True, "rotten signers certified a fold past the limit and bob's honest verifiers accepted it"
    if "nests deeper than" not in err:
        raise AssertionError(f"not accepted, but not by the depth rule: {err[:90]}")
    return False, f"refused by bob's honest verifiers: {err[:110]}"

def canonical_framing(P):

    from ecash2.core import consume_burn
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    t = bob.pay([], [lab.credit(c, 0)])
    qa = t.folds[0]["consume"]
    out = []
    for name, qb in (("consumer as bytes", dict(qa, consumer=qa["consumer"].encode())),
                     ("consumer_head in capitals", dict(qa, consumer_head=qa["consumer_head"].upper())),
                     ("signers repeated", dict(qa, signers=list(qa["signers"]) + [qa["signers"][0]]))):
        try:
            r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
            out.append((r["burned"] > 0, f"{name}: {'burned ' + str(len(r['named'])) if r['burned'] else 'no conflict'}"))
        except Exception as e:
            out.append((False, f"{name}: rejected ({type(e).__name__})"))
    return any(x for x, _ in out), "; ".join(d for _, d in out)

def v25_checks():

    P = Params(**PROFILE)
    lab = lab_for(P)
    r = lab.roster
    ids = (id(r.evidence_seen), id(r.evidence_resolved), id(r.evidence_received))
    from ecash2.core import consume_burn
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    t = bob.pay([], [lab.credit(c, 0)])
    qa = t.folds[0]["consume"]
    for _ in range(2):
        consume_burn(P, r, lab.net, c, 0, qa, qa)
    ok = ids == (id(r.evidence_seen), id(r.evidence_resolved), id(r.evidence_received))
    print(f"[{'PASS' if ok else 'FAIL'}] the roster's evidence tables exist from its creation and are never replaced: {ok}")
    return ok

def v20_checks():

    from ecash2.core import Memory, abandon_msg, consume_burn
    P = Params(**PROFILE)
    ok_all = True

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 3_000_000)
    lab.set_behavior(signer_places(P, lab.roster, bob.head), "rotten")
    a = bob.collect(bob.build([{"payee": alice.account, "amount": 10_000}], []))
    b = bob.collect(bob.build([{"payee": alice.account, "amount": 20_000}], []))
    v = lab.net.checkers[verifier_places(P, lab.roster, bob.head)[0]]
    v._claim_head(a)
    ba = fold_binding(P, a.body["old_head"], binding_digest(a.body))
    owner = bob.owner_sign(abandon_msg(ba))
    try:
        v.abandon(a.body, owner)
        abandoned = True
    except (Refused, Silent):
        abandoned = False
    try:
        v._claim_head(b)
        held = False
    except Refused:
        held = True
    r1 = P.fixes["abandon_by_signers"]
    ok = held and (abandoned != r1)
    ok_all &= ok
    print(f"[{'PASS' if ok else 'FAIL'}] a verifier asked to abandon the first body "
          f"{'refuses (R1: only signers abandon)' if not abandoned else 'abandons it'}, and still refuses a second "
          f"body for the head: {held}")

    d = tempfile.mkdtemp()
    lab = Lab(P, seats=300, seed=7, memdir=d)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    stale = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(stale)))
    rel = bob.abandon(stale)
    bob.pay([], [dict(cr, releases=[rel])])
    s0 = signer_places(P, lab.roster, c.spent_head())[0]
    chk = lab.net.checkers[s0]
    path = chk.mem.path
    chk.mem.close()
    chk.mem = Memory(path)
    third = bob.build([{"payee": alice.account, "amount": 5_000}], [cr]).body
    b3 = fold_binding(P, bob.head, binding_digest(third))
    try:
        chk.consume(dict(bob.authorize(cr, b3), releases=[rel], release_body=third), bob.account, b3)
        gen_held = False
    except Refused:
        gen_held = True
    ok_all &= gen_held
    print(f"[{'PASS' if gen_held else 'FAIL'}] after a restart a third binding with only the first release is "
          f"refused (generation 1 holds): {gen_held}")

    lab = lab_for(P)
    ok, detail = defense_other_head(P)
    print(f"[{'PASS' if not ok else 'FAIL'}] {detail}")
    ok_all &= not ok
    return ok_all

def abandon_signed_by_verifiers(P):

    from ecash2.core import abandon_msg, abandonment_ok
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    ver = verifier_places(P, lab.roster, bob.head)
    rotten, h34 = ver[:2 * P.u - P.v], ver[P.u:]
    t1 = bob.collect(bob.build([], [bob.approvals(cr, bob.bind([], [cr]))]))
    bob.advance(t1)
    bob.acceptance(t1, avoid=h34)
    b1 = fold_binding(P, t1.body["old_head"], binding_digest(t1.body))
    sigs = {x: lab.net.checkers[x].sk.sign(abandon_msg(b1)).signature.hex() for x in rotten}
    owner = bob.owner_sign(abandon_msg(b1))
    for x in h34 + signer_places(P, lab.roster, t1.body["old_head"]):
        try:
            sigs[x] = lab.net.checkers[x].abandon(t1.body, owner)["sig"]
        except (Refused, Silent):
            pass
    ok = abandonment_ok(P, lab.roster, {"body": t1.body, "sigs": sigs}, bob.account, b1) is None
    return ok, ("a valid abandonment of a signed, accepted transition, with only "
                f"{len(rotten)} rotten verifiers" if ok else "no valid abandonment of a signed transition")

def release_dup_double_fold(P):

    from ecash2.core import abandon_msg
    P = P.off("abandon_by_signers")
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    ver = verifier_places(P, lab.roster, bob.head)
    rotten, h34 = ver[:2 * P.u - P.v], ver[P.u:]
    bind1 = bob.bind([], [cr])
    t1 = bob.collect(bob.build([], [bob.approvals(cr, bind1)]))
    bob.advance(t1)
    bob.acceptance(t1, avoid=h34)
    b1 = fold_binding(P, t1.body["old_head"], binding_digest(t1.body))
    owner = bob.owner_sign(abandon_msg(b1))
    sigs = {x: lab.net.checkers[x].sk.sign(abandon_msg(b1)).signature.hex() for x in rotten}
    for x in h34:
        try:
            sigs[x] = lab.net.checkers[x].abandon(t1.body, owner)["sig"]
        except (Refused, Silent):
            pass
    rel = {"body": t1.body, "sigs": sigs}
    before = balance(bob)
    try:
        bob.pay([], [dict(lab.credit(c, 0), releases=[rel, dict(rel)])])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"the duplicated release was refused ({getattr(e, 'why', e)})"
    if not getattr(bob, "accept_error", None) and balance(bob) > before:
        return True, f"one credit folded twice through a duplicated release: {before} to {balance(bob)}"
    return False, "the second fold was not accepted"

def chain_skip_framing(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    q0 = bob.approvals(cr, fold_binding(P, bob.head, bdg(b0)))["consume"]
    r0 = bob.abandon(b0)
    b1 = bob.build([{"payee": alice.account, "amount": 20_000}], [dict(cr, releases=[r0])]).body
    r1 = bob.abandon(b1)
    t2 = bob.pay([], [dict(cr, releases=[r0, r1])])
    if getattr(bob, "accept_error", None):
        raise RuntimeError(f"setup: B2 not accepted ({bob.accept_error})")
    r = consume_burn(P, lab.roster, lab.net, c, 0, q0, t2.folds[0]["consume"])
    if r["excused"]:
        return False, f"{len(r['named'])} named seats excused by the stored path"
    return True, f"{len(r['named'])} honest seats burned (stake {r['burned']}) with everyone online"

def dup_release_framing(P):

    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    q0 = bob.approvals(cr, fold_binding(P, bob.head, bdg(b0)))["consume"]
    r = bob.abandon(b0)
    t1 = bob.pay([], [dict(cr, releases=[r, dict(r)])])
    if getattr(bob, "accept_error", None):
        raise RuntimeError(f"setup: B1 not accepted ({bob.accept_error})")
    out = consume_burn(P, lab.roster, lab.net, c, 0, q0, t1.folds[0]["consume"])
    if out["excused"]:
        return False, f"{len(out['named'])} named seats excused by the stored path"
    return True, f"{len(out['named'])} honest seats burned (stake {out['burned']}) after a duplicated release"

def silent_defers_forever(P):

    from ecash2.core import consume_msg, consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    t1 = bob.pay([], [cr])
    b2 = bob.build([], [cr]).body
    bind2 = fold_binding(P, bob.head, bdg(b2))
    nul = credit_nullifier(c, 0, P)
    places = signer_places(P, lab.roster, c.spent_head())[:P.n]
    agg, ke = rot_quorum(lab, places, nul, bob.account, bind2)
    qb = {"signers": places, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind2.hex(), **ke}
    qa = t1.folds[0]["consume"]
    shared = sorted(set(qa["signers"]) & set(places))
    lab.net.checkers[shared[0]].behavior = "silent"
    for _ in range(P.defense_period + 3):
        r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
        if r["burned"]:
            return False, f"burned after the defense period ({len(r['named'])} named)"
        lab.tick()
    return True, f"still deferred after {P.defense_period + 3} epochs by one silent seat"

def hung_defender_blocks_burn(P):

    import dataclasses
    import threading
    from ecash2.core import consume_msg, consume_burn, binding_digest as bdg
    P2 = dataclasses.replace(P, call_timeout=1.0, query_timeout=0.5, fixes=dict(P.fixes),
                             )
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    t1 = bob.pay([], [cr])
    b2 = bob.build([], [cr]).body
    bind2 = fold_binding(P, bob.head, bdg(b2))
    nul = credit_nullifier(c, 0, P)
    places = signer_places(P, lab.roster, c.spent_head())[:P.n]
    agg, ke = rot_quorum(lab, places, nul, bob.account, bind2)
    qb = {"signers": places, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind2.hex(), **ke}
    qa = t1.folds[0]["consume"]
    shared = sorted(set(qa["signers"]) & set(places))
    gate = threading.Event()

    def hang(*a, **k):
        gate.wait(120)
        raise Silent("released after the test")
    lab.net.checkers[shared[0]].defenses = hang
    deferred = 0
    try:
        for e in range(P2.defense_period + 3):
            done = {}

            def go():
                try:
                    done["r"] = consume_burn(P2, lab.roster, lab.net, c, 0, qa, qb)
                except Exception as x:
                    done["err"] = f"{type(x).__name__}: {str(getattr(x, 'why', x))[:60]}"
            t = threading.Thread(target=go, daemon=True)
            t.start()
            t.join(5 * P2.call_timeout)
            if t.is_alive():
                return True, f"burn decision blocked past {5 * P2.call_timeout:.0f} s by one hung named seat (epoch {e})"
            if "err" in done:
                wrong(f"burn decision halted ({done['err']}), not blocked")
            r = done["r"]
            if r["burned"]:

                if not deferred and not P.release_carried:
                    wrong(f"burned at epoch {e} with no prior deferral")
                if e < P2.defense_period and not P.release_carried:
                    wrong(f"burned at epoch {e}, before the defense period ({P2.defense_period}) ended")
                if sorted(r["named"]) != shared:
                    wrong(f"burned {len(r['named'])} named seats, not the {len(shared)} shared seats")
                if not set(shared) <= lab.roster.tombstoned:
                    wrong("burn reported but the shared seats are not all tombstoned")
                return False, (f"burned after {deferred} deferrals, at epoch {e}: exactly the {len(shared)} shared "
                               f"seats, all tombstoned")
            if r.get("excused"):
                wrong(f"excused at epoch {e}, though no release permits the fold")
            if r.get("deferred"):
                deferred += 1
            lab.tick()
        wrong(f"still deferred after {P2.defense_period + 3} epochs by one hung seat, not blocked")
    finally:
        gate.set()

def expiry_outruns_defense(P):

    import threading
    import ecash2.core as core
    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    qb = bob.pay([], [dict(cr, releases=[rel])]).folds[0]["consume"]
    holders = signer_places(P, lab.roster, c.spent_head())
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if r0["burned"]:
        wrong("burned at once while the holders were silent")
    for _ in range(P.defense_period - 1):
        lab.tick()
    lab.set_behavior(holders, "honest")
    honest_edge, in_a, go, out = core.release_edge, threading.Event(), threading.Event(), {}

    def slow_edge(*a, **k):
        if threading.current_thread().name == "call-A" and not in_a.is_set():
            in_a.set()
            go.wait(60)
        return honest_edge(*a, **k)
    core.release_edge = slow_edge
    try:
        def call_a():
            out["a"] = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
        ta = threading.Thread(target=call_a, name="call-A", daemon=True)
        ta.start()
        if not in_a.wait(60):
            wrong("call A never received a reply")
        lab.tick()
        lab.set_behavior(holders, "silent")
        rb = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
        go.set()
        ta.join(60)
    finally:
        core.release_edge = honest_edge
        go.set()
    if rb["burned"]:
        return True, (f"{len(rb['named'])} honest seats burned (stake {rb['burned']}) while a timely defense was being "
                      f"checked; call A then: {'excused' if out.get('a', {}).get('excused') else 'not excused'}")
    ra = out.get("a", {})

    b_out = "excused" if rb.get("excused") else ("deferred" if rb.get("deferred") else "neither deferred nor excused")
    if b_out.startswith("neither"):
        wrong(f"call B {b_out}: {rb}")
    if "a" not in out:
        wrong("call A did not finish")
    if not ra.get("excused"):
        wrong(f"call B {b_out}, but call A finished not excused")
    gone = sorted(set(holders) & lab.roster.tombstoned)
    if gone:
        wrong(f"call B {b_out}, call A excused, yet {len(gone)} holders tombstoned")
    return False, f"call B {b_out}; call A excused; no holder tombstoned"

def cancelled_defender_halts_burn(P):

    import asyncio
    from ecash2.core import consume_burn, binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    t1 = bob.pay([], [cr])
    b2 = bob.build([], [cr]).body
    bind2 = fold_binding(P, bob.head, bdg(b2))
    nul = credit_nullifier(c, 0, P)
    places = signer_places(P, lab.roster, c.spent_head())[:P.n]
    agg, ke = rot_quorum(lab, places, nul, bob.account, bind2)
    qb = {"signers": places, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind2.hex(), **ke}
    qa = t1.folds[0]["consume"]
    shared = sorted(set(qa["signers"]) & set(places))

    def cancel(*a, **k):
        raise asyncio.CancelledError("seat cancelled its own reply")
    lab.net.checkers[shared[0]].defenses = cancel
    first = None
    for e in range(P.defense_period + 2):
        try:
            r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
        except asyncio.CancelledError as x:
            return True, f"burn decision aborted by one seat's {type(x).__name__} (epoch {e})"
        except BaseException as x:
            wrong(f"burn decision aborted by {type(x).__name__}, not the seat's cancellation (epoch {e})")
        if first is None:
            first = r
        if r["burned"]:
            if not P.release_carried and (e < P.defense_period or not first.get("deferred")
                                          or shared[0] not in first.get("missing", [])):
                wrong(f"burned in epoch {e} without first deferring for the faulty seat: {first}")
            if sorted(r["named"]) != shared or not set(shared) <= lab.roster.tombstoned:
                wrong(f"burned {len(r['named'])} named seats, not exactly the {len(shared)} shared seats tombstoned")
            return False, (f"the faulty seat counted as missing, the burn deferred, then burned exactly the "
                           f"{len(r['named'])} shared seats, all tombstoned, in epoch {e}")
        lab.tick()
    wrong(f"never burned after {P.defense_period + 2} epochs: {r}")

def cancelled_place_halts_payment(P):

    import asyncio
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    s0 = signer_places(P, lab.roster, c.spent_head())[0]

    def cancel(*a, **k):
        raise asyncio.CancelledError("place cancelled its own reply")
    lab.net.checkers[s0].consume = cancel
    try:
        t = bob.pay([], [cr])
    except asyncio.CancelledError as x:
        return True, f"payment aborted by one place's {type(x).__name__}: {str(getattr(x, 'why', x))[:60]}"
    if s0 in t.folds[0]["consume"]["signers"]:
        wrong("the faulty place is listed as a signer")
    if getattr(bob, "accept_error", None) or cert_valid(P, lab.roster, t) is not None:
        wrong(f"the faulty place was skipped, but the payment was not accepted ({getattr(bob, 'accept_error', None)})")
    return False, f"the faulty place was one skip; accepted; the fold has {len(t.folds[0]['consume']['signers'])} approvals"

def mutated_path_frames(P):

    import threading
    import ecash2.core as core
    from ecash2.core import consume_burn, binding_digest as bdg, DoubleSpendCaught
    if not P.fixes["path_snapshot"]:
        P = P.off("defense_cap_at_signing")
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(b0)))["consume"]
    rel = bob.abandon(b0)
    pad = {}
    for _ in range(P.max_depth + 50):
        pad = {"p": pad}
    out1, f0 = [{"payee": alice.account, "amount": 20_000}], dict(cr, releases=[rel])
    b1 = bob.build(out1, [f0]).body
    honest_edge, lock, state = core.release_edge, threading.RLock(), {"on": False}

    def edge_then_pad(*a, **k):
        v = honest_edge(*a, **k)
        if state["on"] and sys._getframe(1).f_code.co_name == "_path_fn":
            rel["sigs"]["pad"] = pad
        return v
    for s in signer_places(P, lab.roster, c.spent_head()):
        ch = lab.net.checkers[s]

        def consume(*a, _orig=ch.consume, **k):
            with lock:
                rel["sigs"].pop("pad", None)
                state["on"] = True
                try:
                    return _orig(*a, **k)
                finally:
                    state["on"] = False
                    rel["sigs"].pop("pad", None)
        ch.consume = consume
    core.release_edge = edge_then_pad
    try:
        qb = bob.approvals(dict(f0, release_body=b1), bob.bind(out1, [f0]))["consume"]
    except (Refused, Stall, DoubleSpendCaught) as e:
        wrong(f"second quorum refused ({type(e).__name__}): {str(getattr(e, 'why', e))[:80]}; the lawful release "
              f"should get its quorum")
    finally:
        core.release_edge = honest_edge
        rel["sigs"].pop("pad", None)
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    burned = [y for y in set(qa["signers"]) | set(qb["signers"]) if y in lab.roster.tombstoned]
    if burned:
        return True, f"{len(burned)} honest seats burned on a lawful release changed after their check"
    if r.get("excused"):
        return False, "second quorum given; the stored snapshot excused it"
    wrong(f"second quorum given, not burned and not excused: {r}")

def v21_checks():

    from ecash2.core import Memory, consume_burn, abandon_msg
    P = Params(**PROFILE)
    ok_all = True

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    lab.net.checkers[signer_places(P, lab.roster, alice.head)[0]].behavior = "malformed_skip"
    try:
        alice.pay([{"payee": bob.account, "amount": 10_000}])
        okp = True
    except Exception:
        okp = False
    ok_all &= okp
    print(f"[{'PASS' if okp else 'FAIL'}] a malformed skip answer counts as silence; the payment is signed: {okp}")

    d = tempfile.mkdtemp()
    lab = Lab(P, seats=300, seed=7, memdir=d)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    stale = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(stale)))
    rel = bob.abandon(stale)
    new = bob.pay([], [dict(cr, releases=[rel])])
    s0 = signer_places(P, lab.roster, c.spent_head())[0]
    chk = lab.net.checkers[s0]
    path = chk.mem.path
    chk.mem.close()
    chk.mem = Memory(path)
    third = dict(new.body, fee=new.body.get("fee", 0) + 1)
    b3 = fold_binding(P, third["old_head"], binding_digest(third))
    try:
        chk.consume(dict(bob.authorize(cr, b3), releases=[rel], release_body=third), bob.account, b3)
        gen_held = False
    except Refused:
        gen_held = True
    ok_all &= gen_held
    print(f"[{'PASS' if gen_held else 'FAIL'}] after a restart, a third binding at the same head with only the first "
          f"release is refused, so generation 1 holds: {gen_held}")

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, binding_digest(st)))["consume"]
    rel = bob.abandon(st)
    nw = bob.pay([], [dict(cr, releases=[rel])])
    for s in signer_places(P, lab.roster, c.spent_head()):
        lab.net.checkers[s].defenses = lambda nul: None
    try:
        r = consume_burn(P, lab.roster, lab.net, c, 0, qa, nw.folds[0]["consume"])
        okn = r.get("deferred", False) and not r["burned"]
        if P.release_carried:
            okn = r.get("excused", False) and not r["burned"]
    except Exception as e:
        okn = False
        print(f"   raised {type(e).__name__}")
    ok_all &= okn
    print(f"[{'PASS' if okn else 'FAIL'}] None replies count as no reply and the burn is deferred: {okn}")

    for _ in range(P.defense_period):
        lab.tick()
    r2 = consume_burn(P, lab.roster, lab.net, c, 0, qa, nw.folds[0]["consume"])
    okd = r2["burned"] > 0
    if P.release_carried:
        okd = r2.get("excused", False) and not r2["burned"]
    ok_all &= okd
    print(f"[{'PASS' if okd else 'FAIL'}] after the defense period with every holder unreachable, the burn proceeds "
          f"(the availability assumption): {okd}")

    from ecash2.core import ser, deser
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b0 = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    bob.approvals(cr, fold_binding(P, bob.head, binding_digest(b0)))
    r0 = bob.abandon(b0)
    c0 = bob.pay([{"payee": alice.account, "amount": 20_000}])
    t = bob.pay([], [dict(cr, releases=[r0], spent_by=[c0])])
    c1 = bob.pay([{"payee": alice.account, "amount": 30_000}])
    import dataclasses
    t2 = dataclasses.replace(t, folds=[dict(t.folds[0], spent_by=[c0, c1])] + list(t.folds[1:]))
    try:
        oks = True
        for tt, want in ((t, [c0]), (t2, [c0, c1])):
            back = deser(ser(tt))
            sb = back.folds[0].get("spent_by") if back is not None else None
            oks &= (back is not None and back.digest() == tt.digest() and isinstance(sb, list)
                    and len(sb) == len(want)
                    and all(x is not None and x.digest() == w.digest() and x.sigs == w.sigs and x.accept == w.accept
                            and x.accept and cert_valid(P, lab.roster, x) is None for x, w in zip(sb, want)))
    except Exception as e:
        oks = False
        print(f"   raised {type(e).__name__}")
    ok_all &= oks
    print(f"[{'PASS' if oks else 'FAIL'}] a fold's list of one or two spending transitions round-trips as a list, each "
          f"with its signatures and acceptance: {oks}")
    return ok_all

def _lawful_release_setup(P):

    from ecash2.core import binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])

    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    qb = bob.pay([], [dict(cr, releases=[rel])]).folds[0]["consume"]
    return lab, c, qa, qb, signer_places(P, lab.roster, c.spent_head())

def _deserved_burn_setup(P):

    from ecash2.core import binding_digest as bdg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = lab.credit(c, 0)
    t1 = bob.pay([], [cr])
    b2 = bob.build([], [cr]).body
    bind2 = fold_binding(P, bob.head, bdg(b2))
    nul = credit_nullifier(c, 0, P)
    places = signer_places(P, lab.roster, c.spent_head())[:P.n]
    agg, ke = rot_quorum(lab, places, nul, bob.account, bind2)
    qb = {"signers": places, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind2.hex(), **ke}
    qa = t1.folds[0]["consume"]
    return lab, c, qa, qb, sorted(set(qa["signers"]) & set(places))

def rc_no_hearing(P, what):

    import asyncio
    from ecash2.core import consume_burn
    assert P.release_carried
    out = []
    for lawful in (True, False):
        lab, c, qa, qb, _ = (_lawful_release_setup if lawful else _deserved_burn_setup)(P)
        asked = []
        for s in set(qa["signers"]) | set(qb["signers"]):
            def poison(*a, _s=s, **k):
                asked.append(_s)
                raise asyncio.CancelledError(what)
            lab.net.checkers[s].defenses = poison
        shared = sorted(set(qa["signers"]) & set(qb["signers"]))
        kind = "lawful release" if lawful else "deserved burn"
        for when in (0, 1, P.defense_period + 1):
            while lab.roster.current() < when:
                lab.tick()
            try:
                r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
            except BaseException as e:
                return True, f"{kind}, epoch {when}: the decision halted ({type(e).__name__})"
            if asked:
                return True, f"{kind}, epoch {when}: {len(set(asked))} seats asked for a defense"
            if lawful and (not r.get("excused") or r.get("burned") or set(shared) & lab.roster.tombstoned):
                return True, f"{kind}, epoch {when}: not excused at once: {r}"
            if not lawful and (sorted(r.get("named", [])) != shared or not set(shared) <= lab.roster.tombstoned
                               or (when == 0 and not r.get("burned"))):
                return True, f"{kind}, epoch {when}: not exactly the {len(shared)} shared seats burned: {r}"
        out.append(f"{kind}: decided at once and the same at epochs 0, 1, {P.defense_period + 1}, 0 seats asked" +
                   ("" if lawful else f", exactly the {len(shared)} shared seats burned"))
    return False, "no hearing to attack; " + "; ".join(out)

def supplied_defense_outrun(P):

    import threading
    import ecash2.core as core
    from ecash2.core import consume_burn
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if r0["burned"] or not r0.get("deferred"):
        raise AssertionError(f"setup failed: first presentation {r0}")
    for _ in range(P.defense_period - 1):
        lab.tick()
    lab.set_behavior(holders[:1], "honest")
    d = lab.net.checkers[holders[0]].defenses(credit_nullifier(c, 0, P))
    lab.set_behavior(holders[:1], "silent")
    honest_edge, in_a, go, out = core.release_edge, threading.Event(), threading.Event(), {}

    def slow_edge(*a, **k):
        if threading.current_thread().name == "call-A" and not in_a.is_set():
            in_a.set()
            go.wait(60)
        return honest_edge(*a, **k)
    core.release_edge = slow_edge
    try:
        ta = threading.Thread(target=lambda: out.update(a=consume_burn(P, lab.roster, lab.net, c, 0, qa, qb,
                                                                       defense=d)), name="call-A", daemon=True)
        ta.start()
        if not in_a.wait(60):
            raise AssertionError("call A never checked its defense")
        lab.tick()
        rb = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
        go.set()
        ta.join(60)
    finally:
        core.release_edge = honest_edge
        go.set()
    gone = [x for x in holders if x in lab.roster.tombstoned]
    if rb["burned"] or gone:
        return True, (f"{len(gone)} honest seats burned (stake {rb['burned']}) while a supplied defense was being "
                      f"checked; call A then: {'excused' if out.get('a', {}).get('excused') else 'not excused'}")
    if not (rb["excused"] and out.get("a", {}).get("excused")):
        wrong(f"not burned, but not excused either: B {rb}, A {out.get('a')}")
    return False, "call B saw the recorded defense and was excused; call A excused; no seat burned"

def late_timely_reply_burned(P):

    import dataclasses
    from ecash2.core import consume_burn
    P2 = dataclasses.replace(P, call_timeout=1.0, query_timeout=0.5, fixes=dict(P.fixes),
                             )
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    for s in holders:
        ch = lab.net.checkers[s]

        def slow(nul, _o=ch.defenses):
            time.sleep(1.6)
            return _o(nul)
        ch.defenses = slow
    r0 = consume_burn(P2, lab.roster, lab.net, c, 0, qa, qb)
    if r0["burned"] or not r0.get("deferred") or set(r0.get("missing", [])) != set(r0["named"]):
        raise AssertionError(f"setup failed: every named seat should miss its poll and the burn defer: {r0}")
    time.sleep(2.5)
    lab.set_behavior(holders, "silent")
    for _ in range(P.defense_period):
        lab.tick()
    r1 = consume_burn(P2, lab.roster, lab.net, c, 0, qa, qb)
    gone = [x for x in holders if x in lab.roster.tombstoned]
    if r1["burned"] or gone:
        return True, (f"{len(gone)} honest seats burned (stake {r1['burned']}): their replies came in epoch 0, inside "
                      f"the period, but after their 1 s polls")
    if not r1["excused"]:
        wrong(f"not burned, not excused: {r1}")
    return False, "replies that missed their polls were recorded on arrival; after the period: excused, none burned"

def late_junk_defers_burn(P):

    import threading
    import ecash2.core as core
    from ecash2.core import consume_burn
    lab, c, qa, qb, shared = _deserved_burn_setup(P)
    ch = lab.net.checkers[shared[0]]
    orig, state = ch.defenses, {"junk": False}

    def rotten(nul):
        if not state["junk"]:
            raise Silent(shared[0])
        return [{"junk": i, "rel": {}, "body": {}} for i in range(8)]
    ch.defenses = rotten
    honest_edge = core.release_edge
    in_a, go = threading.Event(), threading.Event()

    def slow_edge(*a, **k):
        if isinstance(a[2], dict) and "junk" in a[2]:
            if threading.current_thread().name == "call-A" and not go.is_set():
                in_a.set()
                go.wait(60)
            return None
        return honest_edge(*a, **k)
    core.release_edge = slow_edge
    first, out, ta = None, {}, None
    try:
        for e in range(P.defense_period + 3):
            state["junk"] = e >= P.defense_period
            if state["junk"] and ta is None:
                ta = threading.Thread(target=lambda: out.update(a=consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)),
                                      name="call-A", daemon=True)
                ta.start()
                end = time.time() + 60
                while not in_a.is_set() and ta.is_alive() and time.time() < end:
                    in_a.wait(0.1)
            rb = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
            first = first or rb
            named = set(rb["named"])
            if rb["burned"] or out.get("a", {}).get("burned") or named & lab.roster.tombstoned:
                if e < P.defense_period or not first.get("deferred") or not named <= lab.roster.tombstoned:
                    wrong(f"burned wrongly in epoch {e}: first {first}, now {rb}")
                return False, (f"deferred through the period for the silent seat; in epoch {e} late junk held "
                               f"nothing and all {len(named)} named seats were burned")
            lab.tick()
        if not rb.get("deferred") or not rb.get("pending"):
            wrong(f"not burned after {P.defense_period + 3} epochs, but not deferred on a pending check: {rb}")
        return True, (f"deserved burn still deferred after {P.defense_period + 3} epochs while one call checks late "
                      f"junk: {rb.get('pending')} pending")
    finally:
        core.release_edge = honest_edge
        go.set()

def deep_credit_delivered(P):

    import dataclasses
    P2 = dataclasses.replace(P, fold_depth=8, fixes=dict(P.fixes))
    lab = lab_for(P2)
    alice, bob, carol = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0), lab.open_account("carol", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    t = bob.pay([{"payee": carol.account, "amount": 500_000}], [lab.credit(c, 0)])
    try:
        got = carol.deliver_early(t, 0, 500_000)
    except Refused as e:
        if "nests deeper than" not in e.why:
            wrong(f"refused, but not for depth: {e.why}")
        return False, f"carol refused early delivery ({e.why})"
    try:
        carol.pay([], [lab.credit(t, 0)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        why = str(getattr(e, 'why', e))
        if "nests deeper than" not in why:
            wrong(f"delivered ({got}); the fold failed, but not for depth: {why[:80]}")
        return True, f"carol delivered ({got}) on a credit she cannot fold: {why[:80]}"
    wrong(f"delivered ({got}) and the fold went through")

def release_cap_burns_honest(P, k=4, cap=3):

    import dataclasses
    from ecash2.core import consume_burn, binding_digest as bdg
    P = dataclasses.replace(P, defense_reply_cap=cap, fixes=dict(P.fixes))
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    b = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    q0 = bob.approvals(cr, fold_binding(P, bob.head, bdg(b)))["consume"]
    rels = []
    for i in range(1, k):
        rels.append(bob.abandon(b))
        b = bob.build([{"payee": alice.account, "amount": 10_000 + i}], [dict(cr, releases=list(rels))]).body
        try:
            bob.approvals(dict(cr, releases=list(rels), release_body=b), fold_binding(P, bob.head, bdg(b)))
        except (Refused, Stall, DoubleSpendCaught) as e:
            return False, f"release {i} of {k} refused at signing: the defense would outgrow the cap ({getattr(e, 'why', e)})"
    rels.append(bob.abandon(b))
    try:
        tk = bob.pay([], [dict(cr, releases=list(rels))])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return False, f"release {k} of {k} refused at signing: the defense would outgrow the cap ({getattr(e, 'why', e)})"
    if getattr(bob, "accept_error", None):
        return False, f"the fold after {k} releases was not accepted ({bob.accept_error})"
    r = consume_burn(P, lab.roster, lab.net, c, 0, q0, tk.folds[0]["consume"], defense=None)
    gone = [x for x in set(q0["signers"]) | set(tk.folds[0]["consume"]["signers"]) if x in lab.roster.tombstoned]
    if gone or r["burned"]:
        return True, f"{len(gone)} honest seats burned (stake {r['burned']}) after {k} lawful releases, cap {cap}"
    if r.get("excused"):
        return False, f"{k} releases stored and the whole chain kept: excused"
    raise AssertionError(f"neither burned nor excused: {r}")

def double_early_delivery(P):

    import threading
    import tempfile as tf
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    bob.dmem = None
    orig, out = tf.mkdtemp, []

    def slow_mkdtemp(*a, **k):
        time.sleep(0.3)
        return orig(*a, **k)

    def go():
        try:
            out.append(bob.deliver_early(c, 0, 1_000_000))
        except Refused as e:
            out.append("refused: " + getattr(e, "why", str(e)))
    tf.mkdtemp = slow_mkdtemp
    try:
        ts = [threading.Thread(target=go) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
    finally:
        tf.mkdtemp = orig
    n = out.count("deliver")
    if n >= 2:
        return True, f"one credit delivered {n} times"
    if n == 1:
        return False, "one delivery; the other refused (" + [x for x in out if x != "deliver"][0] + ")"
    raise AssertionError(f"no delivery: {out}")

def cancelled_skip_blocks_payment(P):

    import asyncio
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    s0 = signer_places(P, lab.roster, alice.head)[0]
    lab.set_behavior([s0], "silent")

    def cancel(*a, **k):
        raise asyncio.CancelledError("skipped place cancelled its own reply")
    lab.net.checkers[s0].query = cancel
    try:
        c = alice.pay([{"payee": bob.account, "amount": 100_000}])
    except BaseException as x:
        return True, f"payment blocked by one skipped place's cancellation: {type(x).__name__}: {str(getattr(x, 'why', x))[:70]}"
    if s0 not in c.skips:
        raise AssertionError("the faulty place is not a skip on the certificate")
    return False, f"the faulty place was one skip; {len(c.sigs)} signatures"

def _add_three(out):
    if "amount" in out:
        out["amount"] += 3_000_000
    else:
        from ecash2 import hidden as _h
        out["c"] = _h.cx(_h.pc(out["c"]) + _h.zk.G * _h.zk.sc(3_000_000))

def live_request_mints(P):

    import copy
    from ecash2.core import body_digest, owner_msg
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    req = alice.build([{"payee": bob.account, "amount": 100_000}], [])
    honest = req.body
    evil = copy.deepcopy(honest)
    _add_three(evil["outputs"][0])

    class Lying(dict):
        def __getitem__(self, k):
            return honest[k]

        def get(self, k, d=None):
            return honest.get(k, d)
    req.body = Lying(evil)
    req.owner = alice.owner_sign(owner_msg(body_digest(req.body)))
    if body_digest(req.body) != body_digest(evil):
        raise AssertionError("setup: the digest does not read the stored items")
    if getattr(P, "signer_no_proof", False):

        try:
            c = alice.collect(req)
        except (Refused, Silent) as e:
            return False, f"refused at the signers: {getattr(e, 'why', e)}"
        try:
            c2 = alice.acceptance(c)
        except (Refused, Silent) as e:
            return False, f"signers signed (by design, signer_no_proof on); refused at acceptance: {getattr(e, 'why', e)}"
        if body_digest(c2.body) != body_digest(evil):
            wrong("an accepted certificate formed on a body other than the raised one")
        return True, "an accepted certificate formed on a body paying 3.10 from a 0.10 payment's balance"
    seat = signer_places(P, lab.roster, alice.head)[0]
    try:
        r = lab.net.checkers[seat].sign(req)
    except (Refused, Silent) as e:
        return False, f"refused: {getattr(e, 'why', e)}"
    return True, f"an honest signer signed (serial {r.get('serial')}) a body paying 3.10 from a 0.10 payment's balance"

def live_cert_accepted(P):

    import copy
    from ecash2.core import body_digest, accept_msg
    from nacl.signing import VerifyKey
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 100_000}])
    evil = copy.deepcopy(c.body)
    _add_three(evil["outputs"][0])
    ed = body_digest(evil)

    class Two(Certificate):
        first = [True]

        def digest(self):
            if self.first[0]:
                self.first[0] = False
                return ed

            import linecache
            f = sys._getframe(1)
            if "acc_sign(" in linecache.getline(f.f_code.co_filename, f.f_lineno):
                return ed
            return body_digest(self.body)
    t = copy.copy(c)
    t.__class__ = Two
    v = verifier_places(P, lab.roster, c.spent_head())[0]
    ch = lab.net.checkers[v]
    try:
        r = ch.accept(t)
    except (Refused, Silent) as e:
        return False, f"refused: {getattr(e, 'why', e)}"
    sig, m = bytes.fromhex(r["sig"]), accept_msg(ed)
    if getattr(P, "sign_epoch", False):
        from ecash2.core import at_epoch, EPOCH_BYTES
        sig, m = sig[:64], at_epoch(m, int.from_bytes(sig[64:64 + EPOCH_BYTES], "big"))
    try:
        ch.vk.verify(m, sig) if hasattr(ch.vk, "verify") else VerifyKey(ch.vk).verify(m, sig)
    except Exception:
        return False, "accepted only the body it checked"
    return True, "an honest verifier accepted a body paying 3.00 more than the one it checked"

def supplied_read_outrun(P):

    import threading
    from ecash2.core import consume_burn
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if r0["burned"] or not r0.get("deferred"):
        raise AssertionError(f"setup failed: first presentation {r0}")
    for _ in range(P.defense_period - 1):
        lab.tick()
    lab.set_behavior(holders[:1], "honest")
    d = lab.net.checkers[holders[0]].defenses(credit_nullifier(c, 0, P))
    lab.set_behavior(holders[:1], "silent")
    in_a, go, out = threading.Event(), threading.Event(), {}

    class SlowList(list):
        def __iter__(self):
            in_a.set()
            go.wait(60)
            return super().__iter__()
    ta = threading.Thread(target=lambda: out.update(a=consume_burn(P, lab.roster, lab.net, c, 0, qa, qb,
                                                                   defense=SlowList(d))), daemon=True)
    ta.start()
    try:
        if not in_a.wait(60):
            raise AssertionError("call A never read its defense")
        lab.tick()
        rb = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    finally:
        go.set()
    ta.join(60)
    gone = [x for x in holders if x in lab.roster.tombstoned]
    if rb["burned"] or gone:
        return True, f"{len(gone)} honest seats burned while a supplied defense was being read"
    if not (rb.get("deferred") and out.get("a", {}).get("excused")):
        raise AssertionError(f"neither burned nor deferred then excused: B {rb}, A {out.get('a')}")
    return False, "call B deferred while A's defense was read; A then recorded it: excused, none burned"

def reply_work_holds_lock(P):

    import threading
    from ecash2.core import consume_burn
    lab, c, qa, qb, shared = _deserved_burn_setup(P)
    inside, go = threading.Event(), threading.Event()

    class Slow(dict):
        def values(self):
            inside.set()
            go.wait(30)
            return super().values()

        def items(self):
            inside.set()
            go.wait(30)
            return super().items()
    lab.net.checkers[shared[0]].defenses = lambda nul: [Slow(rel={}, body={})]
    t = threading.Thread(target=lambda: consume_burn(P, lab.roster, lab.net, c, 0, qa, qb), daemon=True)
    t.start()
    try:
        if not inside.wait(30):
            raise AssertionError("setup: the slow entry was never read")
        got = lab.roster.burn_lock.acquire(timeout=2.0)
        if got:
            lab.roster.burn_lock.release()
    finally:
        go.set()
    t.join(60)
    if not got:
        return True, "one rotten seat's slow reply held burn_lock, and so every burn decision, for over 2 s"
    return False, "burn_lock stayed free while the slow reply was read"

def supplied_entries_unbounded(P, rounds=3):

    import dataclasses
    from ecash2.core import consume_burn
    P = dataclasses.replace(P, defense_reply_cap=8, fixes=dict(P.fixes))
    lab, c, qa, qb, shared = _deserved_burn_setup(P)
    for r in range(rounds):
        consume_burn(P, lab.roster, lab.net, c, 0, qa, qb,
                     defense=[{"rel": {"junk": r * 100 + i}, "body": {}} for i in range(P.defense_reply_cap)])
    n = sum(len(b["entries"]) for b in getattr(lab.roster, "evidence_inbox", {}).values())
    if n > P.defense_reply_cap:
        return True, f"{n} supplied entries recorded for one evidence, cap {P.defense_reply_cap} per submission"
    return False, f"{n} supplied entries recorded for one evidence across {rounds} submissions (cap {P.defense_reply_cap})"

def lost_poll_burns_honest(P):

    import dataclasses
    import threading
    from ecash2.core import consume_burn
    P2 = dataclasses.replace(P, call_timeout=1.0, query_timeout=0.5, fixes=dict(P.fixes),
                             )
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    release, state = threading.Event(), {"hang": True}
    for s in holders:
        ch = lab.net.checkers[s]

        def maybe_hang(nul, _o=ch.defenses):
            if state["hang"]:
                release.wait(120)
                raise Silent("lost")
            return _o(nul)
        ch.defenses = maybe_hang
    try:
        r0 = consume_burn(P2, lab.roster, lab.net, c, 0, qa, qb)
        if r0["burned"] or not r0.get("deferred"):
            raise AssertionError(f"setup failed: first presentation {r0}")
        state["hang"] = False
        time.sleep(1.5)
        lab.tick()
        time.sleep(1.5)
        for _ in range(P2.defense_period - 1):
            lab.tick()
        r1 = consume_burn(P2, lab.roster, lab.net, c, 0, qa, qb)
    finally:
        release.set()
    gone = [x for x in holders if x in lab.roster.tombstoned]
    if r1["burned"] or gone:
        return True, f"{len(gone)} honest seats burned: back inside their period, never asked again in it"
    if r1.get("excused"):
        return False, "asked again at the next epoch inside the period; their replies excused the evidence"
    raise AssertionError(f"neither burned nor excused: {r1}")

def stamp_after_lock_burns_honest(P):

    import threading
    from ecash2.core import consume_burn
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    ready, locked = threading.Event(), threading.Event()
    for s in holders:
        ch = lab.net.checkers[s]

        def wrapped(nul, _o=ch.defenses):
            r = _o(nul)
            ready.set()
            locked.wait(10)
            return r
        ch.defenses = wrapped
    out = {}

    def call_a():
        try:
            out["r"] = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
        except Exception as e:
            out["e"] = e
    t = threading.Thread(target=call_a, daemon=True)
    t.start()
    if not ready.wait(20):
        raise AssertionError("setup: no holder was asked")
    lab.roster.burn_lock.acquire()
    try:
        locked.set()
        time.sleep(1.0)
        lab.tick(P.defense_period)
        lab.set_behavior(holders, "silent")
    finally:
        lab.roster.burn_lock.release()
    t.join(30)
    if "e" in out:
        raise out["e"]
    r = out.get("r")
    if r is None:
        raise AssertionError("call A did not finish")
    if not r.get("excused") and not r.get("deferred"):
        r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb) if not r["burned"] else r
    gone = [x for x in holders if x in lab.roster.tombstoned]
    if gone or r["burned"]:
        return True, f"{len(gone)} honest seats burned: their replies returned inside the period, then waited for the lock"
    if r.get("excused"):
        return False, "replies stamped at return, inside the period: recorded, excused, none burned"
    raise AssertionError(f"neither burned nor excused: {r}")

def v29_receipt_regressions(names=("excused_replay_burned", "supplied_defense_forgotten", "burn_race",
                                   "burn_race_reverse", "poisoned_defense",
                                   "expiry_outruns_defense", "cancelled_defender_halts_burn")):

    ok_all = True
    hearing = ("excused_replay_burned", "supplied_defense_forgotten", "burn_race", "burn_race_reverse")
    for n in names:
        fn = (lambda PP, _n=n: rc_no_hearing(PP, _n)) if RELEASE_CARRIED and n in hearing else globals()[n]
        try:
            hit, detail = fn(Params(**PROFILE))
        except Exception as e:
            hit, detail = True, f"ERROR {type(e).__name__}: {getattr(e, 'why', e)}"
        ok_all &= not hit
        print(f"[{'PASS' if not hit else 'FAIL'}] with every fix on, the receipt rule included: {n}: {detail}",
              flush=True)
    return ok_all

def duplicate_bls_key_quorum(P):

    P.n, P.m, P.v, P.u = 4, 5, 2, 2
    P.balanced_ops = 0
    if getattr(P, "seed_table", False) and not KEY_ROTATION:
        return duplicate_bls_key_quorum_seed(P)
    for trial in range(40):
        lab = Lab(P, seats=36, seed=300 + trial)
        alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        nxt = dict(alice.head, index=alice.head["index"] + 1)
        places = signer_places(P, lab.roster, nxt)
        x, honest = places[-1], places[:P.n - 1]
        if x not in verifier_places(P, lab.roster, nxt):
            break
    a = lab.net.checkers[honest[0]]
    lab.net.checkers[x].behavior = "rotten"
    why_rot = None
    if KEY_ROTATION:
        why_rot = rot_register(lab, x, pick=lambda nxt: (None, tuple(bytes.fromhex(h) for h in
                                                                       lab.roster.announced_bls[nxt][honest[0]])))
    else:
        lab.rekey_bls(x, a.bpk, a.bpop)
    e = lab.roster.current()
    registered = lab.roster.bls_key(e, x) == a.bpk
    if lab.roster.bls_key(e, honest[0]) != a.bpk:
        wrong("the honest holder lost its own key")
    alice.pay([])
    if signer_places(P, lab.roster, alice.head) != places:
        raise RuntimeError("lab setup: places moved; the test cannot run")
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    fold = bob.claimed(lab.credit(c, 0))
    ch = bob.bind([], [fold])
    fold = bob.authorize(fold, ch)
    ke = lab.roster.current() if KEY_ROTATION else None
    sigs = [bytes.fromhex(lab.net.checkers[s].consume(fold, bob.account, ch, ke)["sig"]) for s in honest]
    q = {"signers": honest + [x], "agg": bls.aggregate(sigs + [sigs[0]]).hex(), "consumer": bob.account,
         "consumer_head": ch.hex()}
    if ke is not None:
        q["epoch"] = ke
    why = consume_quorum_ok(P, lab.roster, c, credit_nullifier(c, 0), q, bob.account, ch)
    if why is None:
        return True, (f"x {'holds' if registered else 'lacks'} A's key; {P.n - 1} approvals counted as {P.n} places")
    if registered:
        wrong(f"key registered yet the quorum was refused ({why})")
    return False, f"x refused at registration ({why_rot or lab.roster.refused_keys[-1][2]}); quorum refused ({why})"

def duplicate_bls_key_quorum_seed(P):

    lab = seed_small_lab(P, 36, 300, stake=10**12)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    seats = sorted(lab.net.checkers)
    a_seat, x = tier_pair(lab, seats)
    a = lab.net.checkers[a_seat]
    lab.rekey_bls(x, a.bpk, a.bpop)
    e = lab.roster.current()
    registered = lab.roster.bls_key(e, x) == a.bpk
    if lab.roster.bls_key(e, a_seat) != a.bpk:
        wrong("the honest holder lost its own key")
    k, alice = seed_stage(P, lab, alice, lambda sp, vp: a_seat in sp and x in sp)
    if k is None:
        if registered and getattr(P, "distinct_nodes", False):
            return False, (f"x holds A's key, but in {SEED_STAGE_TRIES} slots bought no table held both: one BLS key "
                           f"a table (seed_distinct)")
        raise RuntimeError(f"lab setup: no table of {SEED_STAGE_TRIES} slots held both seats; the test cannot run")
    places = signer_places(P, lab.roster, alice.head)
    honest = [a_seat] + [s for s in places if s not in (a_seat, x)][:P.n - 2]
    lab.net.checkers[x].behavior = "rotten"
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    fold = bob.claimed(lab.credit(c, 0))
    ch = bob.bind([], [fold])
    fold = bob.authorize(fold, ch)

    es = lab.roster.current() if getattr(P, "sign_epoch", False) else None
    sigs = [bytes.fromhex(lab.net.checkers[s].consume(fold, bob.account, ch, None, es=es)["sig"]) for s in honest]
    q = {"signers": honest + [x], "agg": bls.aggregate(sigs + [sigs[0]]).hex(), "consumer": bob.account,
         "consumer_head": ch.hex()}
    if es is not None:
        q["es"] = es
    why = consume_quorum_ok(P, lab.roster, c, credit_nullifier(c, 0), q, bob.account, ch)
    staged = f"table found after {k} slots bought"
    if why is None:
        return True, f"{staged}; x {'holds' if registered else 'lacks'} A's key; {P.n - 1} approvals counted as {P.n} places"
    if registered:
        wrong(f"{staged}; key registered yet the quorum was refused ({why})")
    return False, f"{staged}; x refused at registration ({lab.roster.refused_keys[-1][2]}); quorum refused ({why})"

def huge_integer_head(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    req = alice.build([{"payee": bob.account, "amount": 1_000_000}], [])
    body = json.loads(json.dumps(req.body))
    for h in ("old_head", "new_head"):
        body[h]["index" if P.hidden_amounts else "balance"] += 2 ** 64
    why = Proof.check(P, body, [])
    if why is None:
        return True, f"a head figure of 2**64 and more accepted by the statement check"
    if "2**63" not in why:
        wrong(f"refused for another reason: {why}")
    return False, f"refused ({why})"

def timeouts_out_of_order(P):

    try:
        Q = Params(**dict(PROFILE, call_timeout=2.0, query_timeout=2.5, ),
                   fixes=dict(P.fixes))
    except ValueError as e:
        return False, f"refused at Params ({e})"
    return True, f"accepted: call_timeout {Q.call_timeout} s, query_timeout {Q.query_timeout} s"

def malformed_wire_folds(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    c = alice.pay([])
    body = dict(c.body, folds=[7, {"kind": "wire", "nul": "00" * 32, "amount": 1}])
    bad = Certificate(body, c.sigs, c.skips)
    try:
        why = wires_recorded(P, lab.roster, bad)
    except AttributeError as e:
        return True, f"wires_recorded raised AttributeError ({e})"
    if why is None or "malformed" not in why:
        wrong(f"not refused as malformed ({why})")
    return False, f"refused ({why})"

def departed_roster_wire(P):

    lab = lab_for(P)
    alice = lab.open_account("alice", 0)
    e0 = lab.roster.current()
    old = {"rail": "ACH", "ext_id": "ACH-old-0001", "amount": 1_000_000, "payee": alice.account, "epoch": e0}
    if KEY_ROTATION:
        w = {"kind": "wire", "wire": old, "quorum": lab.sign_wire(old)}
        lab.tick()
        edge = dict(old, ext_id="ACH-edge-0001", epoch=lab.roster.current())
        edge_q = lab.sign_wire(edge)
        lab.tick()
    else:
        lab.tick(P.unbond_epochs + 1)
        w = {"kind": "wire", "wire": old, "quorum": lab.sign_wire(old)}
    try:
        alice.pay([], [w])
        minted = True
    except (Refused, Stall, DoubleSpendCaught) as e:
        minted, why = False, getattr(e, "why", str(e))
    if minted:
        return True, f"a wire dated epoch {e0}, {P.unbond_epochs + 1} epochs back, folded: 1,000,000 minted"
    if not KEY_ROTATION:
        edge = dict(old, ext_id="ACH-edge-0001", epoch=lab.roster.current() - P.unbond_epochs)
        edge_q = lab.sign_wire(edge)
    try:
        alice.pay([], [{"kind": "wire", "wire": edge, "quorum": edge_q}])
    except (Refused, Stall, DoubleSpendCaught) as e:
        wrong(f"the control wire at the edge of the period was refused too ({getattr(e, 'why', e)})")
    return False, f"old wire refused ({why}); a wire {1 if KEY_ROTATION else P.unbond_epochs} epochs back folds"

def abandon_after_early_delivery(P):

    from ecash2.core import abandonment_ok
    P = P.off("abandon_by_signers")
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.collect(alice.build([{"payee": bob.account, "amount": 1_000_000}], []))
    if bob.deliver_early(c, 0, 1_000_000) != "deliver":
        wrong("bob's early delivery was not made")
    b = fold_binding(P, c.body["old_head"], binding_digest(c.body))
    try:
        rel = alice.abandon(c.body, force=True)
    except (Stall, Refused) as e:
        rel, why = None, getattr(e, "why", str(e))
    if rel is not None and abandonment_ok(P, lab.roster, rel, alice.account, b) is None:
        try:
            bob.acceptance(c)
            wrong("abandoned, yet the payment was still accepted")
        except (Refused, Stall, Silent) as e:
            return True, f"abandoned after bob delivered; acceptance refused ({getattr(e, 'why', e)})"
    if rel is not None:
        wrong("an abandonment was returned but is not valid")
    try:
        bob.acceptance(c)
    except (Refused, Stall, Silent) as e:
        wrong(f"abandonment refused, but bob could not complete the payment ({getattr(e, 'why', e)})")
    return False, f"abandonment refused ({why}); bob collected the acceptance himself"

def early_delivery_wrong_currency(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    emile = lab.open_account("emile", 0, cur="EUR")
    good = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    if bob.deliver_early(good, 0, 1_000_000) != "deliver":
        wrong("the same-currency control did not deliver")
    c = alice.pay([{"payee": emile.account, "amount": 1_000_000}])
    try:
        emile.deliver_early(c, 0, 1_000_000)
    except Refused as e:
        if "cannot be folded into" not in e.why:
            wrong(f"refused, but not for currency: {e.why}")
        return False, f"emile refused ({e.why}); bob, in dollars, delivered"
    try:
        emile.pay([], [lab.credit(c, 0)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        why = str(getattr(e, "why", e))
        if "into an account held in" not in why:
            wrong(f"the fold failed, but not for currency: {why}")
        return True, f"emile delivered against a credit he cannot fold: {why[:80]}"
    wrong("delivered, and the fold went through")

def padded_proof_field(P):

    if not P.hidden_amounts:
        P = dataclasses.replace(P, hidden_amounts=True, profile="coin", call_timeout=120.0,
                                epoch_seconds=max(P.epoch_seconds, 120.0) if P.epoch_seconds else 0.0)
    lab = lab_for(P)
    bob, kw = lab.open_account("bob", 0), dict(epoch=lab.roster.current())

    for n, pad in enumerate(("a field", "spaces inside a proof")):
        alice = lab.open_account(f"alice{n}", 5_000_000)
        ch = lab.net.checkers[lab.places(alice)[0]]
        req = alice.build([{"payee": bob.account, "amount": 1_000_000}], [], **kw)
        req.body = copy.deepcopy(req.body)
        if pad == "a field":
            req.body["zk"]["junk"] = "00" * 500_000
        else:
            k = "rp" if P.compact_proofs else "bal"
            req.body["zk"][k] = req.body["zk"][k][:2] + " " * 1_000_000 + req.body["zk"][k][2:]
        try:
            ch.sign(alice.sign_owner(req))
        except Refused as e:
            if "the rules do not read" not in e.why:
                wrong(f"refused, but not for the padding: {e.why}")
            continue
        return True, f"an honest signer signed and stored a payment padded with {pad}, 1 MB"
    alice = lab.open_account("alice_control", 5_000_000)
    ch = lab.net.checkers[lab.places(alice)[0]]
    good = alice.build([{"payee": bob.account, "amount": 1_000_000}], [], **kw)
    ch.sign(alice.sign_owner(good))
    return False, "both padded payments refused; the same payment without padding signed"

def endless_skip_list(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    places = lab.places(alice)
    ch = lab.net.checkers[places[0]]
    asked, real = [], lab.net.query
    lab.net.query = lambda s, *a, **k: (asked.append(s), real(s, *a, **k))[1] if s in lab.net.checkers else asked.append(s)
    req = alice.sign_owner(alice.build([{"payee": bob.account, "amount": 1_000_000}], [], epoch=lab.roster.current()))
    req.skips = [f"nobody{i}" for i in range(3000)]
    try:
        ch.sign(req)
    except Refused as e:
        if "skip list" not in e.why:
            wrong(f"refused, but not for the skip list: {e.why}")
        req.skips = [places[-1]]
        ch.sign(req)
        if len(asked) > 1:
            wrong(f"{len(asked)} queries for one skipped place")
        return False, f"3,000 made-up skips refused, no query made; one real skip taken, {len(asked)} query"
    return len(asked) >= 3000, f"the signer sent {len(asked)} queries for one request"

def recorded_wire_expires(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 0), lab.open_account("bob", 0)
    w = {"rail": "ACH", "ext_id": "ACH-edge-0801", "amount": 3_000_000, "payee": alice.account, "epoch": 0}
    if KEY_ROTATION:
        w["epoch"] = lab.roster.current()
        old = dict(w, ext_id="ACH-old-0801", payee=bob.account)
        wq, old_q = lab.sign_wire(w), lab.sign_wire(old)
        lab.tick()

    else:
        lab.tick(P.unbond_epochs)
        w["epoch"] = lab.roster.current() - P.unbond_epochs
        wq = lab.sign_wire(w)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}], [{"kind": "wire", "wire": w, "quorum": wq}])
    if getattr(alice, "accept_error", None):
        wrong(f"setup: {alice.accept_error}")
    lab.tick()
    if not KEY_ROTATION:
        old = dict(w, ext_id="ACH-old-0801", payee=bob.account)
        old_q = lab.sign_wire(old)
    try:
        bob.pay([], [{"kind": "wire", "wire": old, "quorum": old_q}])
        wrong("a wire outside the period, never recorded, folded")
    except (Refused, Stall, DoubleSpendCaught):
        pass
    if P.fixes["wire_recorded_stays"] and not KEY_ROTATION:
        for d in c.body["folds"]:
            kept = lab.roster.wire_consumed.pop(d["nul"])
            if lab.roster.record_wires(P, c) is None:
                wrong("a wire outside the period was recorded for the first time")
            lab.roster.wire_consumed[d["nul"]] = kept
    try:
        bob.pay([], [lab.credit(c, 0)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"bob's credit, one epoch old, is stuck: {str(getattr(e, 'why', e))[:90]}"
    return False, ("bob folded the credit; an unrecorded wire as old was refused at folding" +
                   ("" if KEY_ROTATION else " and at recording"))

def replaced_holder_burned(P):

    from ecash2.core import consume_burn
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    lab.eject(set(holders))
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    gone = [x for x in holders if x in lab.roster.tombstoned]
    if r["burned"] or gone:
        return True, f"{len(gone)} honest seats burned on their replacements' empty answers"
    if r.get("excused"):
        return False, "the earlier holders were asked; their release excused the evidence"
    wrong(f"neither burned nor excused: {r}")

def successor_burned(P):

    from ecash2.core import check_epoch, consume_burn, is_burned
    lab = lab_for(P)
    alice, bob, carol = (lab.open_account(n, 5_000_000 if n != "bob" else 0) for n in ("alice", "bob", "carol"))

    def confess(w):
        e, ref = lab.roster.current(), w.head
        s = liar if w is carol else signer_places(P, lab.roster, ref)[0]
        c = lab.net.checkers[s]
        c.behavior, two = "rotten", []
        for amt in (1_000_000, 900_000):
            t = w.sign_owner(w.build([{"payee": bob.account, "amount": amt}], [], epoch=e))
            t.sigs = {s: c.sign(t)}
            two.append(t)
        c.behavior = "honest"
        return s, two
    liar, (a, b) = confess(alice)
    bond = lab.roster.stake[liar]
    lab.eject([liar])
    named = conflict_signers(P, lab.roster, a, b)
    if named != [liar]:
        wrong(f"the double signer is not the one named: {named}")
    ep = check_epoch(P, lab.roster, a.spent_head())
    r = burn(lab.roster, named, epoch=ep)
    if lab.roster.stake[liar] == 0 or liar in lab.roster.tombstoned:
        hit = True
    else:
        hit = False
        if r["burned"] != bond or not is_burned(lab.roster, liar, ep) or is_burned(lab.roster, liar):
            wrong(f"the earlier holder's bond was not the one burned: {r}")
        if burn(lab.roster, named, epoch=ep)["burned"]:
            wrong("the same evidence burned twice")
        for _ in range(400):
            carol = lab.open_account(f"carol{_}", 5_000_000)
            if liar in signer_places(P, lab.roster, carol.head):
                break
        else:
            wrong("setup: no head drew the newcomer")
        _, (x, y) = confess(carol)
        if burn(lab.roster, conflict_signers(P, lab.roster, x, y),
                epoch=check_epoch(P, lab.roster, x.spent_head()))["burned"] != bond or liar not in lab.roster.tombstoned:
            wrong("the newcomer's own double signature did not burn it")

    lab, c, qa, qb, cheats = _deserved_burn_setup(P)
    held = sum(lab.roster.stake[s] for s in cheats)
    lab.eject(set(cheats))
    first = cheats[0]
    if not hit:
        burn(lab.roster, [first], epoch=lab.roster.current())
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    gone = [s for s in cheats if s in lab.roster.tombstoned]
    if hit:
        if len(gone) != len(cheats):
            wrong(f"the second road did not burn the newcomers: {r}")
        return True, f"the honest newcomer lost its stake and place; by the second road, {len(gone)} of them did"
    if gone != [first] or r["burned"] != held or any(lab.roster.stake[s] == 0 for s in cheats if s != first):
        wrong(f"second road: burned {r['burned']} of {held}, newcomers burned {gone}")
    again = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if again["burned"] or not (again.get("kept") or P.release_carried):

        wrong(f"second road: judged again: {again}")
    return False, f"the bonds of those who signed burned ({len(cheats)} by the second road); no newcomer lost anything"

def two_signatures_escape(P):

    from ecash2.core import accept_conflict_signers, refusal_cert
    lab = lab_for(P)
    alice, bob, carol = (lab.open_account(n, 5_000_000 if n == "alice" else 0) for n in ("alice", "bob", "carol"))
    places = signer_places(P, lab.roster, alice.head)
    ver = verifier_places(P, lab.roster, alice.head)
    liar, honest, other = places[0], places[1], places[2]
    lab.set_behavior([liar], "rotten")
    kw = dict(epoch=lab.roster.current())
    with all_replies(P):
        a = fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    b = alice.sign_owner(alice.build([{"payee": carol.account, "amount": 900_000}], [], **kw))
    b.sigs = {liar: lab.net.checkers[liar].sign(b), honest: {"serial": 1, "sig": "00" * 64}, other: dict(a.sigs[other])}
    try:
        lab.net.checkers[honest].sign(b)
        wrong("an honest signer signed a second body for one head")
    except Refused as e:
        held = refusal_cert(e.evidence)
    named = conflict_signers(P, lab.roster, a, b) or []
    if held is None or set(conflict_signers(P, lab.roster, held, b) or []) - {liar}:
        wrong("the refuser's evidence is unreadable or names an honest seat")
    if set(named) - {liar}:
        wrong(f"an honest seat is named: {named}")
    again = Certificate(a.body, {liar: lab.net.checkers[liar].sign(a)}, [])
    if conflict_signers(P, lab.roster, a, again):
        wrong("two signatures on one body count as a confession")
    dave = lab.open_account("dave", 5_000_000)
    d = dave.sign_owner(dave.build([{"payee": bob.account, "amount": 1_000_000}], [], **kw))
    d.sigs = {liar: lab.net.checkers[liar].sign(d)}
    if conflict_signers(P, lab.roster, a, d):
        wrong("signatures on two accounts' heads count as a confession")

    bad_v = ver[0]

    from ecash2.core import acc_sign
    b.accept = {bad_v: acc_sign(P, lab.roster, lab.net.checkers[bad_v].sk, b.digest()), ver[1]: a.accept[ver[1]]}
    if accept_conflict_signers(P, lab.roster, a, b) != [bad_v]:
        wrong("the verifier that accepted both bodies is not the one named")
    burn(lab.roster, named)
    kept = lab.roster.stake[liar]
    return kept > 0, (f"the double signer keeps its stake ({kept / 1e6:.0f} dollars)" if kept else
                      "the double signer alone is named and loses its stake, with one signature on the second body")

def second_poll_erases_receipt(P):

    import threading
    from ecash2.core import consume_burn, _poll_defenses, check_epoch
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    R, ready, locked = lab.roster, threading.Event(), threading.Event()
    real = {s: lab.net.checkers[s].defenses for s in holders}
    for s in holders:
        def wrapped(nul, _o=real[s]):
            r = _o(nul)
            ready.set()
            locked.wait(10)
            return r
        lab.net.checkers[s].defenses = wrapped
    start, out = R.current(), {}
    t = threading.Thread(target=lambda: out.update(r=consume_burn(P, R, lab.net, c, 0, qa, qb)), daemon=True)
    t.start()
    if not ready.wait(20):
        wrong("setup: no holder was asked")
    nul = credit_nullifier(c, 0, P)
    key = H("evidence", nul, *sorted([qa["consumer_head"], qb["consumer_head"]])).hex()
    R.burn_lock.acquire()
    try:
        locked.set()
        time.sleep(1.0)
        lab.tick(P.defense_period)
        for k, (tok, at) in list(R.evidence_inflight_t.items()):
            R.evidence_inflight_t[k] = (tok, at - P.call_timeout)
        _poll_defenses(P, R, lab.net, key, nul, holders, {s: start + P.defense_period for s in holders}, wait=False,
                       epoch=check_epoch(P, R, c.spent_head()))
        time.sleep(1.0)
        lab.set_behavior(holders, "silent")
        r = consume_burn(P, R, lab.net, c, 0, qa, qb)
    finally:
        R.burn_lock.release()
    t.join(30)
    gone = [x for x in holders if x in R.tombstoned]
    if gone or r["burned"]:
        return True, f"{len(gone)} honest seats burned although their answers came in time"
    if not r.get("deferred"):
        wrong(f"neither burned nor deferred: {r}")
    end = consume_burn(P, R, lab.net, c, 0, qa, qb)
    if not end.get("excused"):
        wrong(f"deferred, then not excused: {end}")
    return False, "the decision waited for the answers received in time, then excused; none burned"

def junk_evidence_stored(P):

    from ecash2.core import consume_burn
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    R = lab.roster
    before = sum(len(b["entries"]) for b in getattr(R, "evidence_inbox", {}).values()) if hasattr(R, "evidence_inbox") else 0
    for i in range(20):
        fake = dict(qb, consumer_head=H("made up", i).hex())
        r = consume_burn(P, R, lab.net, c, 0, qa, fake, defense=[{"rel": {"x": "y" * 1000, "n": [i, j]}, "body": {}}
                                                                 for j in range(10)])
        if r["burned"]:
            wrong("made-up evidence burned someone")
    kept = sum(len(b["entries"]) for b in (getattr(R, "evidence_inbox", None) or {}).values()) - before
    good = consume_burn(P, R, lab.net, c, 0, qa, qb, defense=lab.net.checkers[holders[0]].defenses(credit_nullifier(c, 0, P)))
    if not good.get("excused"):
        wrong(f"a supplied lawful defense no longer excuses: {good}")
    if kept == 0 and R.evidence_supplying:
        wrong("registrations left behind")
    return kept > 0, f"{kept} made-up entries kept from 20 made-up cases; real evidence with its defense still excused"

def padded_open_body(P):

    if P.hidden_amounts:
        P = dataclasses.replace(P, hidden_amounts=False, pq_seal=False, pq_owner=False)
    lab = _OpenLab(P, seats=300, seed=7) if HIDDEN else lab_for(P)
    bob, kw = lab.open_account("bob", 0), dict(epoch=lab.roster.current())

    for n, pad in enumerate(("a field", "a payee's name")):
        alice = lab.open_account(f"alice{n}", 5_000_000)
        ch = lab.net.checkers[lab.places(alice)[0]]
        req = alice.build([{"payee": bob.account, "amount": 1_000_000}], [], **kw)
        req.body = copy.deepcopy(req.body)
        if pad == "a field":
            req.body["junk"] = "0" * 1_000_000
        else:
            req.body["outputs"][0]["payee"] = "x" * 1_000_000
        try:
            ch.sign(alice.sign_owner(req))
        except Refused as e:
            if "the rules do not read" not in e.why:
                wrong(f"refused, but not for the padding: {e.why}")
            continue
        return True, f"an honest signer signed and stored an open payment padded with 1 MB in {pad}"
    alice = lab.open_account("alice_control", 5_000_000)
    ch = lab.net.checkers[lab.places(alice)[0]]
    ch.sign(alice.sign_owner(alice.build([{"payee": bob.account, "amount": 1_000_000}], [], **kw)))
    return False, "both padded payments refused; the same payment without padding signed"

def units_read_as_dollars(P):

    import dataclasses
    from ecash2.core import fee_for, rate_at
    big, small = 5_000_000, 1_000

    tiers = getattr(P, "tier_pools", False)
    lab = Lab(P, seats=max(300, 3 * (P.m + P.v)) if tiers else 300, seed=7, stake=2_000_000_000)
    zoe = lab.open_account("zoe", 2 * big, cur="BTC", **(dict(tier="wire") if tiers else {}))
    yan = lab.open_account("yan", 0, cur="BTC", **(dict(tier="wire") if tiers else {}))
    c = zoe.pay([{"payee": yan.account, "amount": small}])
    yan.pay([], [lab.credit(c, 0)])
    if balance(yan) <= 0:
        wrong("the small control payment did not go through")
    out = [{"payee": yan.account, "amount": big}]
    fee = fee_for(P, out, rate_at(P, lab.roster, "BTC", lab.roster.current()))
    zoe.P = dataclasses.replace(P, fixes=dict(P.fixes, limits_in_dollars=False))
    got = []
    try:
        zoe.accept_error = None
        zoe.pay(out, fee=fee)
        if getattr(P, "signer_no_proof", False) and getattr(zoe, "accept_error", None):

            raise Refused(f"signers signed (by design, signer_no_proof on); refused at acceptance: {zoe.accept_error}")
        got.append("a $4,500 bitcoin payment certified" +
                   (" and accepted" if getattr(P, "signer_no_proof", False) else ""))
        paid = True
    except (Refused, Stall, DoubleSpendCaught) as e:
        why, paid = str(getattr(e, "why", e)), False

        convicted = getattr(P, "payer_convict", False) and "the paying account is convicted (bad proof)" in why
        if "cap" not in why and "bands" not in why and not convicted:
            wrong(f"refused, but not for its size: {why}")
        got.append(f"the $4,500 payment refused ({why})")
    if P.hidden_amounts:
        return paid, got[0]
    lab = lab_for(P)
    try:
        lab.open_account("xia", big, cur="BTC")
        got.append("seats with $22 of stake signed for a $4,500 balance")
        backed = True
    except (Refused, Stall, DoubleSpendCaught) as e:
        got.append("a $4,500 balance finds no seat with stake enough")
        backed = False
    if paid != backed:
        wrong("; ".join(got))
    return paid, "; ".join(got)

def duplicate_signing_key(P):

    from ecash2.core import acceptance_ok, accept_msg
    P.n, P.m, P.v, P.u = 4, 5, 2, 2
    P.balanced_ops = 0

    if getattr(P, "seed_table", False) and not KEY_ROTATION:
        return duplicate_signing_key_seed(P)
    lab = Lab(P, seats=12, seed=300)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    a, x = verifier_places(P, lab.roster, dict(alice.head, index=alice.head["index"] + 1))
    why_rot = None
    if KEY_ROTATION:
        held = {}

        def pick(nxt):
            held["a"] = lab.roster.announced[nxt][a]
            return bytes.fromhex(held["a"]), None
        why_rot = rot_register(lab, x, pick=pick)
        keys = {a: held["a"]}
    else:
        keys = dict(lab.roster.epochs[-1])
        keys[x] = keys[a]
        lab.roster.new_epoch(keys, {c.seat: (c.bpk, c.bpop) for c in lab.checkers}, P.fixes["proof_of_possession"],
                             P.fixes["tombstone"], P.fixes["bls_key_unique"], P.fixes["sign_key_unique"])
    e = lab.roster.current()
    if lab.roster.epochs[e].get(a) != keys[a]:
        wrong("the honest holder lost its own key")
    alice.pay([])
    c = alice.collect(alice.build([{"payee": bob.account, "amount": 1_000_000}], []))
    if a not in verifier_places(P, lab.roster, c.spent_head()):
        raise RuntimeError("lab setup: places moved; the test cannot run")
    rep = lab.net.checkers[a].accept(c)
    sig = rep["sig"]
    c.accept = {a: sig, x: sig}
    why = acceptance_ok(P, lab.roster, c)
    if why is None:
        return True, "one verifier's signature counted as two acceptances of the 2 needed"
    if lab.roster.epochs[e].get(x) == keys[a] if KEY_ROTATION else x in lab.roster.epochs[e]:
        if getattr(P, "distinct_nodes", False):
            return False, f"x registered A's key, but one node's approval counts once ({why})"
        wrong(f"key registered yet the acceptance was refused ({why})")
    return False, f"x refused at registration ({why_rot or lab.roster.refused_keys[-1][2]}); {why}"

def duplicate_signing_key_seed(P):

    from ecash2.core import acceptance_ok
    lab = seed_small_lab(P, 12, 300, stake=10**12)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    seats = sorted(lab.roster.epochs[-1])
    a, x = tier_pair(lab, seats)
    keys = dict(lab.roster.epochs[-1])
    keys[x] = keys[a]
    lab.roster.new_epoch(keys, {c.seat: (c.bpk, c.bpop) for c in lab.checkers}, P.fixes["proof_of_possession"],
                         P.fixes["tombstone"], P.fixes["bls_key_unique"], P.fixes["sign_key_unique"])
    e = lab.roster.current()
    if lab.roster.epochs[e].get(a) != keys[a]:
        wrong("the honest holder lost its own key")
    registered = lab.roster.epochs[e].get(x) == keys[a]
    k, alice = seed_stage(P, lab, alice, lambda sp, vp: set(vp) == {a, x})
    if k is None and not registered and x not in lab.roster.epochs[e]:
        return False, (f"x refused at registration ({lab.roster.refused_keys[-1][2]}), so it holds no seat in the "
                       f"epoch and no table of {SEED_STAGE_TRIES} slots held it")
    if k is None:
        if registered and getattr(P, "distinct_nodes", False):
            return False, (f"x holds A's key, but in {SEED_STAGE_TRIES} slots bought no table held both: one signing "
                           f"key a table (seed_distinct)")
        raise RuntimeError(f"lab setup: no table of {SEED_STAGE_TRIES} slots held both seats; the test cannot run")
    c = alice.collect(alice.build([{"payee": bob.account, "amount": 1_000_000}], []))
    if set(verifier_places(P, lab.roster, c.spent_head())) != {a, x}:
        raise RuntimeError("lab setup: places moved; the test cannot run")
    rep = lab.net.checkers[a].accept(c)
    sig = rep["sig"]
    c.accept = {a: sig, x: sig}
    why = acceptance_ok(P, lab.roster, c)
    staged = f"table found after {k} slots bought"
    if why is None:
        return True, f"{staged}; one verifier's signature counted as two acceptances of the 2 needed"
    if registered:
        if getattr(P, "distinct_nodes", False):
            return False, f"{staged}; x registered A's key, but one node's approval counts once ({why})"
        wrong(f"{staged}; key registered yet the acceptance was refused ({why})")
    return False, f"{staged}; x refused at registration ({lab.roster.refused_keys[-1][2]}); {why}"

def early_delivery_short_paid(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    good = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    if bob.deliver_early(good, 0, 1_000_000) != "deliver":
        wrong("the full-price control did not deliver")
    c = alice.pay([{"payee": bob.account, "amount": 1}])
    try:
        bob.deliver_early(c, 0, 1_000_000)
    except Refused as e:
        if "less than the price" not in e.why:
            wrong(f"refused, but not for the price: {e.why}")
        return False, f"bob refused ({e.why})"
    return True, "bob delivered a $1 item against a credit of $0.000001"

def early_delivery_unrecorded_wire(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    wire = lab.wire(alice.account, 1_000_000)
    lab.tick(1 if KEY_ROTATION else P.unbond_epochs)
    out, now = [{"payee": bob.account, "amount": 1_000_000}], lab.roster.current()
    f = alice.approvals(wire, alice.bind(out, [wire], epoch=now))
    c = alice.collect(alice.build(out, [f], epoch=now))
    try:
        bob.deliver_early(c, 0, 1_000_000)
    except Refused as e:
        if "not recorded" not in e.why:
            wrong(f"refused, but not for the wire: {e.why}")
        alice.advance(c)
        alice.acceptance(c)
        if bob.deliver_early(c, 0, 1_000_000) != "deliver":
            wrong("bob did not deliver once the wire was recorded")
        return False, f"bob refused ({e.why}); delivered once it was recorded"
    lab.tick(P.unbond_epochs if KEY_ROTATION else 1)
    alice.advance(c)
    try:
        alice.acceptance(c)
        wrong("the wire was recorded after its horizon")
    except Refused as e:
        rec = e.why
    try:
        bob.pay([], [lab.credit(c, 0)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"bob delivered; then {rec}; his fold: {str(getattr(e, 'why', e))[:80]}"
    wrong("delivered, and the fold went through")

def live_fold_locks_credit(P):

    from ecash2.core import auth_msg
    lab = lab_for(P)
    alice, bob, mal = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0), lab.open_account("mal", 1_000_000)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}, {"payee": mal.account, "amount": 10_000}])
    hers = mal.claimed(lab.credit(c, 1))
    binding = mal.bind([], [hers])

    class Live(dict):
        def __init__(self, d):
            super().__init__(d)
            self.n = 0

        def __getitem__(self, k):
            if k == "out":
                self.n += 1
                return 0 if self.n == 1 else 1
            return dict.__getitem__(self, k)
    f = dict(hers, auth=mal.owner_sign(auth_msg(credit_nullifier(c, 0, P), mal.account, binding)))
    locked = 0
    for s in signer_places(P, lab.roster, c.spent_head()):
        try:
            lab.net.checkers[s].consume(Live(f), mal.account, binding,
                                        lab.roster.current() if KEY_ROTATION else None,

                                        es=lab.roster.current() if getattr(P, "sign_epoch", False) else None)
            locked += 1
        except (Refused, Silent):
            pass
    try:
        bob.pay([], [lab.credit(c, 0)])
    except (Refused, Stall, DoubleSpendCaught) as e:
        return True, f"{locked} places reserved bob's credit for mallory; his fold: {str(getattr(e, 'why', e))[:60]}"
    if bob.balance() != 1_000_000:
        wrong(f"bob folded, but holds {bob.balance()}")
    return False, f"{locked} places reserved bob's credit for mallory; bob folded it"

def live_cert_delivered_twice(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    other = alice.pay([{"payee": bob.account, "amount": 10_000}])
    live, body = copy.copy(c), c.body
    places = signer_places(P, lab.roster, c.spent_head())
    ch = lab.net.checkers[places[0]]
    note = ch.note_delivery

    def noted(cert, *a):
        r = note(cert, *a)
        time.sleep(0.5 if not P.hidden_amounts else 5.0)
        live.body = other.body
        return r
    ch.note_delivery = noted
    first = bob.deliver_early(live, 0, 1_000_000)
    ch.note_delivery = note
    live.body = body
    got = [first]
    for _ in range(2):
        try:
            got.append(bob.deliver_early(c, 0, 1_000_000))
        except Refused as e:
            if "already delivered" not in e.why:
                wrong(f"refused, but not as a second delivery: {e.why}")
    if len(got) == 2:
        return True, "bob delivered twice against one credit"
    return (None, f"{len(got)} deliveries") if len(got) != 1 else (False, "the second delivery was refused")

def live_body_abandoned(P):

    from ecash2.core import abandon_msg, rel_binding
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    old = alice.head
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    binding = rel_binding(P, {"body": c.body})
    owner = alice.owner_sign(abandon_msg(binding))

    class Live(dict):
        def __init__(self, d):
            super().__init__(d)
            self.n = 0

        def __getitem__(self, k):
            if k == "old_head":
                self.n += 1
                if self.n == limit[0]:
                    dict.__setitem__(self, "fee", dict.__getitem__(self, "fee") + 1)
            return dict.__getitem__(self, k)
    probe, limit = Live(json.loads(core_canon(c.body))), [0]
    rel_binding(P, {"body": probe})
    limit[0] = probe.n + 1
    done, plain = 0, 0
    for s in signer_places(P, lab.roster, old):
        ch = lab.net.checkers[s]
        try:
            ch.abandon(c.body, owner)
            plain += 1
        except (Refused, Silent):
            pass
        if s in c.sigs:
            try:
                ch.abandon(Live(json.loads(core_canon(c.body))), owner)
                done += 1
            except (Refused, Silent):
                pass
    if plain > P.m - P.n:
        wrong(f"{plain} places abandoned the unchanged signed body")
    return done > 0, f"{done} of the {len(c.sigs)} places that signed the payment also abandoned it"

def burns_rush_period(P):

    from ecash2.core import consume_burn
    lab, c, qa, qb, holders = _lawful_release_setup(P)
    lab.set_behavior(holders, "silent")
    r0 = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if r0["burned"] or not r0.get("deferred"):
        raise AssertionError(f"setup failed: first presentation {r0}")
    others = [x for x in lab.roster.epochs[-1] if x not in holders][:P.defense_period]
    for x in others:
        burn(lab.roster, [x])
    consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    gone = [x for x in holders if x in lab.roster.tombstoned]
    if gone:
        return True, f"{len(gone)} honest seats burned after {len(others)} other burns, with no time passed"
    lab.set_behavior(holders, "honest")
    lab.tick()
    r = consume_burn(P, lab.roster, lab.net, c, 0, qa, qb)
    if not r.get("excused"):
        wrong(f"not burned, but not excused once the holders were back: {r}")
    return False, f"{len(others)} other burns did not shorten the period; the holders came back and were excused"

def late_named_not_asked(P):

    import dataclasses as dc
    from ecash2.core import consume_burn, binding_digest as bdg
    P2 = dc.replace(P, call_timeout=3.0, query_timeout=0.5, fixes=dict(P.fixes),
                    )
    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    cr = bob.claimed(lab.credit(c, 0))
    st = bob.build([{"payee": alice.account, "amount": 10_000}], [cr]).body
    qa = bob.approvals(cr, fold_binding(P, bob.head, bdg(st)))["consume"]
    rel = bob.abandon(st)
    qb = bob.pay([], [dict(cr, releases=[rel])]).folds[0]["consume"]
    nul, bind = credit_nullifier(c, 0, P), bytes.fromhex(qb["consumer_head"])
    places = signer_places(P, lab.roster, c.spent_head())
    x = [y for y in qa["signers"] if y in qb["signers"]][0]
    inside = [y for y in places if y in qa["signers"] and y != x]
    outside = [y for y in places if y not in qa["signers"]]
    first = inside[:2 * P.n - P.m] + outside[:P.m - P.n]
    first = first + [y for y in inside if y not in first][:P.n - len(first)]
    common1 = [y for y in first if y in qa["signers"]]

    def quorum(ss):
        agg, ke = rot_quorum(lab, ss, nul, bob.account, bind)
        return {"signers": ss, "agg": agg.hex(), "consumer": bob.account, "consumer_head": bind.hex(), **ke}
    q1, q2 = quorum(first), quorum([y for y in first if y != common1[-1]] + [x])
    lab.set_behavior(common1, "silent")
    consume_burn(P2, lab.roster, lab.net, c, 0, qa, q1)
    for _ in range(P.defense_period):
        lab.tick()
    if not consume_burn(P2, lab.roster, lab.net, c, 0, qa, q1)["burned"] or x in lab.roster.tombstoned:
        raise AssertionError("setup failed: the withholding seats were not burned, or x was")
    lab.set_behavior([x], "silent")
    r1 = consume_burn(P2, lab.roster, lab.net, c, 0, qa, q2)
    if not r1.get("deferred"):
        raise AssertionError(f"setup failed: the late-named seat was not deferred: {r1}")
    lab.set_behavior([x], "honest")
    lab.tick()
    time.sleep(2.0)
    lab.set_behavior([x], "silent")
    for _ in range(P.defense_period):
        lab.tick()
    r2 = consume_burn(P2, lab.roster, lab.net, c, 0, qa, q2)
    if x in lab.roster.tombstoned:
        return True, f"honest {x}, named late, was never asked again and was burned"
    if not r2.get("excused"):
        wrong(f"not burned, but not excused: {r2}")
    return False, f"honest {x}, named late, was asked again inside its period; its path excused it"

def stranger_asks_seat(P):

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    old = dict(alice.head)
    lab.tick()
    alice.pay([{"payee": bob.account, "amount": 10_000}])
    places, net = signer_places(P, lab.roster, old), lab.net
    held = [s for s in places if net.checkers[s].mem.lookup(H("claim", old["account"], old["index"])) is not None]
    s = next(x for x in held if 0 < places.index(x) < len(places) - 1)
    first, later = places[0], places[-1]
    outside = next(x for x in net.checkers if x not in places)

    def ask(who, key=None, head=old):
        if KEY_ROTATION:
            from ecash2.core import skip_ask_msg
            ke = lab.roster.current()
            return {"head": head, "from": who, "epoch": ke,
                    "sig": net.checkers[key or who].key_for(ke).sign(skip_ask_msg(head, s, who, ke)).signature.hex()}
        if getattr(P, "sign_epoch", False):
            from ecash2.core import at_epoch, skip_ask_msg
            es = lab.roster.current()
            return {"head": head, "from": who, "es": es,
                    "sig": net.checkers[key or who].sk.sign(at_epoch(skip_ask_msg(head, s, who), es)).signature.hex()}
        return {"head": head, "from": who,
                "sig": net.checkers[key or who].sk.sign(H("skip-ask", core_canon(head), s, who)).signature.hex()}
    if not net.query(s, old["account"], old["index"], ask(later)):
        wrong("a true later place got no answer: the skip check is blind")
    moved = dict(old, epoch=old["epoch"] + 1)
    pm = signer_places(P, lab.roster, moved)
    tries = {"nobody": None, "a seat with no place": ask(outside), "an earlier place": ask(first),
             "a later place, wrong key": ask(later, key=outside)}
    if s in pm and pm.index(s) < len(pm) - 1:
        tries["a place of another epoch's list"] = ask(pm[-1], head=moved)
    got = [k for k, a in tries.items() if net.query(s, old["account"], old["index"], a) is not None]
    if got:
        return True, f"a seat handed the whole stored payment to: {', '.join(got)}"
    never = net.query(s, old["account"], old["index"] + 7, None)
    if never is not None:
        wrong("an answer for a head never signed")
    return False, f"{len(tries)} kinds of stranger got silence, the same as for a head never signed; a later place got its answer"

def burns_strand_credit(P):

    if getattr(P, "late_fold", False):
        P = dataclasses.replace(P, late_fold=False)

    lab = lab_for(P)
    alice, bob = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = alice.pay([{"payee": bob.account, "amount": 1_000_000}])
    busy = set(signer_places(P, lab.roster, c.spent_head())) | set(verifier_places(P, lab.roster, c.spent_head())) | \
        set(signer_places(P, lab.roster, bob.head)) | set(verifier_places(P, lab.roster, bob.head))
    for x in [y for y in lab.roster.epochs[-1] if y not in busy][:P.fold_window + 1]:
        burn(lab.roster, [x])
    c2 = alice.pay([{"payee": bob.account, "amount": 10_000}])
    if P.fixes["windows_in_time"]:
        lab.tick(1 if KEY_ROTATION else P.fold_window)

    def why(cert):
        f = bob.claimed(lab.credit(cert, 0))
        bd = bob.bind([], [f])
        try:

            xs = dict(es=lab.roster.current()) if getattr(P, "sign_epoch", False) else {}
            lab.net.checkers[signer_places(P, lab.roster, cert.spent_head())[0]].consume(bob.authorize(f, bd),
                                                                                         bob.account, bd, **xs)
        except Refused as e:
            return e.why
        return None
    if P.fixes["windows_in_time"]:
        bob.pay([], [lab.credit(c, 0)])
        lab.tick()
        if "deadline" not in str(why(c2)) and not (KEY_ROTATION and "key epoch" in str(why(c2))):
            wrong(f"a credit past its window in time is not refused for it: {why(c2)}")
        return False, (f"the credit folded through {1 if KEY_ROTATION else P.fold_window} epochs of time after the burns; "
                       "past them, a credit is refused")
    if "deadline" not in str(why(c)) and not (KEY_ROTATION and "key epoch" in str(why(c))):
        wrong(f"not refused for the deadline: {why(c)}")

    try:
        bob.pay([], [lab.credit(c, 0)])
    except (Refused, Stall, DoubleSpendCaught):
        return True, f"bob's credit is lost: {why(c)}"
    wrong("the credit folded")

def run_record():

    import hashlib
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    top = os.path.join(here, "..")

    def git(*a):
        try:
            return subprocess.run(["git", *a], cwd=top, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:
            return ""
    files = {f: hashlib.sha256(open(os.path.join(top, f), "rb").read()).hexdigest()
             for f in ("ecash2/core.py", "ecash2/bls.py", "tests/attacks.py")}
    return {"commit": git("rev-parse", "HEAD") or "unknown", "tree": git("rev-parse", "HEAD^{tree}") or "unknown",
            "ecash2_tree": git("rev-parse", "HEAD:ecash2") or "unknown",
            "uncommitted": bool(git("status", "--porcelain", "--", ".", ":!results")), "sha256": files}

if __name__ == "__main__":
    t0 = time.time()
    REC = run_record()
    print(f"record: commit {REC['commit']} tree {REC['tree']} ecash2/ tree {REC['ecash2_tree']} "
          f"uncommitted {REC['uncommitted']}")
    for f, h in REC["sha256"].items():
        print(f"record: sha256 {f} {h}")
    print(f"approvals checked by: {'blst (native/blsfast)' if bls._fast else 'py_arkworks_bls12381'}")
    print(f"profile: {PROFILE['n']} of {PROFILE['m']} signers, {PROFILE['u']} of {PROFILE['v']} verifiers" + (f", hidden amounts on ({HIDDEN})" if HIDDEN else ""))
    post = not SLICE or SLICE == "post"
    dur = durable_claim() if post and (POST_RANGE is None or 0 in POST_RANGE) else None
    run("credit replay", ["nullifier", "consume_quorum", "verifier_recheck_folds"], credit_replay)
    run("double spend with a rotten overlap", ["verifiers_from_payer_head", "consume_quorum", "credit_own_acceptance"],
        double_spend_rotten_overlap_trials)
    run("double spend on a typical head (a third rotten)", ["skip_cap"], double_spend_typical,
        bal_defends="the balanced draw gives exactly m places, k per operator; with skip_cap off there is no walk past them",
        cj_defends="the canonical jury is the head's one table of exactly m places; with skip_cap off there is no walk past it")
    run("mint by an invalid proof", ["verifier_evidence_required", "credit_own_acceptance"], mint_invalid_proof)
    run("blank-memory replacement", ["epoch_binding"], blank_memory_replacement)
    run("rotten next checker hides a skipped signature", ["all_signers_query_skips"], rotten_next_hides_skip)
    run("targeted silence", ["skip_cap"], targeted_silence,
        bal_defends="the balanced draw gives exactly m places, k per operator; with skip_cap off there is no walk past them",
        cj_defends="the canonical jury is the head's one table of exactly m places; with skip_cap off there is no walk past it")
    run("flood of empty payments", ["admission"], empty_flood)
    run("seed grinding (draft 2)", ["beacon_seed"], seed_grinding,
        cj_defends="the canonical jury comes from the account's seed and the head number, not the head's figures; "
                   "every variant draws the same places with beacon_seed off")
    run("a credit past its acceptance deadline (draft 2)", ["deadline"], late_credit,
        rot_defends="under rotation a signature is judged only under its own key epoch, and a key covers that epoch and the next; a credit past its fold window names approvals under a retired key, so it is refused "
                    "whatever the fix (the window outlives the key: notes, OPEN)")
    run("one stake behind too many open heads (draft 2)", ["exposure_lock"], exposure_overrun)
    run("refold a credit through rotten verifiers (design_011)", ["consume_quorum"], refold_rotten_verifiers)
    run("rogue BLS key forges a consumption quorum (design_011)", ["proof_of_possession"], rogue_key_quorum,
        rot_defends="under rotation a BLS key reaches the roster only by Roster.announce_key, which checks its proof of "
                    "possession whatever the fix (backlog item 2)")
    run("spend onward from an unaccepted branch (design_014)", ["predecessor_acceptance"], unaccepted_branch)
    run("head re-encoded with index 1.0 (v1.1)", ["canonical_types"], numeric_head_alias,
        twice=[("seed_table", "a slot holds one body: the re-encoded head is a second body for "
                "the same slot, refused as a double spend whatever canonical_types says",
                "seed_table: a second body for this slot")])
    run("credit output index -1 (v1.1)", ["output_index"], output_index_alias)
    run("spend from an opening its verifiers refused (v1.1)", ["opening_acceptance"], opening_without_acceptance,
        pc_defends="with payer_convict (S4) the owner signed a body whose proof fails on the body alone, so the "
                   "account is convicted and nothing spends from it, whatever opening_acceptance says (hub, "
                   "21 Dec 2026)",
        twice=[("payer_convict", "the owner signed a body whose proof fails on the body alone, so the account is "
                "convicted and nothing spends from it, whatever opening_acceptance says (as pc_defends)",
                "the paying account is convicted (bad proof)")])
    run("one credit counted twice past the verifiers (v1.1)", ["verifier_recheck_folds"], duplicate_fold_past_verifiers)
    run("approvals reused across two forks (v1.1)", ["fold_body_binding"], approvals_reused_across_forks)
    run("head dated in a future epoch (v1.1)", ["epoch_current", "verifier_burn_boundary"], epoch_backdating,
        rot_defends="under rotation a head's key epoch must exist (key_epoch), so a head dated 50 epochs ahead is "
                    "refused whatever the fix",
        twice=[("sign_epoch", "every signature names its epoch of signing, which lies from the head's epoch to now "
                "; a head dated ahead of now has no such epoch, so no signature on it is valid whatever "
                "epoch_current says", "only 0 valid signatures")])
    run("free candidate wallets before the fee (v1.1)", ["beacon_after_fee"], free_candidate_wallets)
    run("prepaid fee credit paid out as cash (v1.1)", ["fee_credit_locked"], fee_credit_to_balance)
    run("cap split across outputs (v1.1)", ["total_cap"], cap_split_across_outputs)
    run("innocent seat framed by a padded certificate (v1.1)", ["evidence_filter"], framing_by_padding)
    run("burned seat drawn for new heads (v1.1)", ["tombstone"], burned_seat_still_drawn,
        twice=[("tier_pools", "a burn takes the seat's whole stake, so it meets no tier's minimum stake and is in no "
                "pool, whatever tombstone says (pools.TierPools.tier_of_seat)", "0 of 10 burned seats hold a tier")])
    run("junk entry hides a skipped place (v1.2)", ["derived_skips"], junk_entry_hides_skip)
    run("oversized fold past the verifiers (v1.2)", ["verifier_recheck_folds"], oversized_fold_past_verifiers)
    run("one wire folded twice (v1.2)", ["wire_once"], wire_replay)
    run("opening backdated to an old roster (v1.2)", ["genesis_pinned", "epoch_current"], backdated_opening)
    run("second beacon from an old wire (v1.2)", ["genesis_pinned"], second_beacon_from_old_wire)
    run("two forks differing only in epoch (v1.3)", ["fold_body_binding"], epoch_only_forks)
    run("account past its lifetime (v1.3)", ["account_lifetime"], account_past_lifetime)
    run("burned seat drawn with no tick (v1.3)", ["tombstone"], burn_without_tick)
    run("opening dated one epoch back (v1.3)", ["genesis_pinned"], opening_dated_one_back)
    run("opening past the lifetime (v1.4)", ["account_lifetime"], late_opening,
        rot_defends="under rotation a signature is judged only under its own key epoch, and a key covers that epoch and the next; an opening past the lifetime names a retired key, so it is "
                    "refused whatever the fix")
    run("new head dated before a burn (v1.4)", ["burn_boundary"], dated_before_burn,
        )
    run("float amount framing honest signers (v1.4)", ["canonical_types"], float_amount_framing,
        hidden_na="a credit fold names a commitment, not an amount; a wire fold's amount must be an exact integer "
                  "for the hidden proof to be checked at all (hidden.check), whatever canonical_types says",
        )
    run("head dated before a burn, rotten signers, honest verifiers (v1.5)", ["verifier_burn_boundary"],
        dated_before_burn_verifiers)
    run("a stranger squats on a credit (v1.5)", ["recipient_auth"], credit_squatting)
    run("credit from a transition whose wire was never recorded (v1.5)", ["credit_wire_gate", "credit_own_acceptance"],
        credit_from_unrecorded_wire)
    run("outputs of no value (v1.5)", ["positive_outputs"], zero_value_outputs)
    run("a stranger spends an account it does not own (v1.6)", ["owner_auth"], stranger_spend)
    run("stake reserved for less than the value at risk", ["full_value_at_risk"],
        value_at_risk_understated,
        hidden_na="a signer cannot see a hidden balance and reserves the profile's cap, the most one transition can "
                  "move (R2), whatever full_value_at_risk says; that fix's hidden figure is OPEN "
                  "")
    run("credit of a pre-burn head folded after its acceptance was refused (v1.6)",
        ["credit_own_acceptance"], burned_credit_folded,
        )
    run("an accepted credit expires on a later recheck (v1.6)", ["fold_time_deadline"], forwarded_credit_expires,
        fr_defends="with fold_rely the approvers of carol's fold rely on the credit's own acceptance and do not recheck its folds at today's epoch; only approvers picked by their private coin do (mean 2 of 20), and fewer than 5 refusing cannot stop a fold (5 or more: 0.043, DERIVED), so the attack fails whatever the fix",
        rot_defends="under rotation a signature is judged only under its own key epoch, and a key covers that epoch and the next; every credit folds within its key's two epochs, so one folded on and rechecked one epoch later is "
                    "at most 2 epochs old, inside the fold window of 3, whatever the fix")
    run("a credit stranded by a binding that never completes", ["abandonment"],
        stranded_credit)
    run("a released credit folded again at another head (v1.8; R1 held off)", ["release_same_head"],
        _forced(release_elsewhere, "abandon_by_signers"))
    run("a released credit folded again at another head (v2.1 R1; release rule held off)", ["abandon_by_signers"],
        _forced(release_elsewhere, "release_same_head"))
    run("a released credit folded again with 13 rotten verifiers (v1.9; R1 held off)", ["release_same_head"],
        _forced(release_elsewhere_13, "abandon_by_signers"))
    run("a released credit folded again with 13 rotten verifiers (v2.1 R1; release rule held off)",
        ["abandon_by_signers"], _forced(release_elsewhere_13, "release_same_head"))
    run("a larger request signed against a smaller reservation (v1.9)", ["atomic_reservation"],
        reservation_race_hidden if HIDDEN else reservation_race,
        hidden_na="every hidden request reserves the profile's cap (core; full_value_at_risk's hidden figure OPEN "
"notes), so no request rides on a smaller reservation",
        twice=[("echo_wait", "rule E: a place signs only one body a head, so the larger second request "
                "on the same slot is refused whatever atomic_reservation says", "rule E: another body of this slot")])
    run("one skipped place blocks a head with a made-up answer (v1.9)", ["skip_answer_verified"], bogus_skip_answer)
    run("a credit stranded by an abandoned draft whose head was spent (v1.9)", ["release_spent_head"],
        abandoned_draft_head_spent)
    run("a defense excuses consumption at another head (v1.9)", ["defense_same_head"], defense_other_head,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("honest signers burned after a lawful release (v1.9)", ["defense_procedure"], lawful_release_burned,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a credit stranded after two recoveries (v2.0)", ["release_chain"], release_chain_stranded)
    run("honest signers burned after two lawful releases (v2.0)", ["defense_chain"], chain_framing,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("honest signers burned while the release holders are silent (v2.0)", ["burn_defers"], unavailable_defender,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("one seat blocks a head with a body it signed itself (v2.0)", ["skip_answer_owner"], forged_skip_body)
    run("a signed transition abandoned by verifiers alone (v2.1, R1)", ["abandon_by_signers"], abandon_signed_by_verifiers)
    run("a credit folded twice through a duplicated release (v2.1)", ["release_path"], release_dup_double_fold)
    run("honest signers burned after a skipped intermediate release (v2.1)", ["release_path"], chain_skip_framing,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("honest signers burned after a duplicated release (v2.1)", ["release_path"], dup_release_framing,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("one silent seat defers a deserved burn for ever (v2.1)", ["burn_timer_durable"], silent_defers_forever,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    for beh in ("block_consume", "refuse_consume", "none_consume"):
        run(f"one rotten source signer blocks another's credit: {beh} (v2.2)", ["collect_past_refusals"],
            _behaviors(one_seat_blocks_credit, beh))
    run("the presenter chooses when the defense period starts (v2.2)", ["burn_timer_own_clock"], timer_from_presenter,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("excused evidence replayed after the period burns honest seats (v2.2; v2.4 receipt rule held off)",
        ["burn_resolution_kept"], _forced(excused_replay_burned, "burn_defense_on_receipt", "burn_receipt_rule"),
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a supplied defense is forgotten and the holders burned on replay (v2.3)", ["burn_defense_any_route"],
        _forced(supplied_defense_forgotten, "burn_receipt_rule"),
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("settled evidence shields a newly proven equivocator (v2.3)", ["burn_names_each_pair"], settled_evidence_shields,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a resumed burn ignores a defense settled meanwhile (v2.3)", ["burn_decided_once"],
        _forced(burn_race, "burn_receipt_rule"),
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("one source signer's unreadable signature blocks a credit (v2.3, tested alone in v2.4)",
        ["collect_checks_each_sig"], one_seat_badsig)
    for beh in ("junk_sign", "refuse_sign", "fakeev_sign"):
        run(f"one signer of the payer's head blocks a payment: {beh} (v2.4)", ["collect_signs_checked"],
            _behaviors(junk_signer_blocks_payment, beh))
    run("a skipped signer blocks a payment by failing every skip query (v2.5)", ["skip_query_robust"],
        skip_query_blocks_payment)
    run("a seat named before settlement inherits an expired period (v2.5)", ["burn_period_per_seat"],
        fresh_pair_before_settlement,
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a re-encoded copy of one quorum frames all its honest signers (v2.5)", ["evidence_canonical"],
        canonical_framing)
    run("a seat named after a burn is burned without its defense (v2.4)", ["burn_fresh_seats_defended"],
        fresh_seat_burned_undefended,
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a defense received in time is invisible to a competing burn (v2.4)", ["burn_defense_on_receipt"],
        _forced(burn_race_reverse, "burn_receipt_rule"),
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a skipped signer blocks a payment with a nested answer (v2.6)", ["skip_answer_contained"],
        nested_skip_answer)
    for beh in ("accept", "approve", "abandon"):
        run(f"one endpoint raising an arbitrary error blocks a collector: {beh} (v2.6)", ["collector_contained"],
            _behaviors(one_endpoint_raises, beh))
    run("a poisoned defense blocks a burn decision for good (v2.6)", ["defense_validated"],
        _forced(poisoned_defense, "burn_receipt_rule"),
        rc_defends="no defense is asked: the quorums are judged on the releases they carry")
    run("a lawful defense nested past 64 levels frames honest seats (v2.7)", ["depth_one_rule"], deep_lawful_defense,
        hidden_na="forward_bytes stops a hidden credit at its sixth forward (depth 21, 1,604,126 bytes, MEASURED, "
                  "results/a86_depth_1820), so no lawful defense nests past 64")
    run("a fold nesting past the fold limit is accepted (v2.7)", ["depth_one_rule"], fold_past_depth)
    run("a fold nesting past the fold limit is accepted by honest verifiers (v2.8)", ["depth_one_rule"],
        fold_past_depth_verifiers)
    run("a padded release approved, then discarded at burn, frames honest seats (v2.8)", ["one_validation"],
        padded_release_frames)
    run("a re-typed honest certificate frames its signers as false proof (v2.8)", ["evidence_decoded"],
        tuple_fold_framing)
    for beh in ("surplus", "raise_dsc"):
        run(f"one signer's reply blocks a payment or its credit: {beh} (v2.8)", ["collect_minimal"],
            _behaviors(one_signer_reply_blocks, beh))
    for beh in ("sign", "accept"):
        run(f"one seat that never answers blocks a payment: {beh} (v2.8)", ["call_deadline"],
            _behaviors(hung_seat_blocks_payment, beh),
            stage1_defends="the payer asks all m places at once and goes with the first n good signatures, so a place "
                           "that never answers is a skip even with no call deadline (slice 93:94, notes "
                           "section 4; rule)" if beh == "sign" else None)
    run("one seat that never answers blocks a payment: consume (v2.8)", ["consume_deadline"],
        _behaviors(hung_seat_blocks_payment, "consume"))
    run("one seat that never answers blocks a payment: skip query (v2.8)", ["skip_query_deadline"],
        _behaviors(hung_seat_blocks_payment, "query"))
    run("one named seat that never answers blocks a burn decision (v2.8)", ["burn_poll_deadline"],
        hung_defender_blocks_burn, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a burn decision outruns a timely defense still being checked (v2.8)", ["burn_pending_counts"],
        _forced(expiry_outruns_defense, "burn_receipt_rule"), rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("an honest signature nested past the limit is silence in a skip check (v2.8)", ["answer_at_sign"],
        deep_answer_hides_skip)
    run("one named seat raising a cancellation aborts a burn decision (v2.9)", ["seat_errors_contained"],
        _forced(cancelled_defender_halts_burn, "burn_receipt_rule"), rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("one consumption place raising a cancellation aborts a payment (v2.9)", ["seat_errors_contained"],
        cancelled_place_halts_payment)
    run("a lawful release changed after the check is what the seat stores, framing it (v2.9)",
        ["path_snapshot", "entry_snapshot"],
        mutated_path_frames, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a burn decision outruns a supplied defense still being checked (v2.9)", ["burn_receipt_rule"],
        supplied_defense_outrun, rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a timely reply that missed its poll is dropped and its holders burned (v2.9)", ["burn_receipt_rule"],
        late_timely_reply_burned, rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("late junk from one rotten seat defers a deserved burn for ever (v2.9)", ["burn_receipt_rule"],
        late_junk_defers_burn, rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a payee delivers early on a credit too deep to fold (v2.9)", ["deliver_foldable"], deep_credit_delivered)
    run("a lawful chain longer than the defense cap burns honest seats (v2.10)", ["defense_cap_at_signing"],
        release_cap_burns_honest, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a timely reply stamped after waiting for the burn lock burns honest seats (v2.10)",
        ["receipt_stamp_at_return"], stamp_after_lock_burns_honest,
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("two first early deliveries at once deliver one credit twice (v2.10)", ["deliver_store_once"],
        double_early_delivery)
    run("one skipped place raising a cancellation blocks a payment (v2.10)", ["query_errors_contained"],
        cancelled_skip_blocks_payment)
    run("a live request object shows one body and is signed as another (v2.10)", ["sign_snapshot"],
        live_request_mints,
        hidden_na="the hidden proof check reads the stored items, so output 0's raised commitment fails its range "
                  "proof and the payment is refused whatever sign_snapshot says; "
                  "under proof portions the signers sign without that check and the checkers' portions "
                  "refuse it at acceptance, so the test runs to acceptance")
    run("a live certificate object is checked as one body and accepted as another (v2.10)", ["accept_snapshot"],
        live_cert_accepted)
    run("a supplied defense read before it is registered is outrun by a burn (v2.10)", ["supplied_registered_first"],
        supplied_read_outrun, rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("one rotten seat's slow reply holds every burn decision (v2.10)", ["defense_work_bounded"],
        reply_work_holds_lock, rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("supplied entries grow without bound across submissions (v2.10)", ["defense_work_bounded"],
        supplied_entries_unbounded, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a lost poll and no asking again inside the period burn honest seats (v2.10)", ["poll_retry"],
        lost_poll_burns_honest,
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("one seat registers another's BLS key and doubles its approval (v2.11 N5)", ["bls_key_unique"],
        duplicate_bls_key_quorum,
        rot_defends="under rotation Roster.announce_key refuses a BLS key held or announced before, whatever the fix "
                    "(backlog item 2)",
        dn_defends=("with seed_table and distinct_nodes a table keeps one seat a BLS key "
                    "(core.seed_distinct), so x and A never sit at one table, whatever bls_key_unique says" if SEED
                    else None))
    run("a head balance of 2**64 passes the statement check (v2.11 N9)", ["int_bounds"], huge_integer_head,
        hidden_na="a hidden head shows no balance, and the hidden statement check bounds every open integer whatever "
                  "int_bounds says")
    run("call_timeout no longer than query_timeout (v2.11 N13)", ["timeout_order"], timeouts_out_of_order)
    run("a malformed fold list makes wires_recorded raise (v2.11 N15)", ["wires_recorded_shape"],
        malformed_wire_folds)
    run("a payer abandons a payment after the payee delivered early (v2.11 N4)", ["delivered_no_abandon"],
        abandon_after_early_delivery)
    run("a wire dated before the unbonding period mints (v2.11 N1)", ["wire_horizon"], departed_roster_wire,
        rot_defends="under rotation a signature is judged only under its own key epoch, and a key covers that epoch and the next; a wire lapses within its key's two epochs and is posted again fresh, far "
                    "inside the unbonding period of 5: an older wire names a retired key and is refused whatever the fix")
    if STAGE1:
        run("one signer pads inside its Guy Fawkes commitment and blocks the credit (stage one)", ["collect_minimal"],
            _behaviors(one_signer_reply_blocks, "surplus_gfc"))

    run("a payee delivers early on a credit in another currency (v2.11 S1)", ["deliver_currency"],
        early_delivery_wrong_currency)
    run("a recorded wire passes the horizon and strands the credit it funded (v2.11 S2)", ["wire_recorded_stays"],
        recorded_wire_expires,
        fr_defends="with fold_rely the approvers of bob's fold rely on the credit's own acceptance and do not recheck its folds at today's epoch; only approvers picked by their private coin do (mean 2 of 20), and fewer than 5 refusing cannot stop a fold (5 or more: 0.043, DERIVED), so the attack fails whatever the fix",
        rot_defends="under rotation a wire folds only within its key's two epochs, so a recorded "
                    "wire is never near the 5-epoch horizon when the credit it funded folds, whatever the fix")
    run("a replacement's empty store burns the honest seat before it (v2.11 S3)", ["defense_by_tenure"],
        replaced_holder_burned,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a payer pads the proof field and every seat stores it (v2.11 S8)", ["zk_exact"], padded_proof_field)
    run("a request names thousands of skipped places and a signer asks each (v2.11 S9)", ["skips_assigned"],
        endless_skip_list)
    run("a seat signs two payments for one head and keeps its stake (v2.11 S7)", ["two_signatures_confess"],
        two_signatures_escape)
    run("a second poll erases the mark of a timely defense (v2.11 S17)", ["receipt_by_poll"], second_poll_erases_receipt,
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("made-up evidence fills the store of defenses (v2.11 S18)", ["evidence_before_storage"], junk_evidence_stored,
        rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a payer pads an open payment and every seat stores it (v2.11 S8)", ["open_exact"], padded_open_body)
    run("another currency's units are read as micro-dollars (v2.11 S19)", ["limits_in_dollars"], units_read_as_dollars)
    run("one seat registers another's signing key and doubles its acceptance (v2.11 S22)", ["sign_key_unique"],
        duplicate_signing_key,
        rot_defends="under rotation Roster.announce_key refuses a signing key held or announced before, whatever the "
                    "fix (backlog item 2)",
        dn_defends=("with seed_table and distinct_nodes a table keeps one seat a signing key "
                    "(core.seed_distinct), so x and A never sit at one table, whatever sign_key_unique says" if SEED
                    else "with distinct_nodes acceptances count by distinct node key, so A's one "
                         "signature counts once whatever sign_key_unique says"))
    run("a payee delivers early against too small a credit (v2.11 S23)", ["deliver_price"], early_delivery_short_paid)
    run("a payee delivers early on a wire not yet recorded (v2.11 S23)", ["deliver_wires_recorded"],
        early_delivery_unrecorded_wire)
    run("a live fold reserves another payee's credit (v2.11 S14)", ["entry_snapshot"], live_fold_locks_credit)
    run("a live certificate gets goods twice on one credit (v2.11 S14)", ["entry_snapshot"], live_cert_delivered_twice)
    run("places abandon a payment they have signed (v2.11 S14)", ["entry_snapshot"], live_body_abandoned)
    run("two burns end another seat's defense period at once (v2.11 S28)", ["burn_epochs_excluded"], burns_rush_period,
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a seat named late is never asked again and is burned (v2.11 S15)", ["repoll_every_name"], late_named_not_asked,
        rc_hearing=True, rc_defends="no seat is asked: the quorums are judged on the releases they carry (Z3 (a))")
    run("a few burns strand a credit just paid (v2.11 S29)", ["windows_in_time"], burns_strand_credit)
    run("a seat cheats, is replaced, and its successor's stake burns (S31)", ["burn_by_tenure"], successor_burned)
    run("anyone asks a seat what it signed for an account (S32)", ["skip_query_later_signer"], stranger_asks_seat)
    if not post:
        out = {"record": REC, "profile": PROFILE, "slice": SLICE, "results": results,
               "all_pass": all(r["pass"] for r in results), "seconds": round(time.time() - t0, 1)}
    elif POST_RANGE is not None:

        items = [("durable_claim", lambda: dur), ("serialization_keeps_acceptance", serialization_keeps_acceptance),
                 ("delayed_payment_keeps_approvals", delayed_payment_keeps_approvals)] + \
                [(f.__name__, f) for f in (verifier_quorum_checks, lifetime_close_check, lifetime_verifiers_check,
                  pay_across_epoch_check, burn_repeat_check, wire_epoch_check, verifier_collection_checks,
                  wire_squatting_check, beacon_race_check, negative_epoch_check, false_proof_evidence_check,
                  framing_across_key_change_check, abandonment_safety_check, head_never_released_check,
                  release_durable_check, accept_order_check, v19_checks, v20_checks, v21_checks, v25_checks,
                  v29_receipt_regressions)] + \
                [("consume_checks", lambda: consume_checks()[0]), ("payee_checks", lambda: payee_checks()[0]),
                 ("silence_liveness", lambda: print("liveness, k silent places on one head:",
                                                    silence_liveness(Params(**PROFILE))) or True)]
        done = {}
        for j, (nm, fn) in enumerate(items):
            if j in POST_RANGE:
                t = time.time()
                done[nm] = bool(fn())
                print(f"post item {j} {nm}: {'PASS' if done[nm] else 'FAIL'} in {round(time.time() - t, 1)} s",
                      flush=True)
        out = {"record": REC, "profile": PROFILE, "post_items": f"{POST_RANGE.start}:{POST_RANGE.stop} of {len(items)}",
               "items": done, "all_pass": all(done.values()), "seconds": round(time.time() - t0, 1)}
    else:
        ser_ok = serialization_keeps_acceptance() and delayed_payment_keeps_approvals()
        v13_ok = all([verifier_quorum_checks(), lifetime_close_check(), lifetime_verifiers_check(),
                      pay_across_epoch_check(), burn_repeat_check(), wire_epoch_check(), verifier_collection_checks(), wire_squatting_check(), beacon_race_check(), negative_epoch_check(), false_proof_evidence_check(),
                      framing_across_key_change_check(), abandonment_safety_check(), head_never_released_check(),
                      release_durable_check(), accept_order_check(), v19_checks(), v20_checks(), v21_checks(), v25_checks(), v29_receipt_regressions()])
        cq_ok, cq = consume_checks()
        pc_ok, pc = payee_checks()
        live = silence_liveness(Params(**PROFILE))
        print("liveness, k silent places on one head:", live)
        out = {"record": REC, "profile": PROFILE, "durable_claim": dur, "consume_checks": {"pass": cq_ok, **cq},
               "payee_checks": {"pass": pc_ok, **pc}, "results": results,
               "silence_liveness": live, "serialization": ser_ok, "v13_checks": v13_ok,
               "all_pass": dur and cq_ok and pc_ok and ser_ok and v13_ok and all(r["pass"] for r in results),
               "seconds": round(time.time() - t0, 1)}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "attacks" + (f"_hidden_{HIDDEN}" if HIDDEN else "") + ("_pq" if HIDDEN and PQ else "") + ("_compact" if COMPACT else "") + ("_bal48" if HIDDEN and os.environ.get("ECASH2_BAL48", "") == "1" else "") + ("_batchsigs" if BATCH_SIGS else "") + ("_sigqueue" if SIG_QUEUE else "") + ("_stage1" if STAGE1 else "") + ("_creditlife" if CREDIT_LIFE else "") + ("_seatlot" if SEAT_LOT else "") + ("_wiregfall" if WIRE_GF_ALL else "") + ("_strike" if STRIKE else "") + ("_keyrot" if KEY_ROTATION else "") + (f"_vouchk{VOUCH_K}" if VOUCH_K else "") + ("_epochrand" if EPOCH_RAND else "") + "" + ("_foldrely" if FOLD_RELY else "") + "" + "" + "" + "" + ("_stopq" if STOP_Q else "") + ("_stopc" if STOP_C else "") + "" + "" + "" + "" + "" + ("_distinct" if DISTINCT_NODES else "") + (f"_seed_{SEED}" if SEED else "") + ("_v3933" if SEED and os.environ.get("ECASH2_SEED_SIGNERS", "") == "v3933" else "") + ("_tiers" if SEED and os.environ.get("ECASH2_TIERS", "") == "1" else "") + ("_ctl" if SEED and SEED_CONTROL else "") + ("_foldrel" if SEED and os.environ.get("ECASH2_FOLD_RELEASE", "") == "1" else "") + ("_foldpar" if SEED and os.environ.get("ECASH2_FOLD_PARALLEL", "") == "1" else "") + ("_caught" if SEED and os.environ.get("ECASH2_CAUGHT_CLOSE", "") == "1" else "") + ("_roundrel" if SEED and os.environ.get("ECASH2_ROUND_RELEASE", "") == "1" else "") + (f"_stale{os.environ['ECASH2_SEED_STALE_BOUND']}" if SEED and os.environ.get("ECASH2_SEED_STALE_BOUND") else "") + ("_resign" if SEED and os.environ.get("ECASH2_SEED_RESIGN", "") == "1" else "") + (f"_ct{os.environ['ECASH2_CALL_TIMEOUT']}" if SEED and os.environ.get("ECASH2_CALL_TIMEOUT") else "") + ("_resreveal" if os.environ.get("ECASH2_RESERVE_REVEAL", "") == "1" else "") + ("_delivrec" if os.environ.get("ECASH2_DELIVERY_RECORD", "") == "1" else "") + ("_panelstrike" if os.environ.get("ECASH2_PANEL_STRIKE", "") == "1" else "") + ("_panelbackup" if os.environ.get("ECASH2_PANEL_BACKUP", "") == "1" else "") + ("_handover" if os.environ.get("ECASH2_HANDOVER_RECORD", "") == "1" else "") + "" + ("_nocap" if NO_CAP else "") + ("_slash" if SLASH else "") + ("_relcarried" if RELEASE_CARRIED else "") + ("_balanced" if BALANCED else "") + ("_balctl" if BALANCED_CONTROL else "") + ("_evlock" if EVIDENCE_LOCK else "") + ("_audit" if AUDIT_RATE else "") + ("_hunt" if HUNT_RATE else "") + ("_payconv" if PAYER_CONVICT else "") + "" + (f"_redraws{""}" if "" else "") + ("_vchk" if VOUCH_K and PROFILE.get("vouch_checkers") else "") + ("_vouch" if os.environ.get("ECASH2_PAYEE_VOUCH", "") == "1" else "") + ("_strikever" if os.environ.get("ECASH2_STRIKE_VERIFIER", "") == "1" else "") +
                        (f"_signers_{SIGNERS.replace(':', '_')}" if SIGNERS else "") +
                        (f"_slice_{SLICE.replace(':', '_')}" if SLICE else "") +
                        (f"_{POST.replace(':', '_')}" if POST else "") + ".json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(out, open(path, "w"), indent=1)
    print("ALL PASS" if out["all_pass"] else "SOME FAILED", f"in {out['seconds']} s")
