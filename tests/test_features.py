import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.features import get_fact
from app.models import DHAKA, MISSING, MONEY_OUT
from app.session import Session

BASE_TS = datetime(2026, 12, 10, 23, 20, 0, tzinfo=DHAKA)


def fmt_ts(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def ts_ago(minutes: int = 0, seconds: int = 0) -> str:
    return fmt_ts(BASE_TS - timedelta(minutes=minutes, seconds=seconds))


def make_session(
    *,
    history: list[dict] | None = None,
    balances: dict[str, int] | None = None,
    confirmed_fraud: set[str] | None = None,
) -> Session:
    return Session(
        session_id="S-TEST",
        config={},
        balances=dict(balances or {"A-1": 100_000, "A-2": 50_000}),
        history=list(history or []),
        confirmed_fraud=set(confirmed_fraud or set()),
    )


def make_customer(
    cid: Any = "C-1",
    *,
    avg_monthly_out: Any = 20_000,
    home_geo: Any = "Dhaka",
) -> dict:
    return {
        "id": cid,
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 365,
        "last_active_days": 2,
        "avg_monthly_out": avg_monthly_out,
        "home_geo": home_geo,
    }


def make_event(
    ev_type: str = "TRANSFER",
    *,
    ts: str | None = None,
    account_id: Any = "A-1",
    customer_id: Any = "C-1",
    amount: Any = 12_000,
    card_id: Any = "CARD-1",
    device_id: Any = "DEV-1",
    agent_id: Any = "AG-1",
    cp_account_id: Any = "X-9",
    first_seen: Any = None,
    geo: Any = "Dhaka",
    home_geo: Any = "Dhaka",
    avg_monthly_out: Any = 20_000,
    memo: Any = "gift",
    success: Any = False,
    method: Any = "SMS_OTP",
    new_device_id: Any = "DEV-NEW",
    old_device_id: Any = "DEV-OLD",
    beneficiary_account_id: Any = "X-9",
    extra: dict | None = None,
) -> dict:
    ev: dict[str, Any] = {
        "session_id": "S-TEST",
        "seq": 10,
        "type": ev_type,
        "ts": ts if ts is not None else fmt_ts(BASE_TS),
        "received_at": fmt_ts(BASE_TS + timedelta(minutes=99)),  # must never be used for windows
    }
    if ev_type not in {"SESSION_START", "SESSION_END", "RULES_UPDATE", "ANALYST_VERDICT"}:
        ev["customer"] = make_customer(customer_id, avg_monthly_out=avg_monthly_out, home_geo=home_geo)

    if ev_type == "TRANSFER":
        ev.update({
            "account_id": account_id,
            "amount": amount,
            "rail": "NPSB",
            "device_id": device_id,
            "geo": geo,
            "counterparty": {
                "account_id": cp_account_id,
                "bank": "Eastern Bank",
                "name": "Payee",
                "first_seen": first_seen,
            },
            "memo": memo,
        })
    elif ev_type == "MFS_CASHOUT":
        ev.update({
            "account_id": account_id,
            "amount": amount,
            "agent_id": agent_id,
            "geo": geo,
            "memo": memo,
        })
    elif ev_type == "CARD_TXN":
        ev.update({
            "account_id": account_id,
            "amount": amount,
            "card_id": card_id,
            "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"},
            "entry_mode": "ONLINE",
        })
    elif ev_type == "BILL_PAY":
        ev.update({
            "account_id": account_id,
            "amount": amount,
            "biller_category": "ELECTRICITY",
        })
    elif ev_type == "SALARY_CREDIT":
        ev.update({
            "account_id": account_id,
            "amount": amount,
            "source": "ACME Corp",
        })
    elif ev_type == "REMITTANCE_IN":
        ev.update({
            "account_id": account_id,
            "amount": amount,
            "source_country": "AE",
        })
    elif ev_type == "LOGIN":
        ev.update({
            "device_id": device_id,
            "geo": geo,
            "success": success,
        })
    elif ev_type == "SIM_SWAP":
        pass
    elif ev_type == "DEVICE_CHANGE":
        ev.update({
            "old_device_id": old_device_id,
            "new_device_id": new_device_id,
        })
    elif ev_type == "PASSWORD_RESET":
        ev.update({
            "device_id": device_id,
            "method": method,
        })
    elif ev_type == "BENEFICIARY_ADD":
        ev.update({
            "beneficiary": {
                "account_id": beneficiary_account_id,
                "bank": "City Bank",
                "name": "Ben",
            },
        })
    elif ev_type == "ANALYST_VERDICT":
        ev.update({
            "ref_seq": 1,
            "verdict": "FRAUD",
        })

    if extra:
        ev.update(extra)
    return ev


# ==============================================================================
# 1. event.<dotted.path> and general safety / never-raise tests
# ==============================================================================


class TestEventDottedPaths:
    def test_top_level_and_nested_fields(self):
        s = make_session()
        ev = make_event(
            "CARD_TXN",
            amount=4500,
            card_id="C-99",
            extra={"merchant": {"id": "M-7", "category": "FUEL", "country": "SG"}},
        )
        assert get_fact("event.type", ev, s) == "CARD_TXN"
        assert get_fact("event.amount", ev, s) == 4500
        assert get_fact("event.card_id", ev, s) == "C-99"
        assert get_fact("event.customer.id", ev, s) == "C-1"
        assert get_fact("event.customer.segment", ev, s) == "SALARIED"
        assert get_fact("event.merchant.category", ev, s) == "FUEL"
        assert get_fact("event.merchant.country", ev, s) == "SG"

    def test_falsy_scalars_are_present_not_missing(self):
        s = make_session()
        ev = {
            "type": "LOGIN",
            "memo": "",
            "amount": 0,
            "success": False,
            "customer": {"avg_monthly_out": 0, "home_geo": ""},
        }
        assert get_fact("event.memo", ev, s) == ""
        val_amt = get_fact("event.amount", ev, s)
        assert val_amt == 0 and type(val_amt) is int
        val_succ = get_fact("event.success", ev, s)
        assert val_succ is False
        assert get_fact("event.customer.avg_monthly_out", ev, s) == 0
        assert get_fact("event.customer.home_geo", ev, s) == ""

    def test_missing_keys_and_none_return_missing(self):
        s = make_session()
        ev = make_event("TRANSFER", memo=None, first_seen=None)
        assert get_fact("event.memo", ev, s) is MISSING
        assert get_fact("event.counterparty.first_seen", ev, s) is MISSING
        assert get_fact("event.nonexistent", ev, s) is MISSING
        assert get_fact("event.customer.nonexistent", ev, s) is MISSING
        assert get_fact("event.amount.sub", ev, s) is MISSING  # scalar on the way

    def test_lists_and_dicts_cannot_be_addressed(self):
        s = make_session()
        ev = {
            "type": "SESSION_START",
            "tags": ["vip", "night"],
            "config": {"accounts": [{"account_id": "A-1", "balance": 5000}]},
            "customer": {"id": "C-1"},
        }
        assert get_fact("event.tags.0", ev, s) is MISSING
        assert get_fact("event.tags", ev, s) is MISSING
        assert get_fact("event.config.accounts.0.account_id", ev, s) is MISSING
        assert get_fact("event.config.accounts", ev, s) is MISSING
        assert get_fact("event.customer", ev, s) is MISSING

    @pytest.mark.parametrize(
        "bad_name",
        [
            "",
            "event",
            "event.",
            "event..type",
            "event.customer.",
            "unknown.fact",
            "txn.unknown",
            "counterparty.unknown",
            "undefined.risk_score",
            None,
            123,
        ],
    )
    def test_unknown_or_malformed_names_never_raise(self, bad_name):
        s = make_session()
        ev = make_event("TRANSFER")
        assert get_fact(bad_name, ev, s) is MISSING  # type: ignore[arg-type]

    def test_corrupted_event_or_session_never_raises(self):
        s = make_session()
        assert get_fact("event.amount", None, s) is MISSING  # type: ignore[arg-type]
        assert get_fact("account.balance", {"type": "TRANSFER"}, None) is MISSING  # type: ignore[arg-type]
        bad_session = Session(session_id="S-BAD", config={})
        bad_session.history = ["not-a-dict", None, 42]  # type: ignore[list-item]
        bad_session.balances = None  # type: ignore[assignment]
        ev = make_event("TRANSFER")
        assert get_fact("account.balance", ev, bad_session) is MISSING
        assert get_fact("counterparty.mins_since_beneficiary_add", ev, bad_session) is MISSING


# ==============================================================================
# 2. Built-in facts (RL §1.5 & §2)
# ==============================================================================


class TestBuiltinFacts:
    @pytest.mark.parametrize("ev_type", sorted(MONEY_OUT))
    def test_account_balance_money_out(self, ev_type):
        big_bal = 10_000_000_000_000  # > 32-bit
        s = make_session(balances={"A-1": big_bal, "A-ZERO": 0, "A-BOOL": True})  # type: ignore[dict-item]
        assert get_fact("account.balance", make_event(ev_type, account_id="A-1"), s) == big_bal
        assert get_fact("account.balance", make_event(ev_type, account_id="A-ZERO"), s) == 0
        assert get_fact("account.balance", make_event(ev_type, account_id="A-UNKNOWN"), s) is MISSING
        assert get_fact("account.balance", make_event(ev_type, account_id="A-BOOL"), s) is MISSING

    @pytest.mark.parametrize("ev_type", ["SALARY_CREDIT", "REMITTANCE_IN", "LOGIN", "SIM_SWAP", "BENEFICIARY_ADD"])
    def test_account_balance_non_money_out_is_missing(self, ev_type):
        s = make_session(balances={"A-1": 50_000})
        assert get_fact("account.balance", make_event(ev_type, account_id="A-1"), s) is MISSING

    @pytest.mark.parametrize("ev_type", sorted(MONEY_OUT))
    def test_txn_hour_dhaka_conversion_and_bounds(self, ev_type):
        s = make_session()
        # 2026-12-10T18:30:00Z == 2026-12-11T00:30:00+06:00 -> hour 0 in Dhaka
        ev_utc = make_event(ev_type, ts="2026-12-10T18:30:00+00:00")
        assert get_fact("txn.hour", ev_utc, s) == 0
        ev_dhaka = make_event(ev_type, ts="2026-12-10T23:59:59+06:00")
        assert get_fact("txn.hour", ev_dhaka, s) == 23
        # Naive or invalid ts -> MISSING
        assert get_fact("txn.hour", make_event(ev_type, ts="2026-12-10T23:00:00"), s) is MISSING
        assert get_fact("txn.hour", make_event(ev_type, ts="not-a-ts"), s) is MISSING

    @pytest.mark.parametrize("ev_type", ["SALARY_CREDIT", "REMITTANCE_IN", "LOGIN", "SIM_SWAP"])
    def test_txn_hour_non_money_out_is_missing(self, ev_type):
        s = make_session()
        assert get_fact("txn.hour", make_event(ev_type), s) is MISSING

    @pytest.mark.parametrize("ev_type", ["TRANSFER", "MFS_CASHOUT"])
    def test_txn_geo_is_home_on_geo_money_out(self, ev_type):
        s = make_session()
        assert get_fact("txn.geo_is_home", make_event(ev_type, geo="Rajshahi", home_geo="Rajshahi"), s) is True
        assert get_fact("txn.geo_is_home", make_event(ev_type, geo="rajshahi", home_geo="Rajshahi"), s) is False
        assert get_fact("txn.geo_is_home", make_event(ev_type, geo="Dhaka", home_geo="Rajshahi"), s) is False
        assert get_fact("txn.geo_is_home", make_event(ev_type, geo=None, home_geo="Rajshahi"), s) is MISSING
        assert get_fact("txn.geo_is_home", make_event(ev_type, geo="Rajshahi", home_geo=None), s) is MISSING

    @pytest.mark.parametrize("ev_type", ["CARD_TXN", "BILL_PAY", "LOGIN", "SALARY_CREDIT"])
    def test_txn_geo_is_home_missing_on_other_events_even_with_decoy_geo(self, ev_type):
        s = make_session()
        ev = make_event(ev_type, geo="Dhaka", home_geo="Dhaka", extra={"geo": "Dhaka"})
        assert get_fact("txn.geo_is_home", ev, s) is MISSING

    @pytest.mark.parametrize("ev_type", sorted(MONEY_OUT))
    def test_txn_amount_pct_of_monthly_avg(self, ev_type):
        s = make_session()
        # floor(100 * 100 / 300) = 33
        assert get_fact("txn.amount_pct_of_monthly_avg", make_event(ev_type, amount=100, avg_monthly_out=300), s) == 33
        # avg_monthly_out == 0 -> max(1, 0) = 1
        assert get_fact("txn.amount_pct_of_monthly_avg", make_event(ev_type, amount=500, avg_monthly_out=0), s) == 50_000
        # > 32-bit integer arithmetic
        assert (
            get_fact(
                "txn.amount_pct_of_monthly_avg",
                make_event(ev_type, amount=5_000_000_000, avg_monthly_out=2_500_000_000),
                s,
            )
            == 200
        )
        # bool is not int
        assert get_fact("txn.amount_pct_of_monthly_avg", make_event(ev_type, amount=True, avg_monthly_out=100), s) is MISSING
        assert get_fact("txn.amount_pct_of_monthly_avg", make_event(ev_type, amount=100, avg_monthly_out=False), s) is MISSING

    def test_txn_amount_pct_of_monthly_avg_non_money_out(self):
        s = make_session()
        assert get_fact("txn.amount_pct_of_monthly_avg", make_event("SALARY_CREDIT", amount=1000), s) is MISSING
        assert get_fact("txn.amount_pct_of_monthly_avg", make_event("REMITTANCE_IN", amount=1000), s) is MISSING

    def test_counterparty_is_new(self):
        s = make_session()
        res_true = get_fact("counterparty.is_new", make_event("TRANSFER", first_seen=None), s)
        assert res_true is True
        res_false = get_fact("counterparty.is_new", make_event("TRANSFER", first_seen="2026-12-01"), s)
        assert res_false is False
        # Missing counterparty or missing first_seen key
        ev_no_fs = make_event("TRANSFER")
        del ev_no_fs["counterparty"]["first_seen"]
        assert get_fact("counterparty.is_new", ev_no_fs, s) is MISSING
        # Non-transfer
        for ev_type in ("MFS_CASHOUT", "CARD_TXN", "BILL_PAY", "LOGIN", "BENEFICIARY_ADD"):
            assert get_fact("counterparty.is_new", make_event(ev_type), s) is MISSING

    def test_counterparty_first_seen_days_dhaka_calendar(self):
        s = make_session()
        # 2026-12-10T18:15:00+00:00 is 2026-12-11T00:15:00+06:00 (Dec 11 in Dhaka!)
        ev = make_event("TRANSFER", ts="2026-12-10T18:15:00+00:00", first_seen="2026-12-10")
        assert get_fact("counterparty.first_seen_days", ev, s) == 1
        # Same Dhaka date -> 0
        ev_same = make_event("TRANSFER", ts="2026-12-11T00:00:00+06:00", first_seen="2026-12-11")
        assert get_fact("counterparty.first_seen_days", ev_same, s) == 0
        # null first_seen -> MISSING
        assert get_fact("counterparty.first_seen_days", make_event("TRANSFER", first_seen=None), s) is MISSING
        # invalid date -> MISSING
        assert get_fact("counterparty.first_seen_days", make_event("TRANSFER", first_seen="not-a-date"), s) is MISSING
        # non-TRANSFER -> MISSING
        assert get_fact("counterparty.first_seen_days", make_event("MFS_CASHOUT"), s) is MISSING

    def test_counterparty_confirmed_fraud(self):
        s = make_session(confirmed_fraud={"X-FRAUD"})
        assert get_fact("counterparty.confirmed_fraud", make_event("TRANSFER", cp_account_id="X-FRAUD"), s) is True
        assert get_fact("counterparty.confirmed_fraud", make_event("TRANSFER", cp_account_id="X-CLEAN"), s) is False
        assert get_fact("counterparty.confirmed_fraud", make_event("TRANSFER", cp_account_id=None), s) is MISSING
        assert get_fact("counterparty.confirmed_fraud", make_event("CARD_TXN"), s) is MISSING

    def test_counterparty_mins_since_beneficiary_add(self):
        history = [
            # Earlier add for same customer + same payee (30 mins ago)
            make_event("BENEFICIARY_ADD", ts=ts_ago(30, 0), customer_id="C-1", beneficiary_account_id="X-9"),
            # Latest add for same customer + same payee (14 mins 59 secs ago -> floor = 14)
            make_event("BENEFICIARY_ADD", ts=ts_ago(14, 59), customer_id="C-1", beneficiary_account_id="X-9"),
            # Newer add for DIFFERENT customer -> ignored
            make_event("BENEFICIARY_ADD", ts=ts_ago(2, 0), customer_id="C-2", beneficiary_account_id="X-9"),
            # Newer add for DIFFERENT beneficiary -> ignored
            make_event("BENEFICIARY_ADD", ts=ts_ago(1, 0), customer_id="C-1", beneficiary_account_id="X-OTHER"),
        ]
        s = make_session(history=history)
        ev = make_event("TRANSFER", customer_id="C-1", cp_account_id="X-9")
        assert get_fact("counterparty.mins_since_beneficiary_add", ev, s) == 14

        # Never added -> MISSING
        ev_unseen = make_event("TRANSFER", customer_id="C-1", cp_account_id="X-NEVER")
        assert get_fact("counterparty.mins_since_beneficiary_add", ev_unseen, s) is MISSING

        # Non-TRANSFER -> MISSING
        assert get_fact("counterparty.mins_since_beneficiary_add", make_event("MFS_CASHOUT"), s) is MISSING
