import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import DEFAULT_PRESET, SEED_PRESETS, Params, default_params, seed_preset

RES, T0 = [], time.time()

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

D, P0, I = default_params(), Params(), Params(**seed_preset("intro122"))
check("default.is_intro126", DEFAULT_PRESET == "intro126")
check("default.jury_128_86_32_26", (D.m, D.n, D.v, D.u) == (128, 86, 32, 26), (D.m, D.n, D.v, D.u))
check("default.sign_epoch_on", D.sign_epoch is True)
check("default.seed_and_jury_draw", D.seed_table and D.chain_seed and D.canonical_jury and D.distinct_nodes)
check("default.rule_e_and_checkers", D.echo_wait and D.echo_overlap and D.early_check and D.objection_stop
      and D.checker_passon and D.signer_no_proof and D.signer_shape)
check("default.no_key_rotation", not D.key_rotation)
diff = sorted(k for k in SEED_PRESETS["intro126"] if SEED_PRESETS["intro126"][k] != SEED_PRESETS["intro122"].get(k))
check("default.differs_from_intro122_by_sign_epoch_bounty_wires_strike_builder_A_and_builder_B", diff == [
    "auction_cert_bind", "auction_cut_back", "auction_double_burn", "auction_drawn", "auction_helper_open",
    "auction_helper_settle", "auction_pool_limits", "auction_record_check", "auction_round_atomic",
    "auction_sum_clear", "audit_names_checkers", "board_bounty_apart", "bounty_anon", "bounty_bound", "bounty_set",
    "caught_close", "caught_return", "committee_by_money", "committee_share_small", "compact_proofs", "counter_draw",
    "counter_hidden", "counter_limits", "counter_round_only", "double_sign_burn", "echo_concurrent", "epoch_seconds",
    "fold_window", "forgery_no_burn", "fund_payouts", "fund_seed", "funded_counter", "head_release_check", "key_now",
    "late_fold", "lawful_optin", "miss_reports", "miss_tally", "node_cons_by_tier", "objection_epoch", "pass_digests",
    "passon_epoch", "payer_burn", "payment_cap", "place_once", "pool_by_lot", "pool_inside", "pool_outflow",
    "pop_keep", "pq_owner", "pq_owner_from", "profile", "refuse_epoch", "restrike", "restrike_signer",
    "ring_convict_ok", "ring_expiry", "ring_settle", "ring_wire_jury", "roster_delta", "seed_strike", "sign_epoch",
    "signer_together", "silence_policy", "slash_hold", "stake_adapt", "stall_redraw", "strike", "strike_cap",
    "strike_cap_checker", "strike_once", "strike_slot", "strike_together", "strike_verifier", "strike_vouch",
    "take_epoch", "take_head", "tally_answer", "tally_checker_refute", "tally_false_penalty", "tally_merge",
    "tally_strike", "tier_nested", "tier_pools", "toll_by_jury", "toll_net", "vouch_epoch", "wire_canon",
    "wire_cap_86", "wire_cap_stakes", "wire_echo", "wire_head_once", "wire_jury", "wire_redraw", "wire_stake_count",
    "withdrawal_fund"], diff)

check("default.miss_tally_and_reports_on_no_false_penalty", D.miss_tally and D.miss_reports and D.miss_per_seat
      and D.tally_false_penalty is False)
check("default.tally_strike_and_checker_refute", D.tally_strike and D.tally_checker_refute)
check("default.audit_rate_0_names_checkers", D.audit_rate == 0 and D.audit_names_checkers)
check("default.head_release_check_with_head_convict", D.head_release_check and D.head_convict)
check("default.fold_window_2_three_epochs", D.fold_window == 2)
check("default.double_sign_burn", D.double_sign_burn)
check("default.echo_concurrent_16", D.echo_concurrent == 16 and Params().echo_concurrent == 0)
check("default.timed_epochs_30s_pop_keep", D.epoch_seconds == 30.0 and D.pop_keep)
check("default.late_fold_on", D.late_fold is True)
check("default.slash_hold_beside_evidence_lock", D.slash_hold and D.evidence_lock)
check("default.checker_strike_cap_13_place_once", D.strike_verifier and D.place_once and
      D.strike_cap_checker == 13 and D.strike_together and D.strike_slot and D.strike_once)
check("default.restrike_signer_cap_29", D.restrike and D.restrike_signer and D.strike_cap == 29 and D.signer_together)
check("default.epoch_in_passon_and_refusal", D.passon_epoch and D.refuse_epoch)
check("default.take_epoch_in_objections", D.take_epoch)
check("default.take_head_in_objections", D.take_head and D.take_epoch)
check("default.tier_pools_on", D.tier_pools and D.seed_table and D.distinct_nodes)
check("default.node_cons_by_tier_on", D.node_cons_by_tier and D.tier_pools and not Params().node_cons_by_tier)
check("default.tier_nested_and_committee_share_small_on", D.tier_nested and D.committee_share_small and
      not (Params().tier_nested or Params().committee_share_small))
check("default.pool_by_lot_on", D.pool_by_lot and D.seat_lot and D.tier_pools and not Params().pool_by_lot)
check("default.counter_draw_off_until_108c", not (D.counter_draw or D.pool_inside or Params().counter_draw
      or Params().pool_inside))
check("default.key_now_in_objections", D.key_now and not D.key_rotation)
check("default.tally_merge_on_with_miss_tally", D.tally_merge and D.miss_tally)
check("default.wire_jury_256_canon_cap", D.wire_jury == 256 and D.wire_canon and D.wire_cap_stakes
      and D.wire_stake_count, (D.wire_jury, D.wire_canon, D.wire_cap_stakes, D.wire_stake_count))
check("default.objection_epoch_on", D.objection_epoch is True)
check("default.bounty_apart_from_stake", D.caught_close and D.bounty_anon and D.bounty_bound and D.finder_share < 1)
check("default.funded_counter", D.funded_counter is True and P0.funded_counter is False)
check("default.counter_limits", D.counter_limits is True and P0.counter_limits is False)
check("default.counter_hidden", D.counter_hidden is True and P0.counter_hidden is False)
check("default.auction_drawn", D.auction_drawn is True and P0.auction_drawn is False)
check("default.auction_cert_and_double", D.auction_cert_bind is True and D.auction_double_burn is True
      and P0.auction_cert_bind is False and P0.auction_double_burn is False)
check("default.auction_pool_limits", D.auction_pool_limits is True and P0.auction_pool_limits is False)
check("default.auction_sum_clear", D.auction_sum_clear is True and P0.auction_sum_clear is False)
check("default.lawful_optin", D.lawful_optin is True and P0.lawful_optin is False)
check("default.compact_proofs", D.compact_proofs is True and P0.compact_proofs is False)
check("default.pass_digests", D.pass_digests is True and P0.pass_digests is False)
check("default.payer_not_burned_set_bounty", D.payer_burn is False and D.bounty_set > 0 and P0.payer_burn is True
      and P0.bounty_set == 0)
check("default.caught_return_and_forgery_no_burn", D.caught_return is True and D.forgery_no_burn is True
      and P0.caught_return is False and P0.forgery_no_burn is False)
check("default.silence_policy_pause", D.silence_policy == "pause" and D.pause_epochs == 2 and D.pause_burn == 0
      and P0.silence_policy == "" and default_params(miss_tally=False).silence_policy == "")
check("default.override", default_params(sign_epoch=False).sign_epoch is False)
check("off.params_unchanged", P0.sign_epoch is False and not P0.seed_table and (P0.m, P0.n) != (128, 86),
      (P0.m, P0.n, P0.v, P0.u))
check("off.intro122_unchanged", I.sign_epoch is False)
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
OUT = os.path.join(HERE, "..", "results", "seed", "default_preset_test.json")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "default_preset_test", "passed": passed, "of": len(RES), "checks": RES,
           "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
