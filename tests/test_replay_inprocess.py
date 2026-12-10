"""Tests for tests/replay_inprocess.py - the runner itself.

Kept small and non-overlapping: tests/test_replay_night.py covers Tasin's
httpx-based harness; this file covers the two things that are specific to this
runner - how it judges a response (Problem §8.2 / §11) and how it orders the
deliveries it sends.
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import replay_inprocess as rn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NIGHTS = ROOT / "tests" / "nights"


# --------------------------------------------------------------- comparison


def _delivery(body, status=200):
    return {"status": status, "body": body}


def test_error_body_compares_the_code_only():
    diffs, notes = rn.compare(_delivery({"error": "STALE_SEQ"}, 409), 409, {"error": "STALE_SEQ"})
    assert diffs == [] and notes == []


def test_wrong_error_code_fails():
    diffs, _ = rn.compare(_delivery({"error": "STALE_SEQ"}, 409), 409, {"error": "PAYLOAD_MISMATCH"})
    assert diffs and "STALE_SEQ" in diffs[0]


def test_matching_fact_values_pass():
    body = {"decision": "HOLD", "reason_codes": ["ACCOUNT_TAKEOVER"], "matched_rules": ["R-ATO-03"],
            "actions": [], "balance_after": 188000,
            "facts": {"f.mins_since_sim_swap": 13, "counterparty.is_new": True}}
    diffs, notes = rn.compare(_delivery(body), 200, dict(body))
    assert diffs == [] and notes == []


def test_wrong_fact_value_fails():
    exp = {"decision": "HOLD", "facts": {"f.mins_since_sim_swap": 13}}
    diffs, _ = rn.compare(_delivery(exp), 200, {"decision": "HOLD", "facts": {"f.mins_since_sim_swap": 4}})
    assert diffs and "f.mins_since_sim_swap" in diffs[0]


def test_missing_facts_is_a_note_not_a_fail():
    """Problem §8.2: a response that did not reach the rule engine may omit facts."""
    diffs, notes = rn.compare(_delivery({"decision": "APPROVE", "facts": {}}), 200,
                              {"decision": "APPROVE", "balance_after": 55000})
    assert diffs == []
    assert notes and "§8.2" in notes[0]


def test_missing_facts_fails_when_values_are_expected():
    diffs, _ = rn.compare(_delivery({"decision": "HOLD", "facts": {"f.out_count_10m": 1}}), 200,
                          {"decision": "HOLD"})
    assert diffs and "facts" in diffs[0]


def test_unexpected_extra_facts_fail():
    diffs, _ = rn.compare(_delivery({"decision": "APPROVE", "facts": {}}), 200,
                          {"decision": "APPROVE", "facts": {"f.bogus": 1}})
    assert diffs and "unexpected extra keys" in diffs[0]


def test_status_mismatch_fails():
    diffs, _ = rn.compare(_delivery({"decision": "ACK"}, 200), 400, {"decision": "ACK"})
    assert diffs and "status" in diffs[0]


# --------------------------------------------------------------- scheduling


def _night(name):
    return json.loads((NIGHTS / name).read_text(encoding="utf-8"))


def _sent_seqs(batches):
    """The seq of every delivery, in send order (batches in order, inside a batch in order)."""
    return [rn._seq_of(d) for b in batches for d in b]


def test_ooo_block_uses_the_wave_send_order():
    """Night 5: the ooo blocks are sent highest-seq first."""
    batches = rn.build_schedule(_night("night_5_out_of_order.json"))
    sent = _sent_seqs(batches)
    assert sent[:3] == [1, 2, 3]
    assert sent[3:5] == [5, 4]      # block 0: order [5, 4]
    assert sent[5:7] == [6, 7]
    assert sent[7:9] == [9, 8]      # block 1: order [9, 8]
    assert sent[9:12] == [12, 10, 11]  # block 2: order [12, 10, 11]


def test_gap_block_then_the_late_copy():
    """Night 6: 5 and 6 go without 4; the late copy of 4 follows the block."""
    batches = rn.build_schedule(_night("night_6_gap_stale.json"))
    sent = _sent_seqs(batches)
    assert sent == [1, 2, 3, 5, 6, 4, 7, 8, 10, 11, 9, 12, 13]


def test_ooo_block_is_one_concurrent_batch():
    batches = rn.build_schedule(_night("night_5_out_of_order.json"))
    multi = [b for b in batches if len(b) > 1]
    assert multi and all(b[0].get("wave") == "ooo" for b in multi)


def test_duplicate_follows_its_original():
    """Night 7: a dup copy is sent after the event it repeats."""
    night = _night("night_7_duplicates.json")
    batches = rn.build_schedule(night)
    dups = [d for b in batches for d in b if d.get("wave") == "dup"]
    assert dups, "night 7 must contain duplicate deliveries"
    for d in dups:
        of = d["of_seq"]
        pos_dup = next(i for i, b in enumerate(batches) if d in b)
        pos_orig = next(i for i, b in enumerate(batches)
                         if any(rn._seq_of(x) == of and x.get("wave") != "dup" for x in b))
        assert pos_dup > pos_orig


# --------------------------------------------------------------- end to end


def test_replays_the_whole_night_in_process():
    """One night, against the real app, no server needed."""
    from app.session import SESSIONS

    async def go():
        transport = rn.InProcessTransport()
        try:
            return await rn.replay_night(NIGHTS / "night_1_ledger.json", transport, "test")
        finally:
            SESSIONS.clear()

    results = asyncio.run(go())
    assert results and all(r.passed for r in results), \
        [(r.seq, r.diffs) for r in results if not r.passed]
