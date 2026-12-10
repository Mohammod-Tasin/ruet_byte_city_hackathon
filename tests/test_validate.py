"""Unit tests for app/validate.py (Task A).

Problem Statement §7 (request schema), §8.4 (error responses).
Every error code is covered per event type, plus literal regression cases
taken from tests/nights/night_8_validation_isolation.json.
"""
import json
from pathlib import Path

import pytest

from app import validate as V
from app.session import Session

ROOT = Path(__file__).resolve().parent.parent
NIGHT_8 = ROOT / "tests" / "nights" / "night_8_validation_isolation.json"

TS = "2026-12-10T22:40:00+06:00"
TS2 = "2026-12-10T22:50:00+06:00"


# ---------------------------------------------------------------- fixtures


def customer():
    return {"id": "C-1", "segment": "SALARIED", "age_band": "26-35",
            "account_age_days": 900, "last_active_days": 1,
            "avg_monthly_out": 20000, "home_geo": "Dhaka"}


def counterparty(acc="X-10", first_seen=None):
    return {"account_id": acc, "bank": "Eastern Bank", "name": "Payee " + acc,
            "first_seen": first_seen}


def session(sid="S-1", accounts=None):
    cfg = {"night_start": TS, "night_end": "2026-12-11T04:00:00+06:00",
           "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
           "accounts": accounts if accounts is not None else
           [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
            {"account_id": "A-2", "customer_id": "C-2", "balance": 50000}],
           "rules": {"version": "R-1",
                     "default": {"decision": "APPROVE", "reason": "NONE"},
                     "rules": []}}
    return Session(sid, cfg)


def sessions(*s):
    return {x.session_id: x for x in s}


def envelope(**kw):
    ev = {"session_id": "S-1", "seq": 1, "type": "LOGIN",
          "ts": TS, "received_at": TS}
    ev.update(kw)
    return ev


def transfer(**kw):
    ev = {"session_id": "S-1", "seq": 2, "type": "TRANSFER",
          "ts": TS, "received_at": TS, "customer": customer(),
          "account_id": "A-1", "amount": 3000, "rail": "NPSB",
          "device_id": "D-1", "geo": "Dhaka",
          "counterparty": counterparty()}
    ev.update(kw)
    return ev


def check(ev, sess=None):
    return V.validate(ev, sess if sess is not None else sessions(session()))


# ================================================================ envelope


def test_valid_event_returns_none():
    assert check(transfer()) is None


@pytest.mark.parametrize("field", ["session_id", "seq", "type", "ts", "received_at"])
def test_envelope_missing_field(field):
    ev = transfer()
    del ev[field]
    assert check(ev) == (400, "MISSING_FIELD")


@pytest.mark.parametrize("field", ["session_id", "seq", "type", "ts", "received_at"])
def test_envelope_null_field(field):
    ev = transfer()
    ev[field] = None
    assert check(ev) == (400, "MISSING_FIELD")


def test_seq_zero_is_invalid():
    assert check(transfer(seq=0)) == (400, "INVALID_FIELD")


def test_seq_negative_is_invalid():
    assert check(transfer(seq=-1)) == (400, "INVALID_FIELD")


def test_seq_bool_is_invalid():
    assert check(transfer(seq=True)) == (400, "INVALID_FIELD")


def test_seq_float_is_invalid():
    assert check(transfer(seq=1.5)) == (400, "INVALID_FIELD")


def test_session_id_not_a_string_is_invalid():
    assert check(transfer(session_id=7)) == (400, "INVALID_FIELD")


def test_type_not_a_string_is_invalid():
    assert check(transfer(type=7)) == (400, "INVALID_FIELD")


@pytest.mark.parametrize("bad", ["2026-12-10 22:58:00", "2026-12-10T22:58:00",
                                 "2026-12-10T22:58:00Z", "2026-13-45T99:99:99+06:00",
                                 "not-a-date", ""])
def test_bad_timestamp_is_invalid(bad):
    assert check(transfer(ts=bad)) == (400, "INVALID_FIELD")


def test_bad_received_at_is_invalid():
    assert check(transfer(received_at="2026-12-10 22:58:00")) == (400, "INVALID_FIELD")


# ================================================================ UNKNOWN_TYPE


def test_unknown_type():
    assert check(transfer(type="WIRE_TRANSFER")) == (400, "UNKNOWN_TYPE")


@pytest.mark.parametrize("typ", ["wire_transfer", "transfer", "LOGIN ", "Session_Start", ""])
def test_unknown_type_variants(typ):
    assert check(transfer(type=typ)) == (400, "UNKNOWN_TYPE")


@pytest.mark.parametrize("typ", ["ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY",
                                 "CARD_TXN", "DEVICE_CHANGE", "LOGIN", "MFS_CASHOUT",
                                 "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE",
                                 "SALARY_CREDIT", "SESSION_END", "SESSION_START",
                                 "SIM_SWAP", "TRANSFER"])
def test_every_known_type_is_not_unknown_type(typ):
    """Each of the 15 types must get past the UNKNOWN_TYPE gate."""
    err = check(transfer(type=typ))
    assert err is None or err[1] != "UNKNOWN_TYPE"


# ================================================================ MISSING_FIELD


def test_transfer_missing_rail():
    ev = transfer()
    del ev["rail"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_transfer_null_device_id_is_missing_field():
    """night_8 delivery 8: a null value counts as missing."""
    assert check(transfer(device_id=None)) == (400, "MISSING_FIELD")


@pytest.mark.parametrize("field", ["customer", "account_id", "amount", "rail",
                                   "device_id", "geo", "counterparty"])
def test_transfer_missing_required(field):
    ev = transfer()
    del ev[field]
    assert check(ev) == (400, "MISSING_FIELD")


@pytest.mark.parametrize("field", ["customer", "account_id", "amount", "rail",
                                   "device_id", "geo", "counterparty"])
def test_transfer_null_required(field):
    ev = transfer()
    ev[field] = None
    assert check(ev) == (400, "MISSING_FIELD")


def test_memo_absent_is_ok():
    ev = transfer()
    ev.pop("memo", None)
    assert check(ev) is None


def test_memo_null_is_ok():
    assert check(transfer(memo=None)) is None


def test_counterparty_first_seen_key_required():
    ev = transfer()
    del ev["counterparty"]["first_seen"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_counterparty_first_seen_null_is_ok():
    assert check(transfer(counterparty=counterparty(first_seen=None))) is None


def test_counterparty_first_seen_valid_date_is_ok():
    assert check(transfer(counterparty=counterparty(first_seen="2026-12-01"))) is None


def test_counterparty_first_seen_bad_date_is_invalid():
    assert check(transfer(counterparty=counterparty(first_seen="2026-13-01"))) == \
        (400, "INVALID_FIELD")


def test_counterparty_first_seen_not_a_date_is_invalid():
    assert check(transfer(counterparty=counterparty(first_seen="01/12/2026"))) == \
        (400, "INVALID_FIELD")


def test_customer_missing_field():
    ev = transfer()
    del ev["customer"]["home_geo"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_customer_null_field():
    ev = transfer()
    ev["customer"]["segment"] = None
    assert check(ev) == (400, "MISSING_FIELD")


def test_login_missing_success():
    ev = envelope(type="LOGIN", customer=customer(), device_id="D-1",
                  geo="Dhaka", success=True)
    del ev["success"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_login_missing_device_id():
    ev = envelope(type="LOGIN", customer=customer(), device_id="D-1",
                  geo="Dhaka", success=True)
    del ev["device_id"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_analyst_verdict_missing_verdict():
    ev = envelope(type="ANALYST_VERDICT", ref_seq=3, verdict="FRAUD")
    del ev["verdict"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_analyst_verdict_missing_ref_seq():
    ev = envelope(type="ANALYST_VERDICT", ref_seq=3, verdict="FRAUD")
    del ev["ref_seq"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_bill_pay_missing_biller_category():
    ev = envelope(type="BILL_PAY", customer=customer(), account_id="A-1",
                  amount=100, biller_category="ELECTRICITY")
    del ev["biller_category"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_card_txn_missing_merchant():
    ev = envelope(type="CARD_TXN", customer=customer(), account_id="A-1",
                  amount=100, card_id="K-1", entry_mode="ONLINE",
                  merchant={"id": "M-1", "category": "GROCERY", "country": "BD"})
    del ev["merchant"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_card_txn_missing_entry_mode():
    ev = envelope(type="CARD_TXN", customer=customer(), account_id="A-1",
                  amount=100, card_id="K-1", entry_mode="ONLINE",
                  merchant={"id": "M-1", "category": "GROCERY", "country": "BD"})
    del ev["entry_mode"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_mfs_cashout_missing_agent_id():
    ev = envelope(type="MFS_CASHOUT", customer=customer(), account_id="A-1",
                  amount=100, geo="Dhaka", agent_id="AG-1")
    del ev["agent_id"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_device_change_missing_new_device_id():
    ev = envelope(type="DEVICE_CHANGE", customer=customer(), old_device_id="D-1",
                  new_device_id="D-2")
    del ev["new_device_id"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_password_reset_missing_method():
    ev = envelope(type="PASSWORD_RESET", customer=customer(), device_id="D-1",
                  method="SMS_OTP")
    del ev["method"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_beneficiary_add_missing_beneficiary():
    ev = envelope(type="BENEFICIARY_ADD", customer=customer(),
                  beneficiary={"account_id": "A-2", "bank": "E", "name": "N"})
    del ev["beneficiary"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_salary_credit_missing_source():
    ev = envelope(type="SALARY_CREDIT", customer=customer(), account_id="A-1",
                  amount=100, source="ACME")
    del ev["source"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_remittance_in_missing_source_country():
    ev = envelope(type="REMITTANCE_IN", customer=customer(), account_id="A-1",
                  amount=100, source_country="SA")
    del ev["source_country"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_sim_swap_missing_customer():
    ev = envelope(type="SIM_SWAP", customer=customer())
    del ev["customer"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_session_start_missing_config():
    ev = envelope(type="SESSION_START", config={"night_start": TS,
                                                "night_end": "2026-12-11T04:00:00+06:00",
                                                "hold_capacity_per_hour": 5,
                                                "gap_timeout_ms": 1500,
                                                "accounts": [], "rules": {}})
    del ev["config"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_rules_update_missing_rules():
    ev = envelope(type="RULES_UPDATE", rules={})
    del ev["rules"]
    assert check(ev) == (400, "MISSING_FIELD")


def test_session_end_takes_no_extra_fields():
    assert check(envelope(type="SESSION_END")) is None


# ================================================================ INVALID_FIELD


def test_amount_float_is_invalid():
    """night_8 delivery 9."""
    assert check(transfer(amount=12500.5)) == (400, "INVALID_FIELD")


def test_amount_zero_is_invalid():
    """night_8 delivery 12."""
    assert check(transfer(amount=0)) == (400, "INVALID_FIELD")


def test_amount_negative_is_invalid():
    assert check(transfer(amount=-1)) == (400, "INVALID_FIELD")


def test_amount_bool_is_invalid():
    assert check(transfer(amount=True)) == (400, "INVALID_FIELD")


def test_amount_string_is_invalid():
    assert check(transfer(amount="3000")) == (400, "INVALID_FIELD")


def test_unknown_rail_is_invalid():
    """night_8 delivery 13."""
    assert check(transfer(rail="SWIFT")) == (400, "INVALID_FIELD")


def test_rail_wrong_case_is_invalid():
    assert check(transfer(rail="npsb")) == (400, "INVALID_FIELD")


def test_memo_wrong_type_is_invalid():
    assert check(transfer(memo=5)) == (400, "INVALID_FIELD")


def test_customer_account_age_days_bool_is_invalid():
    ev = transfer()
    ev["customer"]["account_age_days"] = True
    assert check(ev) == (400, "INVALID_FIELD")


def test_customer_avg_monthly_out_string_is_invalid():
    ev = transfer()
    ev["customer"]["avg_monthly_out"] = "20000"
    assert check(ev) == (400, "INVALID_FIELD")


def test_customer_bad_segment_is_invalid():
    ev = transfer()
    ev["customer"]["segment"] = "STUDENTX"
    assert check(ev) == (400, "INVALID_FIELD")


def test_customer_bad_age_band_is_invalid():
    ev = transfer()
    ev["customer"]["age_band"] = "65+"
    assert check(ev) == (400, "INVALID_FIELD")


def test_customer_block_not_an_object_is_invalid():
    assert check(transfer(customer="C-1")) == (400, "INVALID_FIELD")


def test_counterparty_block_not_an_object_is_invalid():
    assert check(transfer(counterparty="X-10")) == (400, "INVALID_FIELD")


def test_login_success_not_bool_is_invalid():
    ev = envelope(type="LOGIN", customer=customer(), device_id="D-1",
                  geo="Dhaka", success="yes")
    assert check(ev) == (400, "INVALID_FIELD")


def test_login_success_int_is_invalid():
    ev = envelope(type="LOGIN", customer=customer(), device_id="D-1",
                  geo="Dhaka", success=1)
    assert check(ev) == (400, "INVALID_FIELD")


def test_bad_entry_mode_is_invalid():
    ev = envelope(type="CARD_TXN", customer=customer(), account_id="A-1",
                  amount=100, card_id="K-1", entry_mode="ATM",
                  merchant={"id": "M-1", "category": "GROCERY", "country": "BD"})
    assert check(ev) == (400, "INVALID_FIELD")


def test_bad_verdict_is_invalid():
    ev = envelope(type="ANALYST_VERDICT", ref_seq=3, verdict="MAYBE")
    assert check(ev) == (400, "INVALID_FIELD")


def test_ref_seq_bool_is_invalid():
    ev = envelope(type="ANALYST_VERDICT", ref_seq=True, verdict="FRAUD")
    assert check(ev) == (400, "INVALID_FIELD")


def test_ref_seq_zero_is_invalid():
    ev = envelope(type="ANALYST_VERDICT", ref_seq=0, verdict="FRAUD")
    assert check(ev) == (400, "INVALID_FIELD")


def test_rules_update_rules_not_an_object_is_invalid():
    ev = envelope(type="RULES_UPDATE", rules=[1, 2])
    assert check(ev) == (400, "INVALID_FIELD")


def test_session_start_config_not_an_object_is_invalid():
    assert check(envelope(type="SESSION_START", config="x")) == (400, "INVALID_FIELD")


def test_session_start_missing_accounts_is_missing_field():
    ev = envelope(type="SESSION_START", config={"night_start": TS,
                                                "night_end": "2026-12-11T04:00:00+06:00",
                                                "hold_capacity_per_hour": 5,
                                                "gap_timeout_ms": 1500,
                                                "rules": {}})
    assert check(ev) == (400, "MISSING_FIELD")


def test_session_start_accounts_not_a_list_is_invalid():
    ev = envelope(type="SESSION_START", config={"night_start": TS,
                                                "night_end": "2026-12-11T04:00:00+06:00",
                                                "hold_capacity_per_hour": 5,
                                                "gap_timeout_ms": 1500,
                                                "accounts": {},
                                                "rules": {}})
    assert check(ev) == (400, "INVALID_FIELD")


def test_session_start_account_missing_balance_is_missing_field():
    ev = envelope(type="SESSION_START", config={"night_start": TS,
                                                "night_end": "2026-12-11T04:00:00+06:00",
                                                "hold_capacity_per_hour": 5,
                                                "gap_timeout_ms": 1500,
                                                "accounts": [{"account_id": "A-1",
                                                              "customer_id": "C-1"}],
                                                "rules": {}})
    assert check(ev) == (400, "MISSING_FIELD")


def test_session_start_bad_hold_capacity_is_invalid():
    ev = envelope(type="SESSION_START", config={"night_start": TS,
                                                "night_end": "2026-12-11T04:00:00+06:00",
                                                "hold_capacity_per_hour": "5",
                                                "gap_timeout_ms": 1500,
                                                "accounts": [], "rules": {}})
    assert check(ev) == (400, "INVALID_FIELD")


def test_session_start_bad_night_start_is_invalid():
    ev = envelope(type="SESSION_START", config={"night_start": "2026-12-10 22:30:00",
                                                "night_end": "2026-12-11T04:00:00+06:00",
                                                "hold_capacity_per_hour": 5,
                                                "gap_timeout_ms": 1500,
                                                "accounts": [], "rules": {}})
    assert check(ev) == (400, "INVALID_FIELD")


# ================================================================ UNKNOWN_SESSION


def test_unknown_session():
    """night_8 delivery 18."""
    assert check(transfer(session_id="S-899")) == (400, "UNKNOWN_SESSION")


def test_unknown_session_on_login():
    ev = envelope(session_id="S-899", type="LOGIN", customer=customer(),
                  device_id="D-1", geo="Dhaka", success=True)
    assert check(ev) == (400, "UNKNOWN_SESSION")


def test_session_start_is_never_unknown_session():
    ev = envelope(type="SESSION_START", config={"night_start": TS,
                                                "night_end": "2026-12-11T04:00:00+06:00",
                                                "hold_capacity_per_hour": 5,
                                                "gap_timeout_ms": 1500,
                                                "accounts": [], "rules": {}})
    assert check(ev, sessions()) is None


# ================================================================ UNKNOWN_ACCOUNT


def test_unknown_account():
    """night_8 delivery 19."""
    assert check(transfer(account_id="A-99")) == (400, "UNKNOWN_ACCOUNT")


def test_unknown_internal_counterparty_account():
    """night_8 delivery 20."""
    ev = transfer(rail="INTERNAL", counterparty=counterparty("A-77"))
    assert check(ev) == (400, "UNKNOWN_ACCOUNT")


def test_known_internal_counterparty_account_is_ok():
    ev = transfer(rail="INTERNAL", counterparty=counterparty("A-2"))
    assert check(ev) is None


def test_external_counterparty_is_ok():
    ev = transfer(rail="NPSB", counterparty=counterparty("X-10"))
    assert check(ev) is None


def test_unknown_account_on_salary_credit():
    ev = envelope(type="SALARY_CREDIT", customer=customer(), account_id="A-99",
                  amount=100, source="ACME")
    assert check(ev) == (400, "UNKNOWN_ACCOUNT")


def test_unknown_account_on_card_txn():
    ev = envelope(type="CARD_TXN", customer=customer(), account_id="A-99",
                  amount=100, card_id="K-1", entry_mode="POS",
                  merchant={"id": "M-1", "category": "GROCERY", "country": "BD"})
    assert check(ev) == (400, "UNKNOWN_ACCOUNT")


# ================================================================ night_8 regression


def _night8():
    return json.loads(NIGHT_8.read_text(encoding="utf-8"))


def _night8_rejected():
    out = []
    for d in _night8()["deliveries"]:
        if isinstance(d, dict) and d.get("wave") in ("rej", "raw"):
            out.append(d)
    return out


def test_night8_has_rejected_cases():
    assert len(_night8_rejected()) == 12


@pytest.mark.parametrize("d", _night8_rejected(),
                         ids=[f"d{i}" for i in range(len(_night8_rejected()))])
def test_night8_rejected_events(d):
    """Every rejected event of night_8 gets exactly the expected error."""
    ev = d["event"]
    if d.get("wave") == "raw":
        # Raw body: not valid JSON, or valid JSON that is not an object.
        # main.py answers MALFORMED_JSON before validate() is ever called.
        assert d["status"] == 400 and d["body"] == {"error": "MALFORMED_JSON"}
        return
    sess = sessions(session("S-801"), session("S-802"))
    assert V.validate(ev, sess) == (400, d["body"]["error"])


def test_night8_rejected_events_literal_expected_codes():
    """The exact mapping the night_8 fixture asserts."""
    expected = {
        4: "MISSING_FIELD",    # TRANSFER without rail
        8: "MISSING_FIELD",    # device_id: null
        9: "INVALID_FIELD",    # amount 12500.5
        12: "INVALID_FIELD",   # amount 0
        13: "INVALID_FIELD",   # rail SWIFT
        14: "INVALID_FIELD",   # ts "2026-12-10 22:58:00"
        17: "UNKNOWN_TYPE",    # WIRE_TRANSFER
        18: "UNKNOWN_SESSION",  # S-899
        19: "UNKNOWN_ACCOUNT",  # account_id A-99
        20: "UNKNOWN_ACCOUNT",  # INTERNAL counterparty A-77
    }
    dels = _night8()["deliveries"]
    sess = sessions(session("S-801"), session("S-802"))
    for idx, code in expected.items():
        ev = dels[idx]["event"]
        assert V.validate(ev, sess) == (400, code), f"delivery {idx}"


def test_night8_valid_events_pass_validation():
    """The accepted deliveries of night_8 must all validate cleanly."""
    sess = sessions(session("S-801"), session("S-802"))
    n = 0
    for d in _night8()["deliveries"]:
        if not isinstance(d, dict) or d.get("wave") != "seq":
            continue
        ev = d["event"]
        if ev.get("type") == "SESSION_START":
            # SESSION_START creates its own session.
            assert V.validate(ev, sess) is None, d
        else:
            assert V.validate(ev, sess) is None, d
        n += 1
    assert n == 23


# ================================================================ contract


def test_returns_tuple_of_int_and_str():
    err = check(transfer(type="NOPE"))
    assert isinstance(err, tuple) and len(err) == 2
    assert isinstance(err[0], int) and err[0] == 400
    assert isinstance(err[1], str)


def test_never_raises_on_odd_input():
    for ev in ({}, {"session_id": None}, {"seq": "x"}, {"type": 5},
               {"session_id": "S-1", "seq": 1, "type": "LOGIN", "ts": TS,
                "received_at": TS, "customer": 5}):
        err = V.validate(ev, sessions(session()))
        assert err is None or (err[0] == 400 and isinstance(err[1], str))


def test_unknown_extra_fields_are_ignored():
    ev = transfer(unexpected_field="whatever", another={"a": 1})
    assert check(ev) is None


# ================================================================ integration

# A 400 event must not take its seq turn, must not be stored, must not enter
# the history and must not change state (Problem Statement §8.4). A later valid
# event with the same seq must be answered 200, not 409 STALE_SEQ.
# This exercises the real sequencer, which calls validate() first.


def _sess_start():
    return {"session_id": "S-1", "seq": 1, "type": "SESSION_START",
            "ts": "2026-12-10T22:30:00+06:00",
            "received_at": "2026-12-10T22:30:00+06:00",
            "config": {"night_start": "2026-12-10T22:30:00+06:00",
                       "night_end": "2026-12-11T04:00:00+06:00",
                       "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
                       "accounts": [{"account_id": "A-1", "customer_id": "C-1",
                                     "balance": 100000}],
                       "rules": {"version": "R-1",
                                 "default": {"decision": "APPROVE", "reason": "NONE"},
                                 "rules": []}}}


def _tr(seq, amount=3000, **kw):
    ev = {"session_id": "S-1", "seq": seq, "type": "TRANSFER",
          "ts": TS, "received_at": TS, "customer": customer(),
          "account_id": "A-1", "amount": amount, "rail": "NPSB",
          "device_id": "D-1", "geo": "Dhaka",
          "counterparty": counterparty()}
    ev.update(kw)
    return ev


def test_rejected_event_does_not_take_its_seq_turn():
    """A 400 changes no state and does not consume the seq (Problem §8.4)."""
    import asyncio
    from app import sequencer
    from app.session import SESSIONS

    async def go():
        SESSIONS.clear()
        sequencer._RT.clear()
        try:
            await sequencer.submit(_sess_start())
            bad = _tr(2)
            del bad["rail"]  # MISSING_FIELD
            r_bad = await sequencer.submit(bad)
            s = SESSIONS["S-1"]
            after_400 = (s.next_seq, len(s.history), sorted(s.responses.keys()))
            r_good = await sequencer.submit(_tr(2))
            return r_bad, after_400, r_good, s.next_seq
        finally:
            SESSIONS.clear()
            sequencer._RT.clear()

    r_bad, after_400, r_good, next_seq = asyncio.run(go())
    assert r_bad == (400, {"error": "MISSING_FIELD"})
    # the turn was NOT taken, nothing was stored, history untouched
    assert after_400 == (2, 1, [1])
    # the valid event with the same seq is answered 200, not 409 STALE_SEQ
    assert r_good[0] == 200
    assert next_seq == 3


def test_rejected_event_does_not_change_the_balance():
    import asyncio
    from app import sequencer
    from app.session import SESSIONS

    async def go():
        SESSIONS.clear()
        sequencer._RT.clear()
        try:
            await sequencer.submit(_sess_start())
            for bad in ({"type": "WIRE_TRANSFER"}, {"amount": 0},
                        {"amount": 12.5}, {"rail": "SWIFT"},
                        {"session_id": "S-404"}):
                ev = _tr(2, **bad)
                await sequencer.submit(ev)
            return dict(SESSIONS["S-1"].balances)
        finally:
            SESSIONS.clear()
            sequencer._RT.clear()

    assert asyncio.run(go()) == {"A-1": 100000}



# ================================================================ audit additions (a-3)


def _valid_events():
    """One fully valid event per Problem Statement 7.3 type (15 types)."""
    c, m = customer(), {"id": "M-1", "category": "GROCERY", "country": "BD"}
    return {
        "ANALYST_VERDICT": {"ref_seq": 2, "verdict": "FRAUD"},
        "BENEFICIARY_ADD": {"customer": c, "beneficiary": {"account_id": "X-1", "bank": "B", "name": "N"}},
        "BILL_PAY": {"customer": c, "account_id": "A-1", "amount": 5, "biller_category": "ELECTRICITY"},
        "CARD_TXN": {"customer": c, "account_id": "A-1", "amount": 5, "card_id": "K-1",
                     "merchant": m, "entry_mode": "POS"},
        "DEVICE_CHANGE": {"customer": c, "old_device_id": "D-1", "new_device_id": "D-2"},
        "LOGIN": {"customer": c, "device_id": "D-1", "geo": "Dhaka", "success": True},
        "MFS_CASHOUT": {"customer": c, "account_id": "A-1", "amount": 5, "agent_id": "AG-1", "geo": "Dhaka"},
        "PASSWORD_RESET": {"customer": c, "device_id": "D-1", "method": "SMS_OTP"},
        "REMITTANCE_IN": {"customer": c, "account_id": "A-1", "amount": 5, "source_country": "SA"},
        "RULES_UPDATE": {"rules": {"version": "R-2", "default": {"decision": "APPROVE", "reason": "NONE"},
                                   "rules": []}},
        "SALARY_CREDIT": {"customer": c, "account_id": "A-1", "amount": 5, "source": "ACME"},
        "SESSION_END": {},
        "SESSION_START": {"config": session().config},
        "SIM_SWAP": {"customer": c},
        "TRANSFER": {"customer": c, "account_id": "A-1", "amount": 5, "rail": "NPSB", "device_id": "D-1",
                     "geo": "Dhaka", "counterparty": counterparty()},
    }


def test_exactly_15_types_in_problem_7_3():
    assert len(_valid_events()) == 15 == len(V.EVENT_TYPES)


@pytest.mark.parametrize("typ", sorted(_valid_events()))
def test_each_type_valid_and_each_required_field_missing_or_null(typ):
    body = _valid_events()[typ]
    base = envelope(type=typ, **body)
    assert check(base) is None
    for f in body:
        for bad in ("absent", "null"):
            ev = dict(base)
            if bad == "absent":
                del ev[f]
            else:
                ev[f] = None
            assert check(ev) == (400, "MISSING_FIELD"), (typ, f, bad)


def test_negative_avg_monthly_out_is_invalid():
    ev = transfer()
    ev["customer"]["avg_monthly_out"] = -1
    assert check(ev) == (400, "INVALID_FIELD")


def test_zero_avg_monthly_out_is_ok():
    ev = transfer()
    ev["customer"]["avg_monthly_out"] = 0
    assert check(ev) is None


@pytest.mark.parametrize("bad", ["2026-12-10T22:40:00+06:00\n", "٢026-12-10T22:40:00+06:00"])
def test_timestamp_newline_or_unicode_digit_invalid(bad):
    assert check(transfer(ts=bad)) == (400, "INVALID_FIELD")


def test_first_seen_trailing_newline_invalid():
    assert check(transfer(counterparty=counterparty(first_seen="2026-12-01\n"))) == (400, "INVALID_FIELD")


def test_validate_never_raises_on_junk():
    junk = [None, 0, -1, 10**400, 1.5, True, "", "\ud800", "é" * 5, [], {}, [None],
            {"a": {}}, float("nan")]
    import random
    rnd = random.Random(7)
    for typ, body in _valid_events().items():
        base = envelope(type=typ, **body)
        for _ in range(300):
            ev = {k: (rnd.choice(junk) if rnd.random() < .25 else v) for k, v in base.items()}
            if isinstance(ev.get("customer"), dict):
                ev["customer"] = {k: (rnd.choice(junk) if rnd.random() < .25 else v)
                                  for k, v in ev["customer"].items()}
            err = V.validate(ev, sessions(session()))
            assert err is None or (err[0] == 400 and isinstance(err[1], str))
    for s in (None, 1, "x", []):
        assert V.validate(s, {}) == (400, "MALFORMED_JSON")
