"""Red-team tests for app/features.py (written from docs/Night_Watch_Rule_Language.pdf, not from the implementation).
Parts: A event.*/built-ins, B out-payment family, C card family, D login/device family, E cash-out/payee/memo family."""
# Shared helpers for tests/test_features_redteam.py (assembled from parts). Part files assume these names exist.
from datetime import datetime, timedelta
import pytest
from app.features import get_fact
from app.models import MISSING, DHAKA
from app.session import Session

T0 = datetime(2026, 12, 10, 23, 0, 0, tzinfo=DHAKA)  # "now" of the current event unless a test says otherwise


def iso(dt):
    return dt.isoformat()


def at(minutes=0, seconds=0, base=None):
    """ISO ts `minutes`/`seconds` AFTER base (default T0); negative = before."""
    return iso((base or T0) + timedelta(minutes=minutes, seconds=seconds))


def sess(history=(), balances=None, confirmed_fraud=(), beneficiary_adds=()):
    s = Session("S-RT", {}, balances=dict(balances or {"A-1": 100000}))
    s.history = list(history)
    s.confirmed_fraud = set(confirmed_fraud)
    s.beneficiary_adds = list(beneficiary_adds)
    return s


CUST = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 1000,
        "last_active_days": 1, "avg_monthly_out": 30000, "home_geo": "Dhaka"}


def ev(type, ts, seq=1, customer=None, **fields):
    """Build a valid-looking event. Pass account_id=/amount=/device_id=/card_id=/counterparty={...}/success=... as kwargs.
    Pass key=None?? no: to OMIT a field simply do not pass it; to pass JSON null pass key=None."""
    e = {"session_id": "S-RT", "seq": seq, "type": type, "ts": ts, "received_at": ts,
         "customer": dict(customer or CUST)}
    e.update(fields)
    return e


def transfer(ts, amount=1000, account_id="A-1", cp="X-1", first_seen=None, device_id="D-1", **kw):
    return ev("TRANSFER", ts, account_id=account_id, amount=amount, rail="NPSB", device_id=device_id, geo="Dhaka",
              counterparty={"account_id": cp, "bank": "B", "name": "N", "first_seen": first_seen}, **kw)


def cashout(ts, amount=1000, account_id="A-1", agent_id="AG-1", **kw):
    return ev("MFS_CASHOUT", ts, account_id=account_id, amount=amount, agent_id=agent_id, geo="Dhaka", **kw)


def card(ts, amount=1000, account_id="A-1", card_id="K-1", **kw):
    return ev("CARD_TXN", ts, account_id=account_id, amount=amount, card_id=card_id,
              merchant={"id": "M-1", "category": "GROCERY", "country": "BD"}, entry_mode="POS", **kw)


def bill(ts, amount=1000, account_id="A-1", **kw):
    return ev("BILL_PAY", ts, account_id=account_id, amount=amount, biller_category="ELECTRICITY", **kw)


def login(ts, success=True, device_id="D-1", **kw):
    return ev("LOGIN", ts, device_id=device_id, geo="Dhaka", success=success, **kw)


def sim_swap(ts, **kw):
    return ev("SIM_SWAP", ts, **kw)


def device_change(ts, old="D-0", new="D-1", **kw):
    return ev("DEVICE_CHANGE", ts, old_device_id=old, new_device_id=new, **kw)


def pw_reset(ts, method="SMS_OTP", device_id="D-1", **kw):
    return ev("PASSWORD_RESET", ts, device_id=device_id, method=method, **kw)


def other_customer(cid="C-2"):
    return {**CUST, "id": cid}


# ======================= part A =======================
# ---- Part A: event.* paths and the 8 built-in facts ----


def _a_g(name, e, s=None):
    return get_fact(name, e, s if s is not None else sess())


def _a_cur(**kw):
    return transfer(at(), first_seen="2026-12-09", **kw)


def _a_add(ts, acc="X-1", customer=None, seq=1):
    return ev("BENEFICIARY_ADD", ts, seq=seq, customer=customer,
              beneficiary={"account_id": acc, "bank": "B", "name": "N"})


# ---------------- event.<path> ----------------

def test_rt_event_path_present_scalar():
    """RT event.<path> | RL: Any field of the current event by its dotted path"""
    e = _a_cur(amount=1234)
    assert _a_g("event.amount", e) == 1234
    assert _a_g("event.rail", e) == "NPSB"
    assert _a_g("event.type", e) == "TRANSFER"


def test_rt_event_path_absent_missing():
    """RT event.<path> | RL: A path that is absent in this event ... is missing"""
    e = _a_cur()
    assert _a_g("event.memo", e) is MISSING
    assert _a_g("event.nonexistent", e) is MISSING


def test_rt_event_path_null_missing():
    """RT event.<path> | RL: ... or whose value is null, is missing"""
    e = _a_cur(memo=None)
    assert "memo" in e
    assert _a_g("event.memo", e) is MISSING


def test_rt_event_path_empty_string_present():
    """RT event.<path> | RL: An empty string "" is present"""
    e = _a_cur(memo="")
    assert _a_g("event.memo", e) == ""


def test_rt_event_path_zero_and_false_present():
    """RT event.<path> | RL: absent or null is missing (0 and false are present)"""
    e = login(at(), success=False)
    e["amount"] = 0
    assert _a_g("event.success", e) is False
    assert _a_g("event.amount", e) == 0
    assert _a_g("event.amount", e) is not MISSING


def test_rt_event_path_bool_and_int_types_kept():
    """RT event.<path> | RL: Types are strict: booleans are not numbers"""
    ok = login(at(), success=True)
    assert type(_a_g("event.success", ok)) is bool
    t = _a_cur(amount=5)
    assert type(_a_g("event.amount", t)) is int


def test_rt_event_path_big_int():
    """RT event.<path> | RL: All numbers are whole numbers, may exceed 32 bits"""
    e = _a_cur(amount=10 ** 12)
    assert _a_g("event.amount", e) == 10 ** 12


def test_rt_event_path_nested_customer():
    """RT event.<path> | RL: event.customer.segment"""
    e = _a_cur()
    assert _a_g("event.customer.segment", e) == "SALARIED"
    assert _a_g("event.customer.id", e) == "C-1"
    assert _a_g("event.customer.avg_monthly_out", e) == 30000
    assert _a_g("event.customer.home_geo", e) == "Dhaka"


def test_rt_event_path_nested_merchant_and_counterparty():
    """RT event.<path> | RL: event.merchant.country"""
    c = card(at())
    assert _a_g("event.merchant.country", c) == "BD"
    assert _a_g("event.merchant.category", c) == "GROCERY"
    t = _a_cur()
    assert _a_g("event.counterparty.account_id", t) == "X-1"
    assert _a_g("event.counterparty.bank", t) == "B"


def test_rt_event_path_nested_null_leaf_missing():
    """RT event.<path> | RL: whose value is null, is missing (nested)"""
    e = transfer(at(), first_seen=None)
    assert _a_g("event.counterparty.first_seen", e) is MISSING
    e2 = _a_cur()
    e2["customer"]["home_geo"] = None
    assert _a_g("event.customer.home_geo", e2) is MISSING


def test_rt_event_path_field_on_other_event_type_missing():
    """RT event.<path> | RL: a fact that does not apply to the event (merchant category on a TRANSFER) is missing"""
    assert _a_g("event.merchant.category", _a_cur()) is MISSING
    assert _a_g("event.counterparty.account_id", card(at())) is MISSING
    assert _a_g("event.success", _a_cur()) is MISSING
    assert _a_g("event.agent_id", card(at())) is MISSING


def test_rt_event_path_through_scalar_missing():
    """RT event.<path> | RL: absent path is missing (descending into a scalar)"""
    e = _a_cur()
    assert _a_g("event.amount.x", e) is MISSING
    assert _a_g("event.rail.x.y", e) is MISSING


def test_rt_event_path_list_on_the_way_missing():
    """RT event.<path> | RL: Array elements cannot be addressed."""
    e = _a_cur()
    e["tags"] = [{"k": "v"}, {"k": "w"}]
    assert _a_g("event.tags.0.k", e) is MISSING
    assert _a_g("event.tags.k", e) is MISSING
    assert _a_g("event.tags.0", e) is MISSING


def test_rt_event_path_list_leaf_missing():
    """RT event.<path> | RL: Array elements cannot be addressed. (the array itself is no scalar fact either)"""
    e = _a_cur()
    e["items"] = ["a", "b"]
    assert _a_g("event.items", e) is MISSING


def test_rt_event_path_empty_segment_missing():
    """RT event.<path> | RL: Anything else counts as missing"""
    e = _a_cur()
    assert _a_g("event.", e) is MISSING
    assert _a_g("event..amount", e) is MISSING
    assert _a_g("event.amount.", e) is MISSING
    assert _a_g("event", e) is MISSING


def test_rt_event_path_prefix_case_sensitive():
    """RT event.<path> | RL: Anything else counts as missing (keywords are exact)"""
    e = _a_cur()
    assert _a_g("Event.amount", e) is MISSING
    assert _a_g("EVENT.amount", e) is MISSING
    assert _a_g(" event.amount", e) is MISSING
    assert _a_g("event.Amount", e) is MISSING


def test_rt_unknown_names_missing():
    """RT unknown fact | RL: Anything else counts as missing"""
    e = _a_cur()
    for n in ("undefined.x", "f.nope", "", "txn.nope", "account.nope", "counterparty.nope",
              "account.balance.x", "txn.hour ", "f.", "x"):
        assert _a_g(n, e) is MISSING, n


def test_rt_get_fact_junk_inputs_never_raise():
    """RT get_fact | RL: (task) Never raise. Anything unknown -> MISSING"""
    s = sess()
    e = _a_cur()
    assert get_fact(None, e, s) is MISSING
    assert get_fact(123, e, s) is MISSING
    assert get_fact(["event.amount"], e, s) is MISSING
    assert get_fact(b"event.amount", e, s) is MISSING
    assert get_fact("event.amount", None, s) is MISSING
    assert get_fact("event.amount", "str", s) is MISSING
    assert get_fact("event.amount", [], s) is MISSING
    assert get_fact("event.amount", {}, s) is MISSING
    assert get_fact("txn.hour", {}, s) is MISSING
    assert get_fact("account.balance", {}, s) is MISSING
    assert get_fact("counterparty.is_new", {"type": "TRANSFER"}, s) is MISSING


def test_rt_get_fact_junk_event_contents_never_raise():
    """RT get_fact | RL: (task) Never raise, on malformed event contents"""
    s = sess()
    for bad in (None, 5, "x", [], {}):
        e = transfer(at(), amount=100)
        e["customer"] = bad
        e["counterparty"] = bad
        e["ts"] = bad if bad != {} else "garbage"
        for n in ("event.customer.id", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
                  "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
                  "counterparty.mins_since_beneficiary_add"):
            get_fact(n, e, s)  # must not raise
    e = transfer("not-a-timestamp", amount=100, first_seen="2026-12-09")
    for n in ("txn.hour", "counterparty.first_seen_days", "counterparty.mins_since_beneficiary_add"):
        assert get_fact(n, e, s) is MISSING


# ---------------- account.balance ----------------

def test_rt_account_balance_value_per_money_out_type():
    """RT account.balance | RL: What the customer could still spend from account_id just before this event."""
    s = sess(balances={"A-1": 4321})
    for e in (transfer(at()), cashout(at()), card(at()), bill(at())):
        v = get_fact("account.balance", e, s)
        assert v == 4321 and type(v) is int, e["type"]


def test_rt_account_balance_uses_events_own_account():
    """RT account.balance | RL: What the customer could still spend from account_id"""
    s = sess(balances={"A-1": 111, "A-2": 222})
    assert get_fact("account.balance", transfer(at(), account_id="A-2"), s) == 222
    assert get_fact("account.balance", transfer(at(), account_id="A-1"), s) == 111


def test_rt_account_balance_zero_is_a_value():
    """RT account.balance | RL: integer ... What the customer could still spend (0 is a value)"""
    s = sess(balances={"A-1": 0})
    v = get_fact("account.balance", transfer(at()), s)
    assert v == 0 and v is not MISSING and type(v) is int


def test_rt_account_balance_not_money_out_missing():
    """RT account.balance | RL: Money-out events only."""
    s = sess(balances={"A-1": 500, "C-1": 500})
    assert get_fact("account.balance", login(at()), s) is MISSING
    sal = ev("SALARY_CREDIT", at(), account_id="A-1", amount=100, source="ACME")
    rem = ev("REMITTANCE_IN", at(), account_id="A-1", amount=100, source_country="SA")
    assert get_fact("account.balance", sal, s) is MISSING
    assert get_fact("account.balance", rem, s) is MISSING
    assert get_fact("account.balance", sim_swap(at(), account_id="A-1"), s) is MISSING


def test_rt_account_balance_event_without_account_id_missing():
    """RT account.balance | RL: What the customer could still spend from account_id (none -> missing)"""
    e = transfer(at())
    del e["account_id"]
    assert get_fact("account.balance", e, sess()) is MISSING


# ---------------- txn.hour ----------------

def test_rt_txn_hour_basic_all_money_out():
    """RT txn.hour | RL: The hour a clock in Dhaka showed when the event happened, 0-23."""
    ts = "2026-12-10T14:35:20+06:00"
    for mk in (transfer, cashout, card, bill):
        v = get_fact("txn.hour", mk(ts), sess())
        assert v == 14 and type(v) is int, mk.__name__


def test_rt_txn_hour_boundary_235959_vs_000000():
    """RT txn.hour | RL: The hour a clock in Dhaka showed ... 0-23"""
    assert get_fact("txn.hour", transfer("2026-12-10T23:59:59+06:00"), sess()) == 23
    assert get_fact("txn.hour", transfer("2026-12-11T00:00:00+06:00"), sess()) == 0
    assert get_fact("txn.hour", transfer("2026-12-10T00:00:00+06:00"), sess()) == 0
    assert get_fact("txn.hour", transfer("2026-12-10T00:59:59+06:00"), sess()) == 0
    assert get_fact("txn.hour", transfer("2026-12-10T01:00:00+06:00"), sess()) == 1


def test_rt_txn_hour_other_offset_converted_to_dhaka():
    """RT txn.hour | RL: The hour a clock in Dhaka showed when the event happened"""
    # 18:00 UTC is 00:00 next day in Dhaka; 17:59:59 UTC is 23:59:59 Dhaka
    assert get_fact("txn.hour", transfer("2026-12-10T18:00:00+00:00"), sess()) == 0
    assert get_fact("txn.hour", transfer("2026-12-10T17:59:59+00:00"), sess()) == 23
    assert get_fact("txn.hour", transfer("2026-12-10T12:30:00+00:00"), sess()) == 18


def test_rt_txn_hour_not_money_out_missing():
    """RT txn.hour | RL: Money-out events only."""
    assert get_fact("txn.hour", login(at()), sess()) is MISSING
    sal = ev("SALARY_CREDIT", at(), account_id="A-1", amount=100, source="ACME")
    assert get_fact("txn.hour", sal, sess()) is MISSING
    assert get_fact("txn.hour", ev("BENEFICIARY_ADD", at(), beneficiary={"account_id": "X"}), sess()) is MISSING


# ---------------- txn.geo_is_home ----------------

def test_rt_geo_is_home_true_and_false_transfer_cashout():
    """RT txn.geo_is_home | RL: geo is exactly customer.home_geo. Money-out events that carry a geo"""
    s = sess()
    assert get_fact("txn.geo_is_home", transfer(at()), s) is True
    assert get_fact("txn.geo_is_home", cashout(at()), s) is True
    away = {**CUST, "home_geo": "Chattogram"}
    assert get_fact("txn.geo_is_home", transfer(at(), customer=away), s) is False
    assert get_fact("txn.geo_is_home", cashout(at(), customer=away), s) is False


def test_rt_geo_is_home_exact_match_only():
    """RT txn.geo_is_home | RL: geo is exactly customer.home_geo"""
    s = sess()
    for g in ("dhaka", "Dhaka ", " Dhaka", "DHAKA", "Dhaka City", ""):
        e = transfer(at())
        e["geo"] = g
        assert get_fact("txn.geo_is_home", e, s) is False, repr(g)


def test_rt_geo_is_home_no_geo_missing():
    """RT txn.geo_is_home | RL: Money-out events that carry a geo; missing on the others."""
    s = sess()
    e = transfer(at())
    del e["geo"]
    assert get_fact("txn.geo_is_home", e, s) is MISSING
    e2 = transfer(at())
    e2["geo"] = None
    assert get_fact("txn.geo_is_home", e2, s) is MISSING


def test_rt_geo_is_home_card_and_bill_without_geo_missing():
    """RT txn.geo_is_home | RL: missing on the others (CARD_TXN / BILL_PAY carry no geo)"""
    s = sess()
    assert get_fact("txn.geo_is_home", card(at()), s) is MISSING
    assert get_fact("txn.geo_is_home", bill(at()), s) is MISSING


def test_rt_geo_is_home_not_money_out_missing():
    """RT txn.geo_is_home | RL: Money-out events that carry a geo (a LOGIN carries geo but is not money-out)"""
    assert get_fact("txn.geo_is_home", login(at()), sess()) is MISSING


def test_rt_geo_is_home_home_geo_absent_missing():
    """RT txn.geo_is_home | RL: geo is exactly customer.home_geo (no home_geo -> nothing to compare)"""
    e = transfer(at())
    del e["customer"]["home_geo"]
    assert get_fact("txn.geo_is_home", e, sess()) is MISSING


# ---------------- txn.amount_pct_of_monthly_avg ----------------

def _a_pct(amount, avg, mk=transfer):
    e = mk(at(), amount=amount)
    e["customer"]["avg_monthly_out"] = avg
    return get_fact("txn.amount_pct_of_monthly_avg", e, sess())


def test_rt_pct_basic_and_type():
    """RT txn.amount_pct_of_monthly_avg | RL: floor(amount x 100 / max(1, avg_monthly_out))"""
    v = _a_pct(15000, 30000)
    assert v == 50 and type(v) is int
    assert _a_pct(30000, 30000) == 100
    assert _a_pct(90000, 30000) == 300


def test_rt_pct_floor_not_round():
    """RT txn.amount_pct_of_monthly_avg | RL: floor(amount x 100 / max(1, avg_monthly_out))"""
    assert _a_pct(299, 30000) == 0       # 0.996 -> 0
    assert _a_pct(300, 30000) == 1
    assert _a_pct(1000, 30000) == 3      # 3.33
    assert _a_pct(1999, 30000) == 6      # 6.66 -> 6 (round would give 7)
    assert _a_pct(2, 3) == 66            # 66.67 -> 66


def test_rt_pct_avg_zero_uses_max_one():
    """RT txn.amount_pct_of_monthly_avg | RL: max(1, avg_monthly_out)"""
    assert _a_pct(50, 0) == 5000
    assert _a_pct(0, 0) == 0
    assert _a_pct(7, 1) == 700


def test_rt_pct_zero_amount():
    """RT txn.amount_pct_of_monthly_avg | RL: floor(amount x 100 / max(1, avg_monthly_out))"""
    assert _a_pct(0, 30000) == 0


def test_rt_pct_large_numbers_exact():
    """RT txn.amount_pct_of_monthly_avg | RL: All numbers are whole numbers, may exceed 32 bits"""
    assert _a_pct(10 ** 13, 10 ** 12) == 1000
    assert _a_pct(10 ** 15 + 1, 10 ** 15) == 100  # float division would still give 100.0000...; exact floor 100


def test_rt_pct_all_money_out_types():
    """RT txn.amount_pct_of_monthly_avg | RL: Money-out events only."""
    for mk in (transfer, cashout, card, bill):
        assert _a_pct(15000, 30000, mk) == 50, mk.__name__


def test_rt_pct_not_money_out_missing():
    """RT txn.amount_pct_of_monthly_avg | RL: Money-out events only."""
    sal = ev("SALARY_CREDIT", at(), account_id="A-1", amount=15000, source="ACME")
    rem = ev("REMITTANCE_IN", at(), account_id="A-1", amount=15000, source_country="SA")
    assert get_fact("txn.amount_pct_of_monthly_avg", sal, sess()) is MISSING
    assert get_fact("txn.amount_pct_of_monthly_avg", rem, sess()) is MISSING
    lg = login(at())
    lg["amount"] = 15000
    assert get_fact("txn.amount_pct_of_monthly_avg", lg, sess()) is MISSING


def test_rt_pct_missing_inputs_missing():
    """RT txn.amount_pct_of_monthly_avg | RL: floor(amount x 100 / max(1, avg_monthly_out)) (no amount / no avg -> missing)"""
    e = transfer(at())
    del e["amount"]
    assert get_fact("txn.amount_pct_of_monthly_avg", e, sess()) is MISSING
    e2 = transfer(at(), amount=100)
    del e2["customer"]["avg_monthly_out"]
    assert get_fact("txn.amount_pct_of_monthly_avg", e2, sess()) is MISSING


# ---------------- counterparty.is_new ----------------

def test_rt_cp_is_new_true_when_first_seen_null():
    """RT counterparty.is_new | RL: first_seen is null. TRANSFER only."""
    v = get_fact("counterparty.is_new", transfer(at(), first_seen=None), sess())
    assert v is True


def test_rt_cp_is_new_false_when_first_seen_set():
    """RT counterparty.is_new | RL: first_seen is null (a date is not null)"""
    v = get_fact("counterparty.is_new", transfer(at(), first_seen="2026-12-01"), sess())
    assert v is False


def test_rt_cp_is_new_not_transfer_missing():
    """RT counterparty.is_new | RL: TRANSFER only."""
    s = sess()
    assert get_fact("counterparty.is_new", cashout(at()), s) is MISSING
    assert get_fact("counterparty.is_new", card(at()), s) is MISSING
    assert get_fact("counterparty.is_new", bill(at()), s) is MISSING
    assert get_fact("counterparty.is_new", login(at()), s) is MISSING


def test_rt_cp_is_new_ignores_history():
    """RT counterparty.is_new | RL: first_seen is null (a fact of the event, not of the history)"""
    h = [transfer(at(-5), cp="X-1", first_seen=None)]
    v = get_fact("counterparty.is_new", transfer(at(), first_seen=None), sess(history=h))
    assert v is True


# ---------------- counterparty.first_seen_days ----------------

def _a_fsd(first_seen, ts):
    return get_fact("counterparty.first_seen_days", transfer(ts, first_seen=first_seen), sess())


def test_rt_fsd_basic_and_type():
    """RT counterparty.first_seen_days | RL: How many days ago, counted on a calendar in Dhaka, the customer first paid this payee."""
    v = _a_fsd("2026-12-03", "2026-12-10T12:00:00+06:00")
    assert v == 7 and type(v) is int


def test_rt_fsd_same_day_zero():
    """RT counterparty.first_seen_days | RL: How many days ago, counted on a calendar in Dhaka"""
    assert _a_fsd("2026-12-10", "2026-12-10T00:00:00+06:00") == 0
    assert _a_fsd("2026-12-10", "2026-12-10T23:59:59+06:00") == 0


def test_rt_fsd_calendar_days_not_24h_blocks():
    """RT counterparty.first_seen_days | RL: counted on a calendar in Dhaka"""
    # one calendar day apart even though only 10 minutes of wall clock separate 23:55 and 00:05
    assert _a_fsd("2026-12-09", "2026-12-10T00:05:00+06:00") == 1
    assert _a_fsd("2026-12-09", "2026-12-10T23:55:00+06:00") == 1
    assert _a_fsd("2026-12-09", "2026-12-09T23:55:00+06:00") == 0


def test_rt_fsd_month_and_year_boundary():
    """RT counterparty.first_seen_days | RL: counted on a calendar in Dhaka"""
    assert _a_fsd("2026-11-30", "2026-12-01T00:05:00+06:00") == 1
    assert _a_fsd("2025-12-31", "2026-01-01T00:05:00+06:00") == 1
    assert _a_fsd("2026-11-10", "2026-12-10T10:00:00+06:00") == 30
    assert _a_fsd("2025-12-10", "2026-12-10T10:00:00+06:00") == 365


def test_rt_fsd_event_in_other_offset_uses_dhaka_date():
    """RT counterparty.first_seen_days | RL: counted on a calendar in Dhaka"""
    # 18:30 UTC on 12-09 is 00:30 on 12-10 in Dhaka
    assert _a_fsd("2026-12-09", "2026-12-09T18:30:00+00:00") == 1
    assert _a_fsd("2026-12-09", "2026-12-09T17:30:00+00:00") == 0


def test_rt_fsd_first_seen_null_missing():
    """RT counterparty.first_seen_days | RL: Missing if first_seen is null."""
    assert _a_fsd(None, at()) is MISSING


def test_rt_fsd_first_seen_absent_missing():
    """RT counterparty.first_seen_days | RL: Missing if first_seen is null (absent = missing)"""
    e = transfer(at(), first_seen="2026-12-09")
    del e["counterparty"]["first_seen"]
    assert get_fact("counterparty.first_seen_days", e, sess()) is MISSING


def test_rt_fsd_not_transfer_missing():
    """RT counterparty.first_seen_days | RL: TRANSFER only."""
    c = cashout(at())
    c["counterparty"] = {"account_id": "X-1", "first_seen": "2026-12-09"}
    assert get_fact("counterparty.first_seen_days", c, sess()) is MISSING
    assert get_fact("counterparty.first_seen_days", card(at()), sess()) is MISSING


# ---------------- counterparty.confirmed_fraud ----------------

def test_rt_confirmed_fraud_true_when_flagged():
    """RT counterparty.confirmed_fraud | RL: The bank's analysts have confirmed this payee as a fraudster"""
    s = sess(confirmed_fraud={"X-1"})
    assert get_fact("counterparty.confirmed_fraud", transfer(at(), cp="X-1"), s) is True


def test_rt_confirmed_fraud_false_when_not_flagged():
    """RT counterparty.confirmed_fraud | RL: boolean; analysts have confirmed this payee (not confirmed -> false)"""
    s = sess(confirmed_fraud={"X-9"})
    assert get_fact("counterparty.confirmed_fraud", transfer(at(), cp="X-1"), s) is False
    assert get_fact("counterparty.confirmed_fraud", transfer(at(), cp="X-1"), sess()) is False


def test_rt_confirmed_fraud_is_per_payee_account():
    """RT counterparty.confirmed_fraud | RL: confirmed this payee as a fraudster"""
    s = sess(confirmed_fraud={"X-1"})
    assert get_fact("counterparty.confirmed_fraud", transfer(at(), cp="X-2"), s) is False
    assert get_fact("counterparty.confirmed_fraud", transfer(at(), cp="x-1"), s) is False


def test_rt_confirmed_fraud_other_customer_still_true():
    """RT counterparty.confirmed_fraud | RL: analysts confirmed this payee as a fraudster (bank-wide, not per customer)"""
    s = sess(confirmed_fraud={"X-1"})
    e = transfer(at(), cp="X-1", customer=other_customer())
    assert get_fact("counterparty.confirmed_fraud", e, s) is True


def test_rt_confirmed_fraud_not_transfer_missing():
    """RT counterparty.confirmed_fraud | RL: TRANSFER only."""
    s = sess(confirmed_fraud={"X-1"})
    c = cashout(at())
    c["counterparty"] = {"account_id": "X-1"}
    assert get_fact("counterparty.confirmed_fraud", c, s) is MISSING
    assert get_fact("counterparty.confirmed_fraud", card(at()), s) is MISSING


def test_rt_confirmed_fraud_no_counterparty_account_missing():
    """RT counterparty.confirmed_fraud | RL: TRANSFER only (no payee account on the event -> missing)"""
    e = transfer(at())
    del e["counterparty"]["account_id"]
    assert get_fact("counterparty.confirmed_fraud", e, sess(confirmed_fraud={"X-1"})) is MISSING


# ---------------- counterparty.mins_since_beneficiary_add ----------------

def _a_msba(history=(), adds=(), cp="X-1", ts=None, customer=None):
    e = transfer(ts or at(), cp=cp, customer=customer)
    return get_fact("counterparty.mins_since_beneficiary_add", e, sess(history=history, beneficiary_adds=adds))


def test_rt_msba_basic_and_type():
    """RT counterparty.mins_since_beneficiary_add | RL: Full minutes that had passed ... since this customer last added this payee"""
    v = _a_msba([_a_add(at(-12))])
    assert v == 12 and type(v) is int


def test_rt_msba_floor_whole_minutes():
    """RT counterparty.mins_since_beneficiary_add | RL: Full minutes that had passed"""
    assert _a_msba([_a_add(at(0, -59))]) == 0
    assert _a_msba([_a_add(at(0, -60))]) == 1
    assert _a_msba([_a_add(at(0, -119))]) == 1
    assert _a_msba([_a_add(at(0, -121))]) == 2


def test_rt_msba_add_at_exactly_now_is_zero():
    """RT counterparty.mins_since_beneficiary_add | RL: Full minutes that had passed (same instant = 0 full minutes)"""
    assert _a_msba([_a_add(at())]) == 0


def test_rt_msba_latest_add_wins_regardless_of_order():
    """RT counterparty.mins_since_beneficiary_add | RL: since this customer last added this payee"""
    assert _a_msba([_a_add(at(-30), seq=1), _a_add(at(-10), seq=2)]) == 10
    assert _a_msba([_a_add(at(-10), seq=1), _a_add(at(-30), seq=2)]) == 10


def test_rt_msba_no_window_old_add_still_counts():
    """RT counterparty.mins_since_beneficiary_add | RL: Missing if never (no window)"""
    assert _a_msba([_a_add(at(-3000))]) == 3000


def test_rt_msba_never_missing():
    """RT counterparty.mins_since_beneficiary_add | RL: Missing if never."""
    assert _a_msba([]) is MISSING
    assert _a_msba([transfer(at(-5), cp="X-1"), login(at(-5))]) is MISSING


def test_rt_msba_other_customer_add_does_not_count():
    """RT counterparty.mins_since_beneficiary_add | RL: since this customer last added this payee"""
    assert _a_msba([_a_add(at(-5), customer=other_customer())]) is MISSING


def test_rt_msba_other_customers_add_ignored_but_own_counts():
    """RT counterparty.mins_since_beneficiary_add | RL: since this customer last added this payee"""
    h = [_a_add(at(-20)), _a_add(at(-2), customer=other_customer())]
    assert _a_msba(h) == 20


def test_rt_msba_other_payee_add_does_not_count():
    """RT counterparty.mins_since_beneficiary_add | RL: (beneficiary.account_id equal to counterparty.account_id)"""
    assert _a_msba([_a_add(at(-5), acc="X-2")]) is MISSING
    assert _a_msba([_a_add(at(-5), acc="X-2"), _a_add(at(-9), acc="X-1")]) == 9


def test_rt_msba_non_add_event_with_same_payee_does_not_count():
    """RT counterparty.mins_since_beneficiary_add | RL: since this customer last added this payee as a beneficiary"""
    h = [transfer(at(-5), cp="X-1"), cashout(at(-4))]
    assert _a_msba(h) is MISSING


def test_rt_msba_from_session_beneficiary_adds_list():
    """RT counterparty.mins_since_beneficiary_add | RL: since this customer last added this payee (add recorded outside history)"""
    assert _a_msba(history=[], adds=[_a_add(at(-7))]) == 7


def test_rt_msba_not_transfer_missing():
    """RT counterparty.mins_since_beneficiary_add | RL: TRANSFER only."""
    h = [_a_add(at(-5))]
    c = cashout(at())
    c["counterparty"] = {"account_id": "X-1"}
    assert get_fact("counterparty.mins_since_beneficiary_add", c, sess(history=h)) is MISSING
    assert get_fact("counterparty.mins_since_beneficiary_add", card(at()), sess(history=h)) is MISSING


def test_rt_msba_current_lacks_payee_account_missing():
    """RT counterparty.mins_since_beneficiary_add | RL: Missing if never (no payee account on the event)"""
    e = transfer(at())
    del e["counterparty"]["account_id"]
    h = [_a_add(at(-5))]
    assert get_fact("counterparty.mins_since_beneficiary_add", e, sess(history=h)) is MISSING


def test_rt_msba_add_event_lacking_beneficiary_ignored():
    """RT counterparty.mins_since_beneficiary_add | RL: (beneficiary.account_id equal to counterparty.account_id)"""
    bad = ev("BENEFICIARY_ADD", at(-5))
    assert _a_msba([bad]) is MISSING


# ======================= part B =======================
# ---- Part B: outgoing-payment family ----
_B_NOW = at(0)
_B_MAKERS = (transfer, cashout, card, bill)
_B_COUNT = {"f.out_cnt_60m": 60, **{f"f.out_count_{n}m": n for n in (10, 15, 20, 25, 30)}}
_B_SUM = {f"f.out_sum_{n}m": n for n in (15, 30, 60, 90)}
_B_ALLWIN = {**_B_COUNT, **_B_SUM, "f.out_sum_30m_inc": 30, "f.out_new_sum_90m": 90, "f.tr_max_60m": 60}


def _b_cur(amount=500, **kw):
    return transfer(_B_NOW, amount=amount, **kw)


def _b_get(name, hist, cur=None):
    return get_fact(name, cur if cur is not None else _b_cur(), sess(hist))


def _b_zero_or_missing(name):
    return MISSING if name == "f.tr_max_60m" else 0


# ---------- f.out_cnt_60m and f.out_count_{N}m ----------
@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_window_boundary(name, w):
    """RT f.out_count | RL: # OUT events - account_id; N minutes; current NOT counted; 0"""
    assert _b_get(name, [transfer(at(-w))]) == 1  # exactly W minutes before counts
    assert _b_get(name, [transfer(at(-w, -1))]) == 0  # W min + 1 s before does not
    assert _b_get(name, [transfer(at(-w, 1))]) == 1  # inside


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_all_four_types(name, w):
    """RT f.out_count | RL: # OUT events (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)"""
    h = [m(at(-1, i)) for i, m in enumerate(_B_MAKERS)]
    assert _b_get(name, h) == 4


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_other_types_ignored(name, w):
    """RT f.out_count | RL: # OUT events - only the four outgoing types"""
    h = [login(at(-1)), sim_swap(at(-1)), device_change(at(-1)), pw_reset(at(-1)),
         ev("BENEFICIARY_ADD", at(-1), account_id="A-1")]
    assert _b_get(name, h) == 0


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_wrong_account(name, w):
    """RT f.out_count | RL: account_id (same account only)"""
    assert _b_get(name, [transfer(at(-1), account_id="A-2"), cashout(at(-1), account_id="A-2")]) == 0


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_same_customer_other_account_not_counted(name, w):
    """RT f.out_count | RL: account_id key, not customer.id"""
    assert _b_get(name, [card(at(-1), account_id="A-9")]) == 0


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_current_not_counted_empty_history(name, w):
    """RT f.out_count | RL: current NOT counted; 0 (if none)"""
    assert _b_get(name, []) == 0


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_current_not_counted_with_history(name, w):
    """RT f.out_count | RL: current NOT counted"""
    assert _b_get(name, [transfer(at(-2)), bill(at(-3))]) == 2


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_event_at_same_ts_counts(name, w):
    """RT f.out_count | RL: window [t-W, t] inclusive; earlier event at exactly t counts"""
    assert _b_get(name, [cashout(at(0))]) == 1


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_amountless_still_counted(name, w):
    """RT f.out_count | RL: # OUT events (count is not about amount)"""
    e = bill(at(-1))
    del e["amount"]
    assert _b_get(name, [e]) == 1


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_current_without_account_is_missing(name, w):
    """RT f.out_count | RL: current event lacks the key -> Missing (not 0)"""
    assert _b_get(name, [transfer(at(-1))], cur=login(_B_NOW)) is MISSING


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_past_without_account_never_counts(name, w):
    """RT f.out_count | RL: past event lacking the key never counts"""
    e = transfer(at(-1))
    del e["account_id"]
    assert _b_get(name, [e]) == 0


@pytest.mark.parametrize("name,w", list(_B_COUNT.items()))
def test_rt_out_count_works_for_each_current_out_type(name, w):
    """RT f.out_count | RL: account_id from the current event, whatever out type it is"""
    for m in _B_MAKERS:
        assert get_fact(name, m(_B_NOW), sess([transfer(at(-1))])) == 1


def test_rt_out_count_window_differs_per_template():
    """RT f.out_count_{N}m | RL: N minutes - each N has its own window"""
    h = [transfer(at(-12))]
    assert _b_get("f.out_count_10m", h) == 0
    assert _b_get("f.out_count_15m", h) == 1
    h = [transfer(at(-28))]
    assert _b_get("f.out_count_25m", h) == 0
    assert _b_get("f.out_count_30m", h) == 1
    assert _b_get("f.out_cnt_60m", [transfer(at(-45))]) == 1
    assert _b_get("f.out_count_30m", [transfer(at(-45))]) == 0


@pytest.mark.parametrize("n", [5, 12, 45, 60, 1, 0, 35])
def test_rt_out_count_unknown_n_is_missing(n):
    """RT f.out_count_{N}m | RL: N is 10, 15, 20, 25 or 30 only"""
    assert _b_get(f"f.out_count_{n}m", [transfer(at(-1))]) is MISSING


# ---------- f.out_sum_{N}m ----------
@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_window_boundary(name, w):
    """RT f.out_sum | RL: sum of event.amount over OUT events; N minutes"""
    assert _b_get(name, [transfer(at(-w), amount=700)]) == 700
    assert _b_get(name, [transfer(at(-w, -1), amount=700)]) == 0


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_all_four_types(name, w):
    """RT f.out_sum | RL: sum over OUT events (all four kinds)"""
    h = [transfer(at(-1), amount=1), cashout(at(-2), amount=20), card(at(-3), amount=300), bill(at(-4), amount=4000)]
    assert _b_get(name, h) == 4321


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_other_types_with_amount_ignored(name, w):
    """RT f.out_sum | RL: OUT events only"""
    h = [ev("DEPOSIT", at(-1), account_id="A-1", amount=999), login(at(-1), amount=5)]
    assert _b_get(name, h) == 0


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_wrong_account(name, w):
    """RT f.out_sum | RL: account_id"""
    assert _b_get(name, [transfer(at(-1), account_id="A-2", amount=500)]) == 0


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_current_not_counted(name, w):
    """RT f.out_sum | RL: current NOT counted; 0"""
    assert _b_get(name, [], cur=_b_cur(amount=12345)) == 0
    assert _b_get(name, [bill(at(-1), amount=10)], cur=_b_cur(amount=12345)) == 10


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_amountless_skipped(name, w):
    """RT f.out_sum | RL: (amountless skipped)"""
    e = transfer(at(-1))
    del e["amount"]
    assert _b_get(name, [e, cashout(at(-2), amount=40)]) == 40


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_same_ts_counts(name, w):
    """RT f.out_sum | RL: window [t-W, t] inclusive"""
    assert _b_get(name, [card(at(0), amount=8)]) == 8


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_current_without_account_is_missing(name, w):
    """RT f.out_sum | RL: current event lacks the key -> Missing (not 0)"""
    assert _b_get(name, [transfer(at(-1))], cur=login(_B_NOW)) is MISSING


@pytest.mark.parametrize("name,w", list(_B_SUM.items()))
def test_rt_out_sum_past_without_account_never_counts(name, w):
    """RT f.out_sum | RL: past event lacking the key never counts"""
    e = transfer(at(-1), amount=77)
    del e["account_id"]
    assert _b_get(name, [e]) == 0


def test_rt_out_sum_window_differs_per_template():
    """RT f.out_sum_{N}m | RL: N minutes - each N has its own window"""
    h = [transfer(at(-45), amount=10), transfer(at(-20), amount=100)]
    assert _b_get("f.out_sum_15m", h) == 0
    assert _b_get("f.out_sum_30m", h) == 100
    assert _b_get("f.out_sum_60m", h) == 110
    h = [transfer(at(-80), amount=5)]
    assert _b_get("f.out_sum_60m", h) == 0
    assert _b_get("f.out_sum_90m", h) == 5


@pytest.mark.parametrize("n", [10, 5, 20, 45, 120, 0])
def test_rt_out_sum_unknown_n_is_missing(n):
    """RT f.out_sum_{N}m | RL: N is 15, 30, 60 or 90 only"""
    assert _b_get(f"f.out_sum_{n}m", [transfer(at(-1), amount=5)]) is MISSING


# ---------- f.out_sum_30m_inc ----------
def test_rt_out_sum_30m_inc_current_counts():
    """RT f.out_sum_30m_inc | RL: current counts if qualifies"""
    assert _b_get("f.out_sum_30m_inc", [transfer(at(-5), amount=100)], cur=_b_cur(amount=50)) == 150


def test_rt_out_sum_30m_inc_current_alone():
    """RT f.out_sum_30m_inc | RL: current counts if qualifies; 0 (history empty)"""
    assert _b_get("f.out_sum_30m_inc", [], cur=_b_cur(amount=50)) == 50


@pytest.mark.parametrize("maker", _B_MAKERS)
def test_rt_out_sum_30m_inc_each_current_out_type_counts(maker):
    """RT f.out_sum_30m_inc | RL: sum over OUT events, current counts if qualifies"""
    assert get_fact("f.out_sum_30m_inc", maker(_B_NOW, amount=9), sess([bill(at(-1), amount=1)])) == 10


def test_rt_out_sum_30m_inc_current_without_amount_skipped():
    """RT f.out_sum_30m_inc | RL: (amountless skipped); current without amount does not qualify"""
    cur = transfer(_B_NOW)
    del cur["amount"]
    assert get_fact("f.out_sum_30m_inc", cur, sess([card(at(-1), amount=7)])) == 7
    assert get_fact("f.out_sum_30m_inc", cur, sess([])) == 0


def test_rt_out_sum_30m_inc_window_boundary():
    """RT f.out_sum_30m_inc | RL: 30m window inclusive"""
    assert _b_get("f.out_sum_30m_inc", [transfer(at(-30), amount=100)]) == 600
    assert _b_get("f.out_sum_30m_inc", [transfer(at(-30, -1), amount=100)]) == 500


def test_rt_out_sum_30m_inc_wrong_account_and_types():
    """RT f.out_sum_30m_inc | RL: OUT events - account_id"""
    h = [transfer(at(-1), account_id="A-2", amount=100), login(at(-1)), ev("DEPOSIT", at(-1), account_id="A-1", amount=33)]
    assert _b_get("f.out_sum_30m_inc", h) == 500


def test_rt_out_sum_30m_inc_all_four_types():
    """RT f.out_sum_30m_inc | RL: sum over OUT events"""
    h = [transfer(at(-1), amount=1), cashout(at(-2), amount=20), card(at(-3), amount=300), bill(at(-4), amount=4000)]
    assert _b_get("f.out_sum_30m_inc", h) == 4821


def test_rt_out_sum_30m_inc_current_without_account_is_missing():
    """RT f.out_sum_30m_inc | RL: current event lacks the key -> Missing"""
    assert _b_get("f.out_sum_30m_inc", [transfer(at(-1))], cur=login(_B_NOW)) is MISSING


# ---------- f.out_new_sum_90m ----------
def test_rt_out_new_sum_first_seen_null_or_missing_counts():
    """RT f.out_new_sum_90m | RL: TRANSFER whose event.counterparty.first_seen is missing or null"""
    null_fs = transfer(at(-1), amount=100, first_seen=None)
    no_fs = transfer(at(-2), amount=20)
    del no_fs["counterparty"]["first_seen"]
    assert _b_get("f.out_new_sum_90m", [null_fs, no_fs]) == 120


def test_rt_out_new_sum_first_seen_date_excluded():
    """RT f.out_new_sum_90m | RL: first_seen missing or null only (a date means known counterparty)"""
    h = [transfer(at(-1), amount=100, first_seen="2026-01-01"), transfer(at(-2), amount=5, first_seen=None)]
    assert _b_get("f.out_new_sum_90m", h) == 5


def test_rt_out_new_sum_no_counterparty_object_counts():
    """RT f.out_new_sum_90m | RL: event.counterparty.first_seen is missing (no counterparty object at all)"""
    e = transfer(at(-1), amount=9)
    del e["counterparty"]
    assert _b_get("f.out_new_sum_90m", [e]) == 9


def test_rt_out_new_sum_only_transfers():
    """RT f.out_new_sum_90m | RL: sum over TRANSFER (not cash-outs, cards, bills)"""
    h = [cashout(at(-1), amount=100), card(at(-1), amount=100), bill(at(-1), amount=100)]
    assert _b_get("f.out_new_sum_90m", h) == 0


def test_rt_out_new_sum_cashout_with_null_first_seen_not_counted():
    """RT f.out_new_sum_90m | RL: TRANSFER only, even if another type carries a counterparty.first_seen null"""
    e = cashout(at(-1), amount=100, counterparty={"account_id": "X", "first_seen": None})
    assert _b_get("f.out_new_sum_90m", [e]) == 0


def test_rt_out_new_sum_window_boundary():
    """RT f.out_new_sum_90m | RL: 90m window inclusive"""
    assert _b_get("f.out_new_sum_90m", [transfer(at(-90), amount=50)]) == 50
    assert _b_get("f.out_new_sum_90m", [transfer(at(-90, -1), amount=50)]) == 0


def test_rt_out_new_sum_wrong_account():
    """RT f.out_new_sum_90m | RL: account_id"""
    assert _b_get("f.out_new_sum_90m", [transfer(at(-1), account_id="A-2", amount=50)]) == 0


def test_rt_out_new_sum_current_not_counted_and_empty_is_zero():
    """RT f.out_new_sum_90m | RL: current NOT counted; 0"""
    assert _b_get("f.out_new_sum_90m", [], cur=_b_cur(amount=999)) == 0
    assert _b_get("f.out_new_sum_90m", [transfer(at(-1), amount=3)], cur=_b_cur(amount=999)) == 3


def test_rt_out_new_sum_amountless_skipped():
    """RT f.out_new_sum_90m | RL: (amountless skipped)"""
    e = transfer(at(-1))
    del e["amount"]
    assert _b_get("f.out_new_sum_90m", [e, transfer(at(-2), amount=4)]) == 4


def test_rt_out_new_sum_same_ts_counts():
    """RT f.out_new_sum_90m | RL: window [t-W, t] inclusive"""
    assert _b_get("f.out_new_sum_90m", [transfer(at(0), amount=6)]) == 6


def test_rt_out_new_sum_current_without_account_is_missing():
    """RT f.out_new_sum_90m | RL: current event lacks the key -> Missing"""
    assert _b_get("f.out_new_sum_90m", [transfer(at(-1))], cur=login(_B_NOW)) is MISSING


def test_rt_out_new_sum_current_first_seen_irrelevant():
    """RT f.out_new_sum_90m | RL: filter applies to the past TRANSFERs; current is not counted"""
    cur = _b_cur(amount=500, first_seen="2025-01-01")
    assert _b_get("f.out_new_sum_90m", [transfer(at(-1), amount=2)], cur=cur) == 2


# ---------- f.tr_max_60m ----------
def test_rt_tr_max_largest_transfer():
    """RT f.tr_max_60m | RL: largest event.amount among TRANSFER"""
    h = [transfer(at(-1), amount=100), transfer(at(-2), amount=900), transfer(at(-3), amount=300)]
    assert _b_get("f.tr_max_60m", h) == 900


def test_rt_tr_max_empty_is_missing():
    """RT f.tr_max_60m | RL: missing if none"""
    assert _b_get("f.tr_max_60m", []) is MISSING


def test_rt_tr_max_only_transfers():
    """RT f.tr_max_60m | RL: among TRANSFER only"""
    h = [cashout(at(-1), amount=9000), card(at(-1), amount=9000), bill(at(-1), amount=9000)]
    assert _b_get("f.tr_max_60m", h) is MISSING
    assert _b_get("f.tr_max_60m", h + [transfer(at(-1), amount=10)]) == 10


def test_rt_tr_max_window_boundary():
    """RT f.tr_max_60m | RL: 60m window inclusive"""
    assert _b_get("f.tr_max_60m", [transfer(at(-60), amount=70)]) == 70
    assert _b_get("f.tr_max_60m", [transfer(at(-60, -1), amount=70)]) is MISSING


def test_rt_tr_max_old_large_ignored():
    """RT f.tr_max_60m | RL: 60m window"""
    h = [transfer(at(-61), amount=9999), transfer(at(-10), amount=5)]
    assert _b_get("f.tr_max_60m", h) == 5


def test_rt_tr_max_wrong_account():
    """RT f.tr_max_60m | RL: account_id"""
    assert _b_get("f.tr_max_60m", [transfer(at(-1), account_id="A-2", amount=50)]) is MISSING


def test_rt_tr_max_current_not_counted():
    """RT f.tr_max_60m | RL: current NOT counted"""
    assert _b_get("f.tr_max_60m", [transfer(at(-1), amount=10)], cur=_b_cur(amount=99999)) == 10
    assert _b_get("f.tr_max_60m", [], cur=_b_cur(amount=99999)) is MISSING


def test_rt_tr_max_amountless_skipped():
    """RT f.tr_max_60m | RL: largest event.amount (events without amount have none)"""
    e = transfer(at(-1))
    del e["amount"]
    assert _b_get("f.tr_max_60m", [e]) is MISSING
    assert _b_get("f.tr_max_60m", [e, transfer(at(-2), amount=8)]) == 8


def test_rt_tr_max_same_ts_counts():
    """RT f.tr_max_60m | RL: window [t-W, t] inclusive"""
    assert _b_get("f.tr_max_60m", [transfer(at(0), amount=4)]) == 4


def test_rt_tr_max_current_without_account_is_missing():
    """RT f.tr_max_60m | RL: current event lacks the key -> Missing"""
    assert _b_get("f.tr_max_60m", [transfer(at(-1))], cur=login(_B_NOW)) is MISSING


def test_rt_tr_max_cashout_current_uses_its_account():
    """RT f.tr_max_60m | RL: account_id from the current event (any event with an account)"""
    assert get_fact("f.tr_max_60m", cashout(_B_NOW), sess([transfer(at(-1), amount=12)])) == 12


# ---------- f.mins_since_out ----------
def test_rt_mins_since_out_floor():
    """RT f.mins_since_out | RL: minutes since latest earlier OUT event (floor)"""
    assert _b_get("f.mins_since_out", [transfer(at(-5, -59))]) == 5
    assert _b_get("f.mins_since_out", [transfer(at(-6))]) == 6
    assert _b_get("f.mins_since_out", [transfer(at(0, -59))]) == 0
    assert _b_get("f.mins_since_out", [transfer(at(0))]) == 0
    assert _b_get("f.mins_since_out", [transfer(at(-1, -1))]) == 1


@pytest.mark.parametrize("maker", _B_MAKERS)
def test_rt_mins_since_out_each_type(maker):
    """RT f.mins_since_out | RL: latest earlier OUT event (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)"""
    assert _b_get("f.mins_since_out", [maker(at(-7))]) == 7


def test_rt_mins_since_out_empty_is_missing():
    """RT f.mins_since_out | RL: missing if none"""
    assert _b_get("f.mins_since_out", []) is MISSING


def test_rt_mins_since_out_other_types_ignored():
    """RT f.mins_since_out | RL: OUT events only"""
    h = [login(at(-1)), sim_swap(at(-1)), ev("DEPOSIT", at(-1), account_id="A-1", amount=5)]
    assert _b_get("f.mins_since_out", h) is MISSING


def test_rt_mins_since_out_latest_wins():
    """RT f.mins_since_out | RL: minutes since latest earlier OUT event"""
    assert _b_get("f.mins_since_out", [transfer(at(-30)), bill(at(-4)), cashout(at(-12))]) == 4


def test_rt_mins_since_out_latest_by_ts_not_history_order():
    """RT f.mins_since_out | RL: latest earlier OUT event (by ts)"""
    assert _b_get("f.mins_since_out", [transfer(at(-3)), transfer(at(-20))]) == 3


def test_rt_mins_since_out_wrong_account():
    """RT f.mins_since_out | RL: account_id"""
    assert _b_get("f.mins_since_out", [transfer(at(-1), account_id="A-2")]) is MISSING
    assert _b_get("f.mins_since_out", [transfer(at(-1), account_id="A-2"), transfer(at(-9))]) == 9


def test_rt_mins_since_out_no_window_limit():
    """RT f.mins_since_out | RL: no window (any age)"""
    assert _b_get("f.mins_since_out", [transfer(at(-600))]) == 600


def test_rt_mins_since_out_current_not_counted():
    """RT f.mins_since_out | RL: earlier OUT event only (current is not earlier than itself)"""
    assert _b_get("f.mins_since_out", [], cur=_b_cur()) is MISSING


def test_rt_mins_since_out_amountless_counts():
    """RT f.mins_since_out | RL: latest earlier OUT event (no amount condition)"""
    e = bill(at(-2))
    del e["amount"]
    assert _b_get("f.mins_since_out", [e]) == 2


def test_rt_mins_since_out_current_without_account_is_missing():
    """RT f.mins_since_out | RL: current event lacks the key -> Missing"""
    assert _b_get("f.mins_since_out", [transfer(at(-1))], cur=login(_B_NOW)) is MISSING


def test_rt_mins_since_out_past_without_account_never_counts():
    """RT f.mins_since_out | RL: past event lacking the key never counts"""
    e = transfer(at(-1))
    del e["account_id"]
    assert _b_get("f.mins_since_out", [e]) is MISSING


# ======================= part C =======================
# ---- Part C: CARD family ----
_C_COUNTS = {"f.card_30m": 30, "f.card_cnt_5m": 5, "f.card_count_10m": 10, "f.card_txn_15m": 15}


def _c_nokey_card(ts, amount=1000):
    """CARD_TXN without card_id."""
    return ev("CARD_TXN", ts, account_id="A-1", amount=amount,
              merchant={"id": "M-1", "category": "GROCERY", "country": "BD"}, entry_mode="POS")


def _c_make_count_tests(name, w):
    kw = name[2:]

    def t_in():
        h = [card(at(-w), card_id="K-1")]
        assert get_fact(name, card(at(0)), sess(h)) == 1

    def t_out():
        h = [card(at(-w, -1), card_id="K-1")]
        assert get_fact(name, card(at(0)), sess(h)) == 0

    def t_inside():
        h = [card(at(-w, 1)), card(at(-1))]
        assert get_fact(name, card(at(0)), sess(h)) == 2

    def t_same_ts():
        # an earlier event at exactly t is in [t-W, t]
        assert get_fact(name, card(at(0)), sess([card(at(0))])) == 1

    def t_wrong_card():
        h = [card(at(-1), card_id="K-2")]
        assert get_fact(name, card(at(0), card_id="K-1"), sess(h)) == 0

    def t_same_account_other_card():
        h = [card(at(-1), account_id="A-1", card_id="K-2")]
        assert get_fact(name, card(at(0), account_id="A-1", card_id="K-1"), sess(h)) == 0

    def t_other_account_same_card():
        # key is card_id, not account_id
        h = [card(at(-1), account_id="A-9", card_id="K-1")]
        assert get_fact(name, card(at(0), account_id="A-1", card_id="K-1"), sess(h)) == 1

    def t_current_not_counted():
        assert get_fact(name, card(at(0)), sess([])) == 0
        h = [card(at(-1)), card(at(-2))]
        assert get_fact(name, card(at(0)), sess(h)) == 2

    def t_empty():
        assert get_fact(name, card(at(0)), sess([])) == 0

    def t_cur_no_key():
        e = _c_nokey_card(at(0))
        assert get_fact(name, e, sess([card(at(-1))])) is MISSING

    def t_cur_transfer():
        assert get_fact(name, transfer(at(0)), sess([card(at(-1))])) is MISSING

    def t_past_no_key():
        assert get_fact(name, card(at(0)), sess([_c_nokey_card(at(-1))])) == 0

    def t_type():
        h = [transfer(at(-1), card_id="K-1"), cashout(at(-1), card_id="K-1"),
             bill(at(-1), card_id="K-1"), login(at(-1), card_id="K-1")]
        assert get_fact(name, card(at(0)), sess(h)) == 0

    def t_future():
        # a later-timestamped event is not in [t-W, t]
        assert get_fact(name, card(at(0)), sess([card(at(1))])) == 0

    def t_amount_irrelevant():
        h = [card(at(-1), amount=0), card(at(-2), amount=10 ** 9)]
        assert get_fact(name, card(at(0)), sess(h)) == 2

    def t_tz():
        # same instant expressed in UTC still counts
        from datetime import timezone
        past = (T0 - timedelta(minutes=w)).astimezone(timezone.utc).isoformat()
        assert get_fact(name, card(at(0)), sess([card(past)])) == 1

    cases = [("window_in", t_in, "whose time is in the %d minutes before this event (both ends of the window included)" % w),
             ("window_out", t_out, "both ends of the window included; W minutes + 1 s is outside"),
             ("window_inside", t_inside, "whose time is in the %d minutes before this event" % w),
             ("earlier_at_same_ts", t_same_ts, "ts lies in [ t - W, t ]"),
             ("wrong_card", t_wrong_card, "of the same card (card_id)"),
             ("other_card_same_account", t_same_account_other_card, "of the same card (card_id)"),
             ("other_account_same_card", t_other_account_same_card, "of the same card (card_id)"),
             ("current_not_counted", t_current_not_counted, "The current event does not count"),
             ("empty_history", t_empty, "0 if none"),
             ("cur_event_lacks_card_id", t_cur_no_key, "If the current event has no value there, the feature is missing"),
             ("on_transfer_missing", t_cur_transfer, "If the current event has no value there, the feature is missing"),
             ("past_event_lacks_card_id", t_past_no_key, "A past event with no value there never counts"),
             ("only_card_txn", t_type, "earlier card payments (CARD_TXN)"),
             ("future_event", t_future, "ts lies in [ t - W, t ]"),
             ("amount_irrelevant", t_amount_irrelevant, "Number of earlier card payments (CARD_TXN)"),
             ("utc_offset", t_tz, "ts lies in [ t - W, t ]")]
    for suffix, fn, quote in cases:
        fn.__name__ = "test_rt_%s_%s" % (kw, suffix)
        fn.__doc__ = "RT %s | RL: %s" % (name, quote)
        globals()[fn.__name__] = fn


for _n, _w in _C_COUNTS.items():
    _c_make_count_tests(_n, _w)


def test_rt_card_30m_not_confused_with_cnt_5m():
    """RT f.card_30m | RL: 30 minutes vs 5 minutes windows are distinct features"""
    h = [card(at(-20))]
    assert get_fact("f.card_30m", card(at(0)), sess(h)) == 1
    assert get_fact("f.card_cnt_5m", card(at(0)), sess(h)) == 0
    assert get_fact("f.card_count_10m", card(at(0)), sess(h)) == 0
    assert get_fact("f.card_txn_15m", card(at(0)), sess(h)) == 0


def test_rt_card_txn_15m_between_windows():
    """RT f.card_txn_15m | RL: in the 15 minutes before this event"""
    h = [card(at(-12))]
    assert get_fact("f.card_txn_15m", card(at(0)), sess(h)) == 1
    assert get_fact("f.card_count_10m", card(at(0)), sess(h)) == 0


# ---- f.card_max_30m / f.card_max_120m ----
def test_rt_card_max_30m_window_in():
    """RT f.card_max_30m | RL: whose time is in the 30 minutes before this event (both ends included)"""
    assert get_fact("f.card_max_30m", card(at(0), amount=1), sess([card(at(-30), amount=700)])) == 700


def test_rt_card_max_30m_window_out():
    """RT f.card_max_30m | RL: Missing if none (30 min + 1 s is outside)"""
    assert get_fact("f.card_max_30m", card(at(0)), sess([card(at(-30, -1), amount=700)])) is MISSING


def test_rt_card_max_30m_largest():
    """RT f.card_max_30m | RL: Largest event.amount among the earlier card payments"""
    h = [card(at(-5), amount=300), card(at(-6), amount=900), card(at(-7), amount=100)]
    assert get_fact("f.card_max_30m", card(at(0), amount=1), sess(h)) == 900


def test_rt_card_max_30m_current_not_counted():
    """RT f.card_max_30m | RL: The current event does not count"""
    h = [card(at(-5), amount=300)]
    assert get_fact("f.card_max_30m", card(at(0), amount=5000), sess(h)) == 300


def test_rt_card_max_30m_empty_missing():
    """RT f.card_max_30m | RL: Missing if none"""
    assert get_fact("f.card_max_30m", card(at(0), amount=5000), sess([])) is MISSING


def test_rt_card_max_30m_wrong_card():
    """RT f.card_max_30m | RL: of the same card (card_id)"""
    h = [card(at(-5), amount=9999, card_id="K-2")]
    assert get_fact("f.card_max_30m", card(at(0)), sess(h)) is MISSING


def test_rt_card_max_30m_cur_no_key():
    """RT f.card_max_30m | RL: If the current event has no value there, the feature is missing"""
    assert get_fact("f.card_max_30m", _c_nokey_card(at(0)), sess([card(at(-1))])) is MISSING


def test_rt_card_max_30m_on_transfer_missing():
    """RT f.card_max_30m | RL: current event has no card_id -> missing"""
    assert get_fact("f.card_max_30m", transfer(at(0)), sess([card(at(-1), amount=50)])) is MISSING


def test_rt_card_max_30m_past_no_key():
    """RT f.card_max_30m | RL: A past event with no value there never counts"""
    assert get_fact("f.card_max_30m", card(at(0)), sess([_c_nokey_card(at(-1), amount=800)])) is MISSING


def test_rt_card_max_30m_type_filter():
    """RT f.card_max_30m | RL: among the earlier card payments (CARD_TXN)"""
    h = [transfer(at(-1), amount=9999, card_id="K-1"), bill(at(-1), amount=9999, card_id="K-1")]
    assert get_fact("f.card_max_30m", card(at(0)), sess(h)) is MISSING


def test_rt_card_max_30m_skips_no_amount():
    """RT f.card_max_30m | RL: events without event.amount are skipped"""
    noamt = ev("CARD_TXN", at(-1), account_id="A-1", card_id="K-1")
    h = [noamt, card(at(-2), amount=40)]
    assert get_fact("f.card_max_30m", card(at(0)), sess(h)) == 40
    assert get_fact("f.card_max_30m", card(at(0)), sess([noamt])) is MISSING


def test_rt_card_max_30m_zero_amount_is_value():
    """RT f.card_max_30m | RL: Largest event.amount (0 is a real amount, not 'none')"""
    assert get_fact("f.card_max_30m", card(at(0)), sess([card(at(-1), amount=0)])) == 0


def test_rt_card_max_120m_window_in():
    """RT f.card_max_120m | RL: whose time is in the 120 minutes before this event (both ends included)"""
    h = [card(at(-120), amount=700)]
    assert get_fact("f.card_max_120m", card(at(0), amount=1), sess(h)) == 700


def test_rt_card_max_120m_window_out():
    """RT f.card_max_120m | RL: 120 min + 1 s is outside; the current event still qualifies"""
    h = [card(at(-120, -1), amount=700)]
    assert get_fact("f.card_max_120m", card(at(0), amount=50), sess(h)) == 50


def test_rt_card_max_120m_current_counts():
    """RT f.card_max_120m | RL: The current event also counts if it qualifies"""
    h = [card(at(-5), amount=300)]
    assert get_fact("f.card_max_120m", card(at(0), amount=5000), sess(h)) == 5000
    assert get_fact("f.card_max_120m", card(at(0), amount=10), sess(h)) == 300


def test_rt_card_max_120m_current_alone_not_missing():
    """RT f.card_max_120m | RL: The current event also counts if it qualifies (so not Missing with empty history)"""
    assert get_fact("f.card_max_120m", card(at(0), amount=777), sess([])) == 777


def test_rt_card_max_120m_current_without_amount_does_not_qualify():
    """RT f.card_max_120m | RL: events without event.amount are skipped; Missing if none"""
    cur = ev("CARD_TXN", at(0), account_id="A-1", card_id="K-1")
    assert get_fact("f.card_max_120m", cur, sess([])) is MISSING
    assert get_fact("f.card_max_120m", cur, sess([card(at(-1), amount=33)])) == 33


def test_rt_card_max_120m_wider_than_30m():
    """RT f.card_max_120m | RL: 120 minutes window vs 30 minutes window"""
    h = [card(at(-60), amount=900)]
    assert get_fact("f.card_max_120m", card(at(0), amount=1), sess(h)) == 900
    assert get_fact("f.card_max_30m", card(at(0), amount=1), sess(h)) is MISSING


def test_rt_card_max_120m_wrong_card():
    """RT f.card_max_120m | RL: of the same card (card_id)"""
    h = [card(at(-5), amount=9999, card_id="K-2")]
    assert get_fact("f.card_max_120m", card(at(0), amount=5), sess(h)) == 5


def test_rt_card_max_120m_cur_no_key():
    """RT f.card_max_120m | RL: If the current event has no value there, the feature is missing"""
    assert get_fact("f.card_max_120m", _c_nokey_card(at(0), amount=10), sess([card(at(-1))])) is MISSING


def test_rt_card_max_120m_on_transfer_missing():
    """RT f.card_max_120m | RL: current event has no card_id -> missing"""
    assert get_fact("f.card_max_120m", transfer(at(0)), sess([card(at(-1), amount=50)])) is MISSING


def test_rt_card_max_120m_type_filter():
    """RT f.card_max_120m | RL: among card payments (CARD_TXN) only"""
    h = [transfer(at(-1), amount=9999, card_id="K-1")]
    assert get_fact("f.card_max_120m", card(at(0), amount=5), sess(h)) == 5


def test_rt_card_max_120m_past_no_key():
    """RT f.card_max_120m | RL: A past event with no value there never counts"""
    assert get_fact("f.card_max_120m", card(at(0), amount=5), sess([_c_nokey_card(at(-1), amount=800)])) == 5


# ---- f.small_card_10m ----
def test_rt_small_card_10m_window_in():
    """RT f.small_card_10m | RL: whose time is in the 10 minutes before this event (both ends included)"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([card(at(-10), amount=50)])) == 1


def test_rt_small_card_10m_window_out():
    """RT f.small_card_10m | RL: 10 min + 1 s is outside"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([card(at(-10, -1), amount=50)])) == 0


def test_rt_small_card_10m_amount_100_counts():
    """RT f.small_card_10m | RL: whose event.amount is at most 100"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([card(at(-1), amount=100)])) == 1


def test_rt_small_card_10m_amount_101_not():
    """RT f.small_card_10m | RL: whose event.amount is at most 100"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([card(at(-1), amount=101)])) == 0


def test_rt_small_card_10m_amount_zero_counts():
    """RT f.small_card_10m | RL: whose event.amount is at most 100 (0 <= 100)"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([card(at(-1), amount=0)])) == 1


def test_rt_small_card_10m_no_amount_skipped():
    """RT f.small_card_10m | RL: events without event.amount are skipped"""
    noamt = ev("CARD_TXN", at(-1), account_id="A-1", card_id="K-1")
    assert get_fact("f.small_card_10m", card(at(0)), sess([noamt])) == 0


def test_rt_small_card_10m_current_not_counted():
    """RT f.small_card_10m | RL: The current event does not count"""
    assert get_fact("f.small_card_10m", card(at(0), amount=5), sess([])) == 0
    assert get_fact("f.small_card_10m", card(at(0), amount=5), sess([card(at(-1), amount=5)])) == 1


def test_rt_small_card_10m_counts_several():
    """RT f.small_card_10m | RL: Number of earlier card payments ... at most 100"""
    h = [card(at(-1), amount=1), card(at(-2), amount=99), card(at(-3), amount=100), card(at(-4), amount=5000)]
    assert get_fact("f.small_card_10m", card(at(0), amount=1), sess(h)) == 3


def test_rt_small_card_10m_wrong_card():
    """RT f.small_card_10m | RL: of the same card (card_id)"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([card(at(-1), amount=1, card_id="K-2")])) == 0


def test_rt_small_card_10m_empty():
    """RT f.small_card_10m | RL: 0 if none"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([])) == 0


def test_rt_small_card_10m_cur_no_key():
    """RT f.small_card_10m | RL: If the current event has no value there, the feature is missing"""
    assert get_fact("f.small_card_10m", _c_nokey_card(at(0)), sess([card(at(-1), amount=1)])) is MISSING


def test_rt_small_card_10m_on_transfer_missing():
    """RT f.small_card_10m | RL: current event has no card_id -> missing"""
    assert get_fact("f.small_card_10m", transfer(at(0)), sess([card(at(-1), amount=1)])) is MISSING


def test_rt_small_card_10m_past_no_key():
    """RT f.small_card_10m | RL: A past event with no value there never counts"""
    assert get_fact("f.small_card_10m", card(at(0)), sess([_c_nokey_card(at(-1), amount=1)])) == 0


def test_rt_small_card_10m_type_filter():
    """RT f.small_card_10m | RL: earlier card payments (CARD_TXN)"""
    h = [transfer(at(-1), amount=1, card_id="K-1"), bill(at(-1), amount=1, card_id="K-1")]
    assert get_fact("f.small_card_10m", card(at(0)), sess(h)) == 0


# ======================= part D =======================
# ---- Part D: LOGIN / DEVICE / identity family ----
_D_NOCUST = {"segment": "SALARIED"}  # customer dict without id
_D_C2 = other_customer("C-2")


def _d_cur(**kw):
    return login(at(0), success=kw.pop("success", True), **kw)


def _d_g(name, hist, cur=None):
    return get_fact(name, cur if cur is not None else _d_cur(), sess(hist))


_D_FAIL_NAMES = [("f.failed_25m", 25), ("f.failed_logins_20m", 20), ("f.failed_logins_30m", 30),
                 ("f.failed_logins_45m", 45), ("f.failed_logins_60m", 60)]


# ---------------- f.failed_25m / f.failed_logins_{N}m ----------------
@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_window_in_exactly_w(name, w):
    """RT f.failed_* | RL: "# LOGIN with event.success equals false ... N minutes"; window [t-W, t] inclusive"""
    assert _d_g(name, [login(at(-w), success=False)]) == 1


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_window_out_w_plus_1s(name, w):
    """RT f.failed_* | RL: "N minutes"; one second older than W does not count"""
    assert _d_g(name, [login(at(-w, -1), success=False)]) == 0


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_empty_history_is_zero(name, w):
    """RT f.failed_* | RL: "0 if none" """
    assert _d_g(name, []) == 0


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_current_not_counted(name, w):
    """RT f.failed_* | RL: "current event does not count" """
    assert _d_g(name, [], cur=login(at(0), success=False)) == 0
    assert _d_g(name, [login(at(-1), success=False)], cur=login(at(0), success=False)) == 1


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_wrong_customer_ignored(name, w):
    """RT f.failed_* | RL: shared key customer.id; other customer's failures do not count"""
    h = [login(at(-1), success=False, customer=_D_C2), login(at(-2), success=False, customer=_D_NOCUST)]
    assert _d_g(name, h) == 0


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_current_without_customer_id_missing(name, w):
    """RT f.failed_* | RL: key absent on the current event -> Missing (not 0)"""
    cur = login(at(0), success=True, customer=_D_NOCUST)
    assert _d_g(name, [login(at(-1), success=False)], cur=cur) is MISSING


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_only_login_type_counts(name, w):
    """RT f.failed_* | RL: "# LOGIN with ..." other types with success=false do not count"""
    h = [pw_reset(at(-1), success=False), transfer(at(-2), success=False), sim_swap(at(-3), success=False)]
    assert _d_g(name, h) == 0


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_success_must_equal_false(name, w):
    """RT f.failed_* | RL: "event.success equals false": true, null, 0, 'false', absent do not count"""
    ok = login(at(-1), success=True)
    null = login(at(-2), success=None)
    zero = login(at(-3), success=0)
    s = login(at(-4), success="false")
    absent = ev("LOGIN", at(-5), device_id="D-1", geo="Dhaka")
    assert _d_g(name, [ok, null, zero, s, absent]) == 0


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_counts_multiple_with_mixed(name, w):
    """RT f.failed_* | RL: counts every qualifying earlier LOGIN in window"""
    h = [login(at(-1), success=False), login(at(-2), success=False), login(at(-3), success=True),
         login(at(-4), success=False, device_id="D-9")]
    assert _d_g(name, h) == 3


@pytest.mark.parametrize("name,w", _D_FAIL_NAMES)
def test_rt_failed_event_at_exactly_t_counts(name, w):
    """RT f.failed_* | RL: window [t-W, t]; an earlier history event stamped exactly t counts"""
    assert _d_g(name, [login(at(0), success=False)]) == 1


@pytest.mark.parametrize("n", [10, 15, 90, 25, 5, 0])
def test_rt_failed_logins_unknown_n_missing(n):
    """RT f.failed_logins_{N}m | RL: "N is 20, 30, 45 or 60 only" -> any other N is Missing"""
    assert _d_g("f.failed_logins_%dm" % n, [login(at(-1), success=False)]) is MISSING


def test_rt_failed_25m_vs_20m_differ_at_22_minutes():
    """RT f.failed_25m | RL: separate 25 minute window"""
    h = [login(at(-22), success=False)]
    assert _d_g("f.failed_25m", h) == 1
    assert _d_g("f.failed_logins_20m", h) == 0


# ---------------- f.devices_60m ----------------
def test_rt_devices_60m_window_in():
    """RT f.devices_60m | RL: "# distinct event.device_id among LOGIN ... 60m" exactly 60 counts"""
    assert _d_g("f.devices_60m", [login(at(-60), device_id="D-5")]) == 1


def test_rt_devices_60m_window_out():
    """RT f.devices_60m | RL: 60m; 60m + 1s does not count"""
    assert _d_g("f.devices_60m", [login(at(-60, -1), device_id="D-5")]) == 0


def test_rt_devices_60m_empty_zero():
    """RT f.devices_60m | RL: "0 if none" """
    assert _d_g("f.devices_60m", []) == 0


def test_rt_devices_60m_current_not_counted():
    """RT f.devices_60m | RL: current event does not count"""
    cur = login(at(0), device_id="D-NEW")
    assert _d_g("f.devices_60m", [login(at(-1), device_id="D-1")], cur=cur) == 1
    assert _d_g("f.devices_60m", [], cur=cur) == 0


def test_rt_devices_60m_distinct_not_total():
    """RT f.devices_60m | RL: "distinct event.device_id" repeated device counts once"""
    h = [login(at(-1), device_id="D-1"), login(at(-2), device_id="D-1"), login(at(-3), device_id="D-2"),
         login(at(-4), success=False, device_id="D-3")]
    assert _d_g("f.devices_60m", h) == 3


def test_rt_devices_60m_wrong_customer():
    """RT f.devices_60m | RL: key customer.id"""
    h = [login(at(-1), device_id="D-7", customer=_D_C2), login(at(-2), device_id="D-8", customer=_D_NOCUST)]
    assert _d_g("f.devices_60m", h) == 0


def test_rt_devices_60m_current_without_customer_missing():
    """RT f.devices_60m | RL: key absent on current event -> Missing"""
    cur = login(at(0), customer=_D_NOCUST)
    assert _d_g("f.devices_60m", [login(at(-1))], cur=cur) is MISSING


def test_rt_devices_60m_only_login_type():
    """RT f.devices_60m | RL: "among LOGIN" only"""
    h = [pw_reset(at(-1), device_id="D-A"), transfer(at(-2)), device_change(at(-3))]
    assert _d_g("f.devices_60m", h) == 0


def test_rt_devices_60m_login_without_device_id_skipped():
    """RT f.devices_60m | RL: events without the counted field are skipped"""
    h = [ev("LOGIN", at(-1), geo="Dhaka", success=True), login(at(-2), device_id="D-1")]
    assert _d_g("f.devices_60m", h) == 1


def test_rt_devices_60m_distinct_by_type_and_value():
    """RT f.devices_60m | RL: distinct compares (type, value) so true and 1 differ"""
    h = [login(at(-1), device_id=True), login(at(-2), device_id=1), login(at(-3), device_id="1")]
    assert _d_g("f.devices_60m", h) == 3


def test_rt_devices_60m_counts_success_and_failed_logins():
    """RT f.devices_60m | RL: any LOGIN (no success filter)"""
    h = [login(at(-1), success=True, device_id="D-1"), login(at(-2), success=False, device_id="D-2")]
    assert _d_g("f.devices_60m", h) == 2


# ---------------- f.dev_fail_30m ----------------
def test_rt_dev_fail_30m_window_in():
    """RT f.dev_fail_30m | RL: "# LOGIN with event.success equals false ... 30m" exactly 30 counts"""
    assert _d_g("f.dev_fail_30m", [login(at(-30), success=False)]) == 1


def test_rt_dev_fail_30m_window_out():
    """RT f.dev_fail_30m | RL: 30m + 1s does not count"""
    assert _d_g("f.dev_fail_30m", [login(at(-30, -1), success=False)]) == 0


def test_rt_dev_fail_30m_empty_zero():
    """RT f.dev_fail_30m | RL: "0 if none" """
    assert _d_g("f.dev_fail_30m", []) == 0


def test_rt_dev_fail_30m_current_not_counted():
    """RT f.dev_fail_30m | RL: current event does not count"""
    assert _d_g("f.dev_fail_30m", [], cur=login(at(0), success=False)) == 0


def test_rt_dev_fail_30m_keyed_on_device_not_customer():
    """RT f.dev_fail_30m | RL: key device_id; another customer's failure on the SAME device counts, same customer on other device does not"""
    h = [login(at(-1), success=False, device_id="D-1", customer=_D_C2),
         login(at(-2), success=False, device_id="D-OTHER")]
    assert _d_g("f.dev_fail_30m", h) == 1


def test_rt_dev_fail_30m_current_without_device_missing():
    """RT f.dev_fail_30m | RL: key absent on current event -> Missing"""
    cur = ev("LOGIN", at(0), geo="Dhaka", success=False)
    assert _d_g("f.dev_fail_30m", [login(at(-1), success=False)], cur=cur) is MISSING


def test_rt_dev_fail_30m_only_login_with_false():
    """RT f.dev_fail_30m | RL: LOGIN with success equals false only"""
    h = [login(at(-1), success=True), login(at(-2), success=None), login(at(-3), success=0),
         login(at(-4), success="false"), transfer(at(-5), success=False)]
    assert _d_g("f.dev_fail_30m", h) == 0


def test_rt_dev_fail_30m_counts_multiple():
    """RT f.dev_fail_30m | RL: counts all qualifying earlier events"""
    h = [login(at(-1), success=False), login(at(-2), success=False), login(at(-3), success=True)]
    assert _d_g("f.dev_fail_30m", h) == 2


def test_rt_dev_fail_30m_device_value_type_matters():
    """RT f.dev_fail_30m | RL: values compared by (type, value) so true and 1 differ"""
    cur = login(at(0), device_id=1)
    assert _d_g("f.dev_fail_30m", [login(at(-1), success=False, device_id=True)], cur=cur) == 0


# ---------------- f.dev_people_60m ----------------
def test_rt_dev_people_60m_window_in():
    """RT f.dev_people_60m | RL: "# distinct event.customer.id among LOGIN or TRANSFER ... 60m" exactly 60 counts"""
    assert _d_g("f.dev_people_60m", [login(at(-60), customer=_D_C2)]) == 1


def test_rt_dev_people_60m_window_out():
    """RT f.dev_people_60m | RL: 60m + 1s does not count"""
    assert _d_g("f.dev_people_60m", [login(at(-60, -1), customer=_D_C2)]) == 0


def test_rt_dev_people_60m_empty_zero():
    """RT f.dev_people_60m | RL: "0 if none" """
    assert _d_g("f.dev_people_60m", []) == 0


def test_rt_dev_people_60m_current_not_counted():
    """RT f.dev_people_60m | RL: current event does not count"""
    cur = login(at(0), customer=_D_C2)
    assert _d_g("f.dev_people_60m", [], cur=cur) == 0
    assert _d_g("f.dev_people_60m", [login(at(-1))], cur=cur) == 1


def test_rt_dev_people_60m_login_or_transfer_both_count():
    """RT f.dev_people_60m | RL: "among LOGIN or TRANSFER" """
    h = [login(at(-1), customer=other_customer("C-2")), transfer(at(-2), customer=other_customer("C-3"))]
    assert _d_g("f.dev_people_60m", h) == 2


def test_rt_dev_people_60m_other_types_ignored():
    """RT f.dev_people_60m | RL: only LOGIN or TRANSFER; PASSWORD_RESET (has device_id) does not count"""
    h = [pw_reset(at(-1), device_id="D-1", customer=other_customer("C-2")),
         cashout(at(-2), device_id="D-1", customer=other_customer("C-3"))]
    assert _d_g("f.dev_people_60m", h) == 0


def test_rt_dev_people_60m_distinct_customers():
    """RT f.dev_people_60m | RL: "distinct" same customer repeated counts once"""
    h = [login(at(-1)), login(at(-2)), transfer(at(-3)), login(at(-4), customer=_D_C2)]
    assert _d_g("f.dev_people_60m", h) == 2


def test_rt_dev_people_60m_wrong_device():
    """RT f.dev_people_60m | RL: key device_id"""
    h = [login(at(-1), device_id="D-X", customer=_D_C2)]
    assert _d_g("f.dev_people_60m", h) == 0


def test_rt_dev_people_60m_current_without_device_missing():
    """RT f.dev_people_60m | RL: key absent on current event -> Missing"""
    cur = ev("LOGIN", at(0), geo="Dhaka", success=True)
    assert _d_g("f.dev_people_60m", [login(at(-1))], cur=cur) is MISSING


def test_rt_dev_people_60m_past_without_customer_id_skipped():
    """RT f.dev_people_60m | RL: events without the counted field are skipped"""
    h = [login(at(-1), customer=_D_NOCUST), login(at(-2), customer=_D_C2)]
    assert _d_g("f.dev_people_60m", h) == 1


def test_rt_dev_people_60m_includes_current_customer_if_earlier_event():
    """RT f.dev_people_60m | RL: distinct customers among earlier events (own earlier event on device counts as one)"""
    assert _d_g("f.dev_people_60m", [login(at(-1))]) == 1


# ---------------- f.dev_big_60m ----------------
def test_rt_dev_big_60m_window_in():
    """RT f.dev_big_60m | RL: "# TRANSFER or MFS_CASHOUT with event.amount at least 10000 ... 60m" exactly 60 counts"""
    assert _d_g("f.dev_big_60m", [transfer(at(-60), amount=10000)]) == 1


def test_rt_dev_big_60m_window_out():
    """RT f.dev_big_60m | RL: 60m + 1s does not count"""
    assert _d_g("f.dev_big_60m", [transfer(at(-60, -1), amount=10000)]) == 0


def test_rt_dev_big_60m_empty_zero():
    """RT f.dev_big_60m | RL: "0 if none" """
    assert _d_g("f.dev_big_60m", []) == 0


def test_rt_dev_big_60m_amount_threshold():
    """RT f.dev_big_60m | RL: amount at least 10000: 10000 counts, 9999 does not"""
    h = [transfer(at(-1), amount=10000), transfer(at(-2), amount=9999), transfer(at(-3), amount=250000)]
    assert _d_g("f.dev_big_60m", h) == 2


def test_rt_dev_big_60m_current_not_counted():
    """RT f.dev_big_60m | RL: current event does not count"""
    cur = transfer(at(0), amount=50000)
    assert _d_g("f.dev_big_60m", [], cur=cur) == 0
    assert _d_g("f.dev_big_60m", [transfer(at(-1), amount=20000)], cur=cur) == 1


def test_rt_dev_big_60m_wrong_device():
    """RT f.dev_big_60m | RL: key device_id"""
    assert _d_g("f.dev_big_60m", [transfer(at(-1), amount=20000, device_id="D-9")]) == 0


def test_rt_dev_big_60m_other_customer_same_device_counts():
    """RT f.dev_big_60m | RL: key is device_id, not customer"""
    assert _d_g("f.dev_big_60m", [transfer(at(-1), amount=20000, customer=_D_C2)]) == 1


def test_rt_dev_big_60m_current_without_device_missing():
    """RT f.dev_big_60m | RL: key absent on current event -> Missing"""
    cur = ev("LOGIN", at(0), geo="Dhaka", success=True)
    assert _d_g("f.dev_big_60m", [transfer(at(-1), amount=20000)], cur=cur) is MISSING


def test_rt_dev_big_60m_cashout_without_device_id_never_counts():
    """RT f.dev_big_60m | RL: MFS_CASHOUT has no device_id (problem statement 7.3), so it has no key and cannot match"""
    assert _d_g("f.dev_big_60m", [cashout(at(-1), amount=50000)]) == 0


def test_rt_dev_big_60m_cashout_carrying_device_id_counts():
    """RT f.dev_big_60m | RL: "TRANSFER or MFS_CASHOUT" - a cashout that does carry the same device_id qualifies"""
    assert _d_g("f.dev_big_60m", [cashout(at(-1), amount=50000, device_id="D-1")]) == 1


def test_rt_dev_big_60m_other_types_ignored():
    """RT f.dev_big_60m | RL: only TRANSFER or MFS_CASHOUT; LOGIN/CARD_TXN/BILL_PAY with big amount and same device do not"""
    h = [login(at(-1), amount=50000), card(at(-2), amount=50000, device_id="D-1"),
         bill(at(-3), amount=50000, device_id="D-1")]
    assert _d_g("f.dev_big_60m", h) == 0


def test_rt_dev_big_60m_missing_amount_skipped():
    """RT f.dev_big_60m | RL: events without event.amount are skipped"""
    t = transfer(at(-1))
    del t["amount"]
    assert _d_g("f.dev_big_60m", [t]) == 0


# ---------------- mins_since family ----------------
_D_MINS = [
    ("f.mins_since_sim_swap", lambda ts, **k: sim_swap(ts, **k)),
    ("f.mins_since_device_change", lambda ts, **k: device_change(ts, **k)),
    ("f.mins_since_reset", lambda ts, **k: pw_reset(ts, **k)),
    ("f.mins_since_login", lambda ts, **k: login(ts, success=True, **k)),
    ("f.mins_since_fail", lambda ts, **k: login(ts, success=False, **k)),
]
_D_MINS_IDS = [n for n, _ in _D_MINS]


def _d_mcur(**kw):
    return transfer(at(0), **kw)


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_empty_missing(name, mk):
    """RT f.mins_since_* | RL: "Missing if none" """
    assert get_fact(name, _d_mcur(), sess([])) is MISSING


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_basic_and_floor(name, mk):
    """RT f.mins_since_* | RL: whole minutes, floored (15m00s -> 15, 15m59s -> 15, 16m00s -> 16)"""
    assert get_fact(name, _d_mcur(), sess([mk(at(-15))])) == 15
    assert get_fact(name, _d_mcur(), sess([mk(at(-15, -59))])) == 15
    assert get_fact(name, _d_mcur(), sess([mk(at(-16))])) == 16
    assert get_fact(name, _d_mcur(), sess([mk(at(0, -59))])) == 0


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_no_window(name, mk):
    """RT f.mins_since_* | RL: no window; an event 3 days earlier still counts"""
    assert get_fact(name, _d_mcur(), sess([mk(at(-3 * 24 * 60))])) == 3 * 24 * 60


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_latest_by_ts_not_history_order(name, mk):
    """RT f.mins_since_* | RL: "latest earlier" event by ts, regardless of history order"""
    assert get_fact(name, _d_mcur(), sess([mk(at(-5)), mk(at(-40)), mk(at(-20))])) == 5
    assert get_fact(name, _d_mcur(), sess([mk(at(-40)), mk(at(-5))])) == 5


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_other_customer_ignored(name, mk):
    """RT f.mins_since_* | RL: key customer.id; other customer's event does not count"""
    h = [mk(at(-1), customer=_D_C2), mk(at(-2), customer=_D_NOCUST)]
    assert get_fact(name, _d_mcur(), sess(h)) is MISSING
    assert get_fact(name, _d_mcur(), sess(h + [mk(at(-9))])) == 9


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_current_without_customer_id_missing(name, mk):
    """RT f.mins_since_* | RL: key absent on current event -> Missing"""
    cur = transfer(at(0), customer=_D_NOCUST)
    assert get_fact(name, cur, sess([mk(at(-5))])) is MISSING


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_current_event_not_counted(name, mk):
    """RT f.mins_since_* | RL: "latest earlier" - the current event itself is not in history and does not count"""
    cur = mk(at(0))
    assert get_fact(name, cur, sess([])) is MISSING
    assert get_fact(name, cur, sess([mk(at(-7))])) == 7


@pytest.mark.parametrize("name,mk", _D_MINS, ids=_D_MINS_IDS)
def test_rt_mins_since_same_ts_earlier_event_is_zero(name, mk):
    """RT f.mins_since_* | RL: an earlier event stamped exactly t gives 0"""
    assert get_fact(name, _d_mcur(), sess([mk(at(0))])) == 0


def test_rt_mins_since_sim_swap_night0_number():
    """RT f.mins_since_sim_swap | RL: Night 0 numbers: swap at T, event at T+15min -> 15"""
    assert get_fact("f.mins_since_sim_swap", transfer(at(15)), sess([sim_swap(at(0))])) == 15


def test_rt_mins_since_sim_swap_only_sim_swap_type():
    """RT f.mins_since_sim_swap | RL: "latest earlier SIM_SWAP" other types do not count"""
    h = [pw_reset(at(-1)), device_change(at(-2)), login(at(-3)), transfer(at(-4))]
    assert get_fact("f.mins_since_sim_swap", _d_mcur(), sess(h)) is MISSING


def test_rt_mins_since_device_change_only_that_type():
    """RT f.mins_since_device_change | RL: only DEVICE_CHANGE counts"""
    h = [pw_reset(at(-1)), sim_swap(at(-2)), login(at(-3))]
    assert get_fact("f.mins_since_device_change", _d_mcur(), sess(h)) is MISSING


def test_rt_mins_since_reset_only_that_type():
    """RT f.mins_since_reset | RL: only PASSWORD_RESET counts"""
    h = [device_change(at(-1)), sim_swap(at(-2)), login(at(-3))]
    assert get_fact("f.mins_since_reset", _d_mcur(), sess(h)) is MISSING


def test_rt_mins_since_login_needs_success_true():
    """RT f.mins_since_login | RL: "latest earlier LOGIN with success equals true": false/null/1/'true' do not count"""
    h = [login(at(-1), success=False), login(at(-2), success=None), login(at(-3), success=1),
         login(at(-4), success="true"), transfer(at(-5), success=True)]
    assert get_fact("f.mins_since_login", _d_mcur(), sess(h)) is MISSING


def test_rt_mins_since_login_skips_newer_failed():
    """RT f.mins_since_login | RL: the latest SUCCESSFUL login, newer failed logins are skipped"""
    h = [login(at(-30), success=True), login(at(-10), success=True), login(at(-3), success=False)]
    assert get_fact("f.mins_since_login", _d_mcur(), sess(h)) == 10


def test_rt_mins_since_fail_needs_success_false():
    """RT f.mins_since_fail | RL: "latest earlier LOGIN with success equals false": true/null/0/'false' do not count"""
    h = [login(at(-1), success=True), login(at(-2), success=None), login(at(-3), success=0),
         login(at(-4), success="false"), transfer(at(-5), success=False)]
    assert get_fact("f.mins_since_fail", _d_mcur(), sess(h)) is MISSING


def test_rt_mins_since_fail_skips_newer_success():
    """RT f.mins_since_fail | RL: the latest FAILED login, newer successful logins are skipped"""
    h = [login(at(-30), success=False), login(at(-10), success=False), login(at(-3), success=True)]
    assert get_fact("f.mins_since_fail", _d_mcur(), sess(h)) == 10


def test_rt_mins_since_login_works_from_login_current_event():
    """RT f.mins_since_login | RL: current event may be a LOGIN itself; only earlier logins count"""
    assert get_fact("f.mins_since_login", login(at(0), success=True), sess([login(at(-12), success=True)])) == 12


# ---------------- f.last_reset_method ----------------
def test_rt_last_reset_method_basic():
    """RT f.last_reset_method | RL: "event.method of the latest earlier PASSWORD_RESET" """
    h = [pw_reset(at(-30), method="SMS_OTP"), pw_reset(at(-5), method="CALL_CENTER")]
    assert get_fact("f.last_reset_method", _d_mcur(), sess(h)) == "CALL_CENTER"


def test_rt_last_reset_method_latest_by_ts_not_order():
    """RT f.last_reset_method | RL: latest by ts even if history lists it first"""
    h = [pw_reset(at(-5), method="NEW"), pw_reset(at(-30), method="OLD")]
    assert get_fact("f.last_reset_method", _d_mcur(), sess(h)) == "NEW"


def test_rt_last_reset_method_no_window():
    """RT f.last_reset_method | RL: "no window" """
    assert get_fact("f.last_reset_method", _d_mcur(), sess([pw_reset(at(-5000), method="M")])) == "M"


def test_rt_last_reset_method_empty_missing():
    """RT f.last_reset_method | RL: "missing if none" """
    assert get_fact("f.last_reset_method", _d_mcur(), sess([])) is MISSING


def test_rt_last_reset_method_latest_without_method_is_missing():
    """RT f.last_reset_method | RL: "missing if none or no method": the LATEST reset lacks method -> Missing, do not fall back to older"""
    newest = pw_reset(at(-5))
    del newest["method"]
    h = [pw_reset(at(-30), method="SMS_OTP"), newest]
    assert get_fact("f.last_reset_method", _d_mcur(), sess(h)) is MISSING


def test_rt_last_reset_method_other_customer_ignored():
    """RT f.last_reset_method | RL: key customer.id"""
    h = [pw_reset(at(-1), method="X", customer=_D_C2), pw_reset(at(-2), method="Y", customer=_D_NOCUST)]
    assert get_fact("f.last_reset_method", _d_mcur(), sess(h)) is MISSING


def test_rt_last_reset_method_current_without_customer_missing():
    """RT f.last_reset_method | RL: key absent on current event -> Missing"""
    cur = transfer(at(0), customer=_D_NOCUST)
    assert get_fact("f.last_reset_method", cur, sess([pw_reset(at(-1))])) is MISSING


def test_rt_last_reset_method_only_password_reset_type():
    """RT f.last_reset_method | RL: only PASSWORD_RESET; other events with a method field are ignored"""
    h = [login(at(-1), method="FAKE"), sim_swap(at(-2), method="FAKE")]
    assert get_fact("f.last_reset_method", _d_mcur(), sess(h)) is MISSING


def test_rt_last_reset_method_current_not_counted():
    """RT f.last_reset_method | RL: "earlier" - current PASSWORD_RESET is not its own predecessor"""
    assert get_fact("f.last_reset_method", pw_reset(at(0), method="CUR"), sess([])) is MISSING


# ---------------- f.new_device ----------------
def test_rt_new_device_basic():
    """RT f.new_device | RL: "event.new_device_id of the latest earlier DEVICE_CHANGE" """
    h = [device_change(at(-30), new="D-OLD"), device_change(at(-5), new="D-NEW")]
    assert get_fact("f.new_device", _d_mcur(), sess(h)) == "D-NEW"


def test_rt_new_device_latest_by_ts_not_order():
    """RT f.new_device | RL: latest by ts even if history lists it first"""
    h = [device_change(at(-5), new="D-NEW"), device_change(at(-30), new="D-OLD")]
    assert get_fact("f.new_device", _d_mcur(), sess(h)) == "D-NEW"


def test_rt_new_device_no_window():
    """RT f.new_device | RL: "no window" """
    assert get_fact("f.new_device", _d_mcur(), sess([device_change(at(-9999), new="D-Z")])) == "D-Z"


def test_rt_new_device_empty_missing():
    """RT f.new_device | RL: "missing if none" """
    assert get_fact("f.new_device", _d_mcur(), sess([])) is MISSING


def test_rt_new_device_latest_without_field_missing():
    """RT f.new_device | RL: "missing if none or no new_device_id": latest change lacks it -> Missing"""
    newest = device_change(at(-5))
    del newest["new_device_id"]
    h = [device_change(at(-30), new="D-OLD"), newest]
    assert get_fact("f.new_device", _d_mcur(), sess(h)) is MISSING


def test_rt_new_device_other_customer_ignored():
    """RT f.new_device | RL: key customer.id"""
    h = [device_change(at(-1), new="D-X", customer=_D_C2), device_change(at(-2), new="D-Y", customer=_D_NOCUST)]
    assert get_fact("f.new_device", _d_mcur(), sess(h)) is MISSING


def test_rt_new_device_current_without_customer_missing():
    """RT f.new_device | RL: key absent on current event -> Missing"""
    cur = transfer(at(0), customer=_D_NOCUST)
    assert get_fact("f.new_device", cur, sess([device_change(at(-1))])) is MISSING


def test_rt_new_device_only_device_change_type():
    """RT f.new_device | RL: only DEVICE_CHANGE; a LOGIN carrying new_device_id is ignored"""
    h = [login(at(-1), new_device_id="D-FAKE")]
    assert get_fact("f.new_device", _d_mcur(), sess(h)) is MISSING


def test_rt_new_device_not_old_device_id():
    """RT f.new_device | RL: returns new_device_id, not old_device_id"""
    assert get_fact("f.new_device", _d_mcur(), sess([device_change(at(-1), old="D-OLD", new="D-NEW")])) == "D-NEW"


# ======================= part E =======================
# ---- Part E: cash-out / payee / memo family ----

def _E(name, event, history=()):
    return get_fact(name, event, sess(history))


def _E_noacct(e):
    e = dict(e)
    e.pop("account_id")
    return e


_E_NOCUST = {"segment": "GENERAL"}  # customer without id


def _E_xfer(ts, sender="A-1", cp="X-1", **kw):
    return transfer(ts, account_id=sender, cp=cp, **kw)


# ===== f.agents_90m =====
def test_rt_agents_90m_empty_history_current_counts():
    """RT f.agents_90m | RL: current event counts if it qualifies; 0 if none"""
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-1")) == 1


def test_rt_agents_90m_empty_history_current_not_cashout_zero():
    """RT f.agents_90m | RL: 0 if none"""
    assert _E("f.agents_90m", bill(at(0))) == 0


def test_rt_agents_90m_distinct_agents():
    """RT f.agents_90m | RL: # distinct event.agent_id among MFS_CASHOUT"""
    h = [cashout(at(-10), agent_id="AG-1"), cashout(at(-5), agent_id="AG-2", seq=2)]
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-3", seq=3), h) == 3


def test_rt_agents_90m_same_agent_counted_once():
    """RT f.agents_90m | RL: # distinct event.agent_id"""
    h = [cashout(at(-10), agent_id="AG-1"), cashout(at(-5), agent_id="AG-1", seq=2)]
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-1", seq=3), h) == 1


def test_rt_agents_90m_window_in_exactly_90():
    """RT f.agents_90m | RL: window W = ts in [t-W, t] (both ends included)"""
    h = [cashout(at(-90), agent_id="AG-1")]
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-2", seq=2), h) == 2


def test_rt_agents_90m_window_out_90_plus_1s():
    """RT f.agents_90m | RL: window W = ts in [t-W, t]"""
    h = [cashout(at(-90, -1), agent_id="AG-1")]
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-2", seq=2), h) == 1


def test_rt_agents_90m_past_event_at_exactly_t_counts():
    """RT f.agents_90m | RL: ts in [t-W, t] (both ends included)"""
    h = [cashout(at(0), agent_id="AG-1")]
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-2", seq=2), h) == 2


def test_rt_agents_90m_wrong_account():
    """RT f.agents_90m | RL: a past event counts only if same key value (account_id)"""
    h = [cashout(at(-5), account_id="A-2", agent_id="AG-1")]
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-2", seq=2), h) == 1


def test_rt_agents_90m_type_filter():
    """RT f.agents_90m | RL: # distinct event.agent_id among MFS_CASHOUT"""
    h = [transfer(at(-5), agent_id="AG-1")]
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-2", seq=2), h) == 1


def test_rt_agents_90m_current_without_agent_does_not_count():
    """RT f.agents_90m | RL: current counts if qualifies (cash-out with an agent_id)"""
    cur = cashout(at(0))
    cur.pop("agent_id")
    h = [cashout(at(-5), agent_id="AG-1")]
    assert _E("f.agents_90m", cur, h) == 1


def test_rt_agents_90m_current_non_cashout_does_not_count():
    """RT f.agents_90m | RL: current counts if qualifies"""
    h = [cashout(at(-5), agent_id="AG-1")]
    assert _E("f.agents_90m", transfer(at(0), seq=2, agent_id="AG-9"), h) == 1


def test_rt_agents_90m_current_without_account_missing():
    """RT f.agents_90m | RL: if the current event has no value for the key the feature is missing"""
    h = [cashout(at(-5), agent_id="AG-1")]
    assert _E("f.agents_90m", _E_noacct(cashout(at(0), agent_id="AG-2", seq=2)), h) is MISSING


def test_rt_agents_90m_past_without_account_ignored():
    """RT f.agents_90m | RL: a past event counts only if same key value"""
    p = _E_noacct(cashout(at(-5), agent_id="AG-1"))
    assert _E("f.agents_90m", cashout(at(0), agent_id="AG-2", seq=2), [p]) == 1


def test_rt_agents_90m_distinct_by_type():
    """RT f.agents_90m | RL: "Distinct" = distinct values (different types differ)"""
    h = [cashout(at(-5), agent_id=1)]
    assert _E("f.agents_90m", cashout(at(0), agent_id=True, seq=2), h) == 2


# ===== f.bills_20m =====
def test_rt_bills_20m_empty_zero():
    """RT f.bills_20m | RL: # BILL_PAY ... 0 if none"""
    assert _E("f.bills_20m", bill(at(0))) == 0


def test_rt_bills_20m_current_not_counted():
    """RT f.bills_20m | RL: current NOT counted"""
    h = [bill(at(-5))]
    assert _E("f.bills_20m", bill(at(0), seq=2), h) == 1


def test_rt_bills_20m_window_in_exactly_20():
    """RT f.bills_20m | RL: window ts in [t-W, t] (both ends included)"""
    assert _E("f.bills_20m", bill(at(0), seq=2), [bill(at(-20))]) == 1


def test_rt_bills_20m_window_out_20_plus_1s():
    """RT f.bills_20m | RL: window ts in [t-W, t]"""
    assert _E("f.bills_20m", bill(at(0), seq=2), [bill(at(-20, -1))]) == 0


def test_rt_bills_20m_past_at_t_counts():
    """RT f.bills_20m | RL: ts in [t-W, t] (both ends included)"""
    assert _E("f.bills_20m", bill(at(0), seq=2), [bill(at(0))]) == 1


def test_rt_bills_20m_wrong_account():
    """RT f.bills_20m | RL: key account_id"""
    assert _E("f.bills_20m", bill(at(0), seq=2), [bill(at(-5), account_id="A-2")]) == 0


def test_rt_bills_20m_type_filter():
    """RT f.bills_20m | RL: # BILL_PAY"""
    h = [transfer(at(-5)), cashout(at(-4), seq=2), card(at(-3), seq=3)]
    assert _E("f.bills_20m", bill(at(0), seq=4), h) == 0


def test_rt_bills_20m_counts_several():
    """RT f.bills_20m | RL: # BILL_PAY"""
    h = [bill(at(-15)), bill(at(-10), seq=2), bill(at(-1), seq=3)]
    assert _E("f.bills_20m", bill(at(0), seq=4), h) == 3


def test_rt_bills_20m_current_without_account_missing():
    """RT f.bills_20m | RL: if the current event has no value for the key the feature is missing"""
    assert _E("f.bills_20m", _E_noacct(bill(at(0))), [bill(at(-5))]) is MISSING


def test_rt_bills_20m_current_of_other_type_with_account_counts_past():
    """RT f.bills_20m | RL: key account_id from the current event (any event type)"""
    assert _E("f.bills_20m", transfer(at(0), seq=2), [bill(at(-5))]) == 1


# ===== f.cash_count_60m =====
def test_rt_cash_count_60m_empty_zero():
    """RT f.cash_count_60m | RL: # MFS_CASHOUT ... 0 if none"""
    assert _E("f.cash_count_60m", cashout(at(0))) == 0


def test_rt_cash_count_60m_current_not_counted():
    """RT f.cash_count_60m | RL: current NOT counted"""
    assert _E("f.cash_count_60m", cashout(at(0), seq=2), [cashout(at(-5))]) == 1


def test_rt_cash_count_60m_window_in_exactly_60():
    """RT f.cash_count_60m | RL: window ts in [t-W, t] (both ends included)"""
    assert _E("f.cash_count_60m", cashout(at(0), seq=2), [cashout(at(-60))]) == 1


def test_rt_cash_count_60m_window_out_60_plus_1s():
    """RT f.cash_count_60m | RL: window ts in [t-W, t]"""
    assert _E("f.cash_count_60m", cashout(at(0), seq=2), [cashout(at(-60, -1))]) == 0


def test_rt_cash_count_60m_key_is_customer_not_account():
    """RT f.cash_count_60m | RL: key customer.id"""
    h = [cashout(at(-5), account_id="A-2")]
    assert _E("f.cash_count_60m", cashout(at(0), seq=2), h) == 1


def test_rt_cash_count_60m_other_customer_same_account_ignored():
    """RT f.cash_count_60m | RL: key customer.id"""
    h = [cashout(at(-5), customer=other_customer())]
    assert _E("f.cash_count_60m", cashout(at(0), seq=2), h) == 0


def test_rt_cash_count_60m_type_filter():
    """RT f.cash_count_60m | RL: # MFS_CASHOUT"""
    h = [transfer(at(-5)), bill(at(-4), seq=2)]
    assert _E("f.cash_count_60m", cashout(at(0), seq=3), h) == 0


def test_rt_cash_count_60m_current_without_customer_id_missing():
    """RT f.cash_count_60m | RL: if the current event has no value for the key the feature is missing"""
    cur = cashout(at(0), seq=2, customer=_E_NOCUST)
    assert _E("f.cash_count_60m", cur, [cashout(at(-5))]) is MISSING


def test_rt_cash_count_60m_past_without_customer_id_ignored():
    """RT f.cash_count_60m | RL: a past event counts only if same key value"""
    h = [cashout(at(-5), customer=_E_NOCUST)]
    assert _E("f.cash_count_60m", cashout(at(0), seq=2), h) == 0


def test_rt_cash_count_60m_current_without_account_still_counts():
    """RT f.cash_count_60m | RL: key is customer.id, account_id is irrelevant"""
    cur = _E_noacct(cashout(at(0), seq=2))
    assert _E("f.cash_count_60m", cur, [cashout(at(-5))]) == 1


# ===== f.cash_max_45m =====
def test_rt_cash_max_45m_empty_missing():
    """RT f.cash_max_45m | RL: missing if none"""
    assert _E("f.cash_max_45m", cashout(at(0))) is MISSING


def test_rt_cash_max_45m_largest():
    """RT f.cash_max_45m | RL: largest event.amount among MFS_CASHOUT"""
    h = [cashout(at(-30), amount=500), cashout(at(-20), amount=9000, seq=2), cashout(at(-10), amount=700, seq=3)]
    assert _E("f.cash_max_45m", cashout(at(0), seq=4), h) == 9000


def test_rt_cash_max_45m_current_not_counted():
    """RT f.cash_max_45m | RL: current NOT counted"""
    h = [cashout(at(-10), amount=500)]
    assert _E("f.cash_max_45m", cashout(at(0), amount=99999, seq=2), h) == 500


def test_rt_cash_max_45m_current_only_is_missing():
    """RT f.cash_max_45m | RL: current NOT counted; missing if none"""
    assert _E("f.cash_max_45m", cashout(at(0), amount=99999)) is MISSING


def test_rt_cash_max_45m_window_in_exactly_45():
    """RT f.cash_max_45m | RL: window ts in [t-W, t] (both ends included)"""
    assert _E("f.cash_max_45m", cashout(at(0), seq=2), [cashout(at(-45), amount=800)]) == 800


def test_rt_cash_max_45m_window_out_45_plus_1s():
    """RT f.cash_max_45m | RL: window ts in [t-W, t]"""
    assert _E("f.cash_max_45m", cashout(at(0), seq=2), [cashout(at(-45, -1), amount=800)]) is MISSING


def test_rt_cash_max_45m_big_outside_window_ignored():
    """RT f.cash_max_45m | RL: window [t-W, t]"""
    h = [cashout(at(-50), amount=90000), cashout(at(-10), amount=300, seq=2)]
    assert _E("f.cash_max_45m", cashout(at(0), seq=3), h) == 300


def test_rt_cash_max_45m_wrong_account():
    """RT f.cash_max_45m | RL: key account_id"""
    h = [cashout(at(-5), account_id="A-2", amount=9000)]
    assert _E("f.cash_max_45m", cashout(at(0), seq=2), h) is MISSING


def test_rt_cash_max_45m_type_filter():
    """RT f.cash_max_45m | RL: largest event.amount among MFS_CASHOUT"""
    h = [transfer(at(-5), amount=90000), card(at(-4), amount=80000, seq=2)]
    assert _E("f.cash_max_45m", cashout(at(0), seq=3), h) is MISSING


def test_rt_cash_max_45m_current_without_account_missing():
    """RT f.cash_max_45m | RL: if the current event has no value for the key the feature is missing"""
    assert _E("f.cash_max_45m", _E_noacct(cashout(at(0), seq=2)), [cashout(at(-5), amount=800)]) is MISSING


def test_rt_cash_max_45m_past_amountless_skipped():
    """RT f.cash_max_45m | RL: largest event.amount (events without amount have none)"""
    p = cashout(at(-5))
    p.pop("amount")
    h = [p, cashout(at(-4), amount=250, seq=2)]
    assert _E("f.cash_max_45m", cashout(at(0), seq=3), h) == 250


# ===== f.cashouts_10m =====
def test_rt_cashouts_10m_empty_zero():
    """RT f.cashouts_10m | RL: # MFS_CASHOUT ... 0 if none"""
    assert _E("f.cashouts_10m", cashout(at(0))) == 0


def test_rt_cashouts_10m_current_not_counted():
    """RT f.cashouts_10m | RL: current NOT counted"""
    assert _E("f.cashouts_10m", cashout(at(0), seq=3), [cashout(at(-3)), cashout(at(-2), seq=2)]) == 2


def test_rt_cashouts_10m_window_in_exactly_10():
    """RT f.cashouts_10m | RL: window ts in [t-W, t] (both ends included)"""
    assert _E("f.cashouts_10m", cashout(at(0), seq=2), [cashout(at(-10))]) == 1


def test_rt_cashouts_10m_window_out_10_plus_1s():
    """RT f.cashouts_10m | RL: window ts in [t-W, t]"""
    assert _E("f.cashouts_10m", cashout(at(0), seq=2), [cashout(at(-10, -1))]) == 0


def test_rt_cashouts_10m_past_at_t_counts():
    """RT f.cashouts_10m | RL: ts in [t-W, t] (both ends included)"""
    assert _E("f.cashouts_10m", cashout(at(0), seq=2), [cashout(at(0))]) == 1


def test_rt_cashouts_10m_wrong_account():
    """RT f.cashouts_10m | RL: key account_id"""
    assert _E("f.cashouts_10m", cashout(at(0), seq=2), [cashout(at(-3), account_id="A-2")]) == 0


def test_rt_cashouts_10m_same_customer_other_account_ignored():
    """RT f.cashouts_10m | RL: key account_id (not customer.id)"""
    h = [cashout(at(-3), account_id="A-2")]  # same customer C-1, other account
    assert _E("f.cashouts_10m", cashout(at(0), seq=2), h) == 0


def test_rt_cashouts_10m_type_filter():
    """RT f.cashouts_10m | RL: # MFS_CASHOUT"""
    h = [transfer(at(-3)), bill(at(-2), seq=2), card(at(-1), seq=3)]
    assert _E("f.cashouts_10m", cashout(at(0), seq=4), h) == 0


def test_rt_cashouts_10m_current_without_account_missing():
    """RT f.cashouts_10m | RL: if the current event has no value for the key the feature is missing"""
    assert _E("f.cashouts_10m", _E_noacct(cashout(at(0), seq=2)), [cashout(at(-3))]) is MISSING


def test_rt_cashouts_10m_past_without_account_ignored():
    """RT f.cashouts_10m | RL: a past event counts only if same key value"""
    assert _E("f.cashouts_10m", cashout(at(0), seq=2), [_E_noacct(cashout(at(-3)))]) == 0


# ===== payee senders family (key counterparty.account_id) =====
# pairing (compiler_prompt.md): cp_senders_30m = 30m current counts; senders_15m = 15m current counts;
# senders_to_cp_60m = 60m current counts; payers_60m = 60m current NOT counted.
_E_SENDERS = [("f.cp_senders_30m", 30, True), ("f.senders_15m", 15, True),
              ("f.senders_to_cp_60m", 60, True), ("f.payers_60m", 60, False)]


def _E_senders_tests():
    pass


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_empty_history_current_rule(name, w, cur):
    """RT f.senders family | RL: current counts if qualifies (payers_60m: NOT counted); 0 if none"""
    assert _E(name, _E_xfer(at(0), sender="A-1")) == (1 if cur else 0)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_distinct_senders(name, w, cur):
    """RT f.senders family | RL: # distinct event.account_id among TRANSFER"""
    h = [_E_xfer(at(-3), sender="A-2"), _E_xfer(at(-2), sender="A-3", seq=2)]
    assert _E(name, _E_xfer(at(0), sender="A-1", seq=3), h) == (3 if cur else 2)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_same_sender_once(name, w, cur):
    """RT f.senders family | RL: # distinct event.account_id"""
    h = [_E_xfer(at(-3), sender="A-2"), _E_xfer(at(-2), sender="A-2", seq=2)]
    assert _E(name, _E_xfer(at(0), sender="A-2", seq=3), h) == 1


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_current_same_as_past_sender_not_double_counted(name, w, cur):
    """RT f.senders family | RL: distinct values; current counts once if same account as earlier"""
    h = [_E_xfer(at(-3), sender="A-2")]
    assert _E(name, _E_xfer(at(0), sender="A-2", seq=2), h) == 1


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_window_in_exactly_w(name, w, cur):
    """RT f.senders family | RL: window ts in [t-W, t] (both ends included)"""
    h = [_E_xfer(at(-w), sender="A-2")]
    assert _E(name, _E_xfer(at(0), sender="A-1", seq=2), h) == (2 if cur else 1)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_window_out_w_plus_1s(name, w, cur):
    """RT f.senders family | RL: window ts in [t-W, t]"""
    h = [_E_xfer(at(-w, -1), sender="A-2")]
    assert _E(name, _E_xfer(at(0), sender="A-1", seq=2), h) == (1 if cur else 0)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_past_at_t_counts(name, w, cur):
    """RT f.senders family | RL: ts in [t-W, t] (both ends included)"""
    h = [_E_xfer(at(0), sender="A-2")]
    assert _E(name, _E_xfer(at(0), sender="A-1", seq=2), h) == (2 if cur else 1)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_other_payee_ignored(name, w, cur):
    """RT f.senders family | RL: key counterparty.account_id (same payee account)"""
    h = [_E_xfer(at(-3), sender="A-2", cp="X-2")]
    assert _E(name, _E_xfer(at(0), sender="A-1", seq=2), h) == (1 if cur else 0)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_type_filter(name, w, cur):
    """RT f.senders family | RL: among TRANSFER (a cash-out/bill of another account does not count)"""
    h = [cashout(at(-3), account_id="A-2", counterparty={"account_id": "X-1"}),
         bill(at(-2), account_id="A-3", seq=2, counterparty={"account_id": "X-1"})]
    assert _E(name, _E_xfer(at(0), sender="A-1", seq=3), h) == (1 if cur else 0)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_non_transfer_current_missing(name, w, cur):
    """RT f.senders family | RL: key counterparty.account_id absent on a non-TRANSFER current event -> missing"""
    assert _E(name, cashout(at(0), seq=2), [_E_xfer(at(-3), sender="A-2")]) is MISSING


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_current_transfer_without_payee_missing(name, w, cur):
    """RT f.senders family | RL: if the current event has no value for the key the feature is missing"""
    c = _E_xfer(at(0), sender="A-1", seq=2)
    c["counterparty"] = {"bank": "B"}
    assert _E(name, c, [_E_xfer(at(-3), sender="A-2")]) is MISSING


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_past_transfer_without_payee_ignored(name, w, cur):
    """RT f.senders family | RL: a past event counts only if same key value"""
    p = _E_xfer(at(-3), sender="A-2")
    p.pop("counterparty")
    assert _E(name, _E_xfer(at(0), sender="A-1", seq=2), [p]) == (1 if cur else 0)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_distinct_by_type(name, w, cur):
    """RT f.senders family | RL: "Distinct" = distinct values (different types differ)"""
    h = [_E_xfer(at(-3), sender=1)]
    assert _E(name, _E_xfer(at(0), sender=True, seq=2), h) == (2 if cur else 1)


@pytest.mark.parametrize("name,w,cur", _E_SENDERS)
def test_rt_senders_current_without_sender_account(name, w, cur):
    """RT f.senders family | RL: current counts if qualifies (needs an event.account_id to be a distinct sender)"""
    c = _E_noacct(_E_xfer(at(0), seq=2))
    h = [_E_xfer(at(-3), sender="A-2")]
    assert _E(name, c, h) == 1


# ===== f.cust_amt_60m =====
def test_rt_cust_amt_60m_empty_zero():
    """RT f.cust_amt_60m | RL: sum ... 0 if none"""
    assert _E("f.cust_amt_60m", transfer(at(0))) == 0


def test_rt_cust_amt_60m_sums_transfers():
    """RT f.cust_amt_60m | RL: sum of event.amount over TRANSFER or LOGIN"""
    h = [transfer(at(-30), amount=1500), transfer(at(-5), amount=2500, seq=2)]
    assert _E("f.cust_amt_60m", transfer(at(0), amount=9999, seq=3), h) == 4000


def test_rt_cust_amt_60m_current_not_counted():
    """RT f.cust_amt_60m | RL: current NOT counted"""
    assert _E("f.cust_amt_60m", transfer(at(0), amount=7000), []) == 0


def test_rt_cust_amt_60m_login_amountless_skipped_login_with_amount_summed():
    """RT f.cust_amt_60m | RL: TRANSFER or LOGIN (events without amount skipped)"""
    h = [transfer(at(-30), amount=500), login(at(-20), seq=2), login(at(-10), seq=3, amount=300)]
    assert _E("f.cust_amt_60m", transfer(at(0), seq=4), h) == 800


def test_rt_cust_amt_60m_other_types_excluded():
    """RT f.cust_amt_60m | RL: over TRANSFER or LOGIN only"""
    h = [cashout(at(-5), amount=4000), bill(at(-4), amount=3000, seq=2), card(at(-3), amount=2000, seq=3)]
    assert _E("f.cust_amt_60m", transfer(at(0), seq=4), h) == 0


def test_rt_cust_amt_60m_window_in_exactly_60():
    """RT f.cust_amt_60m | RL: window ts in [t-W, t] (both ends included)"""
    assert _E("f.cust_amt_60m", transfer(at(0), seq=2), [transfer(at(-60), amount=1234)]) == 1234


def test_rt_cust_amt_60m_window_out_60_plus_1s():
    """RT f.cust_amt_60m | RL: window ts in [t-W, t]"""
    assert _E("f.cust_amt_60m", transfer(at(0), seq=2), [transfer(at(-60, -1), amount=1234)]) == 0


def test_rt_cust_amt_60m_past_at_t_counts():
    """RT f.cust_amt_60m | RL: ts in [t-W, t] (both ends included)"""
    assert _E("f.cust_amt_60m", transfer(at(0), seq=2), [transfer(at(0), amount=777)]) == 777


def test_rt_cust_amt_60m_key_is_customer_across_accounts():
    """RT f.cust_amt_60m | RL: key customer.id"""
    h = [transfer(at(-5), amount=600, account_id="A-2")]
    assert _E("f.cust_amt_60m", transfer(at(0), seq=2), h) == 600


def test_rt_cust_amt_60m_other_customer_ignored():
    """RT f.cust_amt_60m | RL: key customer.id"""
    h = [transfer(at(-5), amount=600, customer=other_customer())]
    assert _E("f.cust_amt_60m", transfer(at(0), seq=2), h) == 0


def test_rt_cust_amt_60m_current_without_customer_id_missing():
    """RT f.cust_amt_60m | RL: if the current event has no value for the key the feature is missing"""
    cur = transfer(at(0), seq=2, customer=_E_NOCUST)
    assert _E("f.cust_amt_60m", cur, [transfer(at(-5), amount=600)]) is MISSING


def test_rt_cust_amt_60m_past_without_customer_id_ignored():
    """RT f.cust_amt_60m | RL: a past event counts only if same key value"""
    h = [transfer(at(-5), amount=600, customer=_E_NOCUST)]
    assert _E("f.cust_amt_60m", transfer(at(0), seq=2), h) == 0


def test_rt_cust_amt_60m_current_login_counts_past_transfers():
    """RT f.cust_amt_60m | RL: key customer.id (current event may be any type)"""
    assert _E("f.cust_amt_60m", login(at(0), seq=2), [transfer(at(-5), amount=600)]) == 600


# ===== f.last_memo =====
def test_rt_last_memo_empty_missing():
    """RT f.last_memo | RL: missing if none"""
    assert _E("f.last_memo", transfer(at(0))) is MISSING


def test_rt_last_memo_returns_memo():
    """RT f.last_memo | RL: event.memo of the latest earlier TRANSFER"""
    assert _E("f.last_memo", transfer(at(0), seq=2), [transfer(at(-5), memo="Cash")]) == "Cash"


def test_rt_last_memo_latest_wins():
    """RT f.last_memo | RL: event.memo of the latest earlier TRANSFER"""
    h = [transfer(at(-9), memo="old"), transfer(at(-2), memo="new", seq=2)]
    assert _E("f.last_memo", transfer(at(0), seq=3), h) == "new"


def test_rt_last_memo_latest_without_memo_is_missing_not_older():
    """RT f.last_memo | RL: missing if none or that event has no memo"""
    h = [transfer(at(-9), memo="old"), transfer(at(-2), seq=2)]
    assert _E("f.last_memo", transfer(at(0), seq=3), h) is MISSING


def test_rt_last_memo_latest_null_memo_is_missing():
    """RT f.last_memo | RL: that event has no memo (null counts as missing)"""
    h = [transfer(at(-9), memo="old"), transfer(at(-2), memo=None, seq=2)]
    assert _E("f.last_memo", transfer(at(0), seq=3), h) is MISSING


def test_rt_last_memo_no_window():
    """RT f.last_memo | RL: no window"""
    assert _E("f.last_memo", transfer(at(0), seq=2), [transfer(at(-60 * 5), memo="Cash")]) == "Cash"


def test_rt_last_memo_current_not_counted():
    """RT f.last_memo | RL: latest EARLIER TRANSFER (current event excluded)"""
    assert _E("f.last_memo", transfer(at(0), memo="now")) is MISSING


def test_rt_last_memo_cashout_memo_ignored():
    """RT f.last_memo | RL: latest earlier TRANSFER (an MFS cash-out is not a transfer)"""
    h = [transfer(at(-9), memo="tr"), cashout(at(-2), seq=2, memo="co")]
    assert _E("f.last_memo", transfer(at(0), seq=3), h) == "tr"


def test_rt_last_memo_only_cashout_missing():
    """RT f.last_memo | RL: missing if none (no earlier TRANSFER)"""
    assert _E("f.last_memo", transfer(at(0), seq=2), [cashout(at(-2), memo="co")]) is MISSING


def test_rt_last_memo_wrong_account():
    """RT f.last_memo | RL: key account_id"""
    h = [transfer(at(-5), memo="Cash", account_id="A-2")]
    assert _E("f.last_memo", transfer(at(0), seq=2), h) is MISSING


def test_rt_last_memo_current_without_account_missing():
    """RT f.last_memo | RL: if the current event has no value for the key the feature is missing"""
    cur = _E_noacct(transfer(at(0), seq=2))
    assert _E("f.last_memo", cur, [transfer(at(-5), memo="Cash")]) is MISSING


def test_rt_last_memo_same_ts_later_history_wins():
    """RT f.last_memo | RL: latest event (ties by ts broken by history order)"""
    h = [transfer(at(-5), memo="first"), transfer(at(-5), memo="second", seq=2)]
    assert _E("f.last_memo", transfer(at(0), seq=3), h) == "second"


def test_rt_last_memo_works_from_other_current_type():
    """RT f.last_memo | RL: key account_id of the current event (any type)"""
    assert _E("f.last_memo", bill(at(0), seq=2), [transfer(at(-5), memo="Cash")]) == "Cash"


# ===== f.last_out_memo =====
def test_rt_last_out_memo_empty_missing():
    """RT f.last_out_memo | RL: missing if none"""
    assert _E("f.last_out_memo", transfer(at(0))) is MISSING


def test_rt_last_out_memo_transfer():
    """RT f.last_out_memo | RL: event.memo of the latest earlier TRANSFER or MFS_CASHOUT"""
    assert _E("f.last_out_memo", transfer(at(0), seq=2), [transfer(at(-5), memo="T")]) == "T"


def test_rt_last_out_memo_cashout():
    """RT f.last_out_memo | RL: event.memo of the latest earlier TRANSFER or MFS_CASHOUT"""
    assert _E("f.last_out_memo", transfer(at(0), seq=2), [cashout(at(-5), memo="C")]) == "C"


def test_rt_last_out_memo_latest_of_both_cashout_newer():
    """RT f.last_out_memo | RL: the latest earlier TRANSFER or MFS_CASHOUT"""
    h = [transfer(at(-9), memo="T"), cashout(at(-2), memo="C", seq=2)]
    assert _E("f.last_out_memo", transfer(at(0), seq=3), h) == "C"


def test_rt_last_out_memo_latest_of_both_transfer_newer():
    """RT f.last_out_memo | RL: the latest earlier TRANSFER or MFS_CASHOUT"""
    h = [cashout(at(-9), memo="C"), transfer(at(-2), memo="T", seq=2)]
    assert _E("f.last_out_memo", transfer(at(0), seq=3), h) == "T"


def test_rt_last_out_memo_latest_without_memo_is_missing_not_older():
    """RT f.last_out_memo | RL: missing if none or no memo"""
    h = [transfer(at(-9), memo="T"), cashout(at(-2), seq=2)]
    assert _E("f.last_out_memo", transfer(at(0), seq=3), h) is MISSING


def test_rt_last_out_memo_latest_null_memo_is_missing():
    """RT f.last_out_memo | RL: no memo (null counts as missing)"""
    h = [cashout(at(-9), memo="C"), transfer(at(-2), memo=None, seq=2)]
    assert _E("f.last_out_memo", transfer(at(0), seq=3), h) is MISSING


def test_rt_last_out_memo_other_types_ignored():
    """RT f.last_out_memo | RL: only TRANSFER or MFS_CASHOUT (bill/card with memo do not count)"""
    h = [transfer(at(-9), memo="T"), bill(at(-3), seq=2, memo="B"), card(at(-2), seq=3, memo="K")]
    assert _E("f.last_out_memo", transfer(at(0), seq=4), h) == "T"


def test_rt_last_out_memo_only_other_types_missing():
    """RT f.last_out_memo | RL: missing if none"""
    assert _E("f.last_out_memo", transfer(at(0), seq=2), [bill(at(-3), memo="B")]) is MISSING


def test_rt_last_out_memo_no_window():
    """RT f.last_out_memo | RL: no window"""
    assert _E("f.last_out_memo", transfer(at(0), seq=2), [cashout(at(-60 * 5), memo="C")]) == "C"


def test_rt_last_out_memo_current_not_counted():
    """RT f.last_out_memo | RL: latest EARLIER event (current excluded)"""
    assert _E("f.last_out_memo", cashout(at(0), memo="now")) is MISSING


def test_rt_last_out_memo_wrong_account():
    """RT f.last_out_memo | RL: key account_id"""
    h = [cashout(at(-5), memo="C", account_id="A-2")]
    assert _E("f.last_out_memo", transfer(at(0), seq=2), h) is MISSING


def test_rt_last_out_memo_current_without_account_missing():
    """RT f.last_out_memo | RL: if the current event has no value for the key the feature is missing"""
    cur = _E_noacct(transfer(at(0), seq=2))
    assert _E("f.last_out_memo", cur, [cashout(at(-5), memo="C")]) is MISSING


def test_rt_last_out_memo_same_ts_later_history_wins():
    """RT f.last_out_memo | RL: latest event (ties by ts broken by history order)"""
    h = [transfer(at(-5), memo="first"), cashout(at(-5), memo="second", seq=2)]
    assert _E("f.last_out_memo", transfer(at(0), seq=3), h) == "second"


# ======================= part F: never raises =======================
_ALL_FACTS = (
    ["event.type", "event.amount", "event.customer.segment", "event.counterparty.first_seen", "event.memo",
     "event.", "event", "event..x", "", "undefined.risk", "f.nope", "f.out_count_7m", "f.failed_logins_5m", "f.out_sum_10m",
     "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg", "counterparty.is_new",
     "counterparty.first_seen_days", "counterparty.confirmed_fraud", "counterparty.mins_since_beneficiary_add",
     "f.agents_90m", "f.bills_20m", "f.card_30m", "f.card_cnt_5m", "f.card_count_10m", "f.card_max_120m",
     "f.card_max_30m", "f.card_txn_15m", "f.cash_count_60m", "f.cash_max_45m", "f.cashouts_10m", "f.cp_senders_30m",
     "f.cust_amt_60m", "f.dev_big_60m", "f.dev_fail_30m", "f.dev_people_60m", "f.devices_60m", "f.failed_25m",
     "f.last_memo", "f.last_out_memo", "f.last_reset_method", "f.mins_since_device_change", "f.mins_since_fail",
     "f.mins_since_login", "f.mins_since_out", "f.mins_since_reset", "f.mins_since_sim_swap", "f.new_device",
     "f.out_cnt_60m", "f.out_new_sum_90m", "f.out_sum_30m_inc", "f.payers_60m", "f.senders_15m",
     "f.senders_to_cp_60m", "f.small_card_10m", "f.tr_max_60m"]
    + [f"f.failed_logins_{n}m" for n in (20, 30, 45, 60)]
    + [f"f.out_count_{n}m" for n in (10, 15, 20, 25, 30)]
    + [f"f.out_sum_{n}m" for n in (15, 30, 60, 90)]
)
_EVENT_TYPES = ["ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN", "MFS_CASHOUT",
                "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT", "SESSION_END", "SESSION_START",
                "SIM_SWAP", "TRANSFER", "NOT_A_TYPE"]


def _bare(t):
    return {"session_id": "S-RT", "seq": 9, "type": t, "ts": at(0), "received_at": at(0)}


def _full(t):
    return ev(t, at(0), account_id="A-1", amount=500, device_id="D-1", card_id="K-1", agent_id="AG-1", geo="Dhaka",
              success=False, method="SMS_OTP", old_device_id="D-0", new_device_id="D-1", memo="m",
              counterparty={"account_id": "X-1", "bank": "B", "name": "N", "first_seen": "2026-12-01"},
              beneficiary={"account_id": "X-1", "bank": "B", "name": "N"},
              merchant={"id": "M", "category": "G", "country": "BD"}, entry_mode="POS", biller_category="E",
              source="S", source_country="BD", ref_seq=1, verdict="FRAUD", rail="NPSB")


_JUNK_HISTORY = [None, 5, "x", [], {}, {"type": "TRANSFER"}, {"type": "LOGIN", "ts": "garbage"},
                 {"type": "TRANSFER", "ts": at(-1), "account_id": ["A-1"], "amount": "12", "customer": "C-1"},
                 {"type": "CARD_TXN", "ts": 12345, "card_id": {}, "amount": None, "customer": {"id": None}},
                 {"type": "LOGIN", "ts": at(-2), "customer": {"id": "C-1"}, "success": "false", "device_id": 5}]


@pytest.mark.parametrize("etype", _EVENT_TYPES)
@pytest.mark.parametrize("make", [_bare, _full])
def test_rt_never_raises_empty_history(etype, make):
    """RT all keywords | RL §1.4: 'nothing ever raises an error'"""
    s = sess()
    for name in _ALL_FACTS:
        get_fact(name, make(etype), s)  # must not raise


@pytest.mark.parametrize("etype", _EVENT_TYPES)
@pytest.mark.parametrize("make", [_bare, _full])
def test_rt_never_raises_junk_history(etype, make):
    """RT all keywords | history with junk entries must not crash feature evaluation"""
    s = sess(history=_JUNK_HISTORY, beneficiary_adds=_JUNK_HISTORY)
    for name in _ALL_FACTS:
        get_fact(name, make(etype), s)


@pytest.mark.parametrize("bad_event", [None, 5, "x", [], {}, {"type": None}, {"ts": None}, {"type": "TRANSFER", "ts": "bad"},
                                       {"type": "TRANSFER", "ts": "2026-12-10T23:00:00"}])
def test_rt_never_raises_junk_event(bad_event):
    """RT all keywords | junk events (missing/naive/garbage ts) must not crash"""
    s = sess(history=[transfer(at(-1))])
    for name in _ALL_FACTS:
        get_fact(name, bad_event, s)


def test_rt_empty_history_counts_are_zero_not_missing_when_key_present():
    """RT counts | RL §2: '0 if none' (key present, nothing counts)"""
    s = sess()
    cur = _full("TRANSFER")
    for name in ["f.out_cnt_60m", "f.out_count_10m", "f.out_sum_60m", "f.bills_20m", "f.cashouts_10m", "f.card_30m",
                 "f.failed_25m", "f.failed_logins_45m", "f.devices_60m", "f.dev_fail_30m", "f.dev_people_60m",
                 "f.dev_big_60m", "f.cust_amt_60m", "f.cash_count_60m", "f.payers_60m", "f.out_new_sum_90m"]:
        assert get_fact(name, cur, s) == 0, name
