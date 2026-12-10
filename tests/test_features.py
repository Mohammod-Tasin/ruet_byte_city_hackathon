import json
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
            "f.unknown_10m",
            "f.out_count_5m",
            "f.out_count_60m",
            "f.out_sum_10m",
            "f.out_sum_45m",
            "f.failed_logins_15m",
            "f.failed_logins_25m",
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
        assert get_fact("f.out_count_10m", ev, bad_session) == 0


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


# ==============================================================================
# 3. Exhaustive matrix over EVERY ONE of the 49 f.* features in RL §2
# ==============================================================================


def _build_feature_matrix() -> list[tuple]:
    rows = []

    def add(
        kw: str,
        win: int | None,
        inc: bool,
        empty_val: Any,
        cur_ev: dict,
        hist_match_fn,
        hist_wrong_key_fn,
        no_key_ev: dict,
        one_hist_expected: Any,
        with_cur_expected: Any,
    ):
        rows.append((
            kw,
            win,
            inc,
            empty_val,
            cur_ev,
            hist_match_fn,
            hist_wrong_key_fn,
            no_key_ev,
            one_hist_expected,
            with_cur_expected,
        ))

    # 1. f.agents_90m (distinct agent_id, MFS_CASHOUT, key=account_id, W=90, inc=True)
    add(
        "f.agents_90m", 90, True, 0,
        make_event("MFS_CASHOUT", account_id="A-1", agent_id="AG-CUR"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-1", agent_id="AG-PAST"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-2", agent_id="AG-OTHER"),
        make_event("LOGIN"),
        1,
        2,
    )

    # 2. f.bills_20m
    add(
        "f.bills_20m", 20, False, 0,
        make_event("BILL_PAY", account_id="A-1"),
        lambda ts: make_event("BILL_PAY", ts=ts, account_id="A-1"),
        lambda ts: make_event("BILL_PAY", ts=ts, account_id="A-2"),
        make_event("LOGIN"),
        1, 1,
    )

    # 3-5, 8. Card counts: f.card_30m, f.card_cnt_5m, f.card_count_10m, f.card_txn_15m
    for kw, win in [("f.card_30m", 30), ("f.card_cnt_5m", 5), ("f.card_count_10m", 10), ("f.card_txn_15m", 15)]:
        add(
            kw, win, False, 0,
            make_event("CARD_TXN", card_id="CARD-1"),
            lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-1"),
            lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-2"),
            make_event("TRANSFER"),
            1, 1,
        )

    # 6. f.card_max_120m (inc=True, MISSING if none)
    add(
        "f.card_max_120m", 120, True, MISSING,
        make_event("CARD_TXN", card_id="CARD-1", amount=9000),
        lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-1", amount=4000),
        lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-2", amount=99000),
        make_event("TRANSFER"),
        4000,
        9000,
    )

    # 7. f.card_max_30m (inc=False, MISSING if none)
    add(
        "f.card_max_30m", 30, False, MISSING,
        make_event("CARD_TXN", card_id="CARD-1", amount=9000),
        lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-1", amount=4000),
        lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-2", amount=99000),
        make_event("TRANSFER"),
        4000, 4000,
    )

    # 9. f.cash_count_60m (key=customer.id)
    add(
        "f.cash_count_60m", 60, False, 0,
        make_event("MFS_CASHOUT", customer_id="C-1"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, customer_id="C-1"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, customer_id="C-2"),
        make_event("SESSION_END"),
        1, 1,
    )

    # 10. f.cash_max_45m (key=account_id, inc=False, MISSING if none)
    add(
        "f.cash_max_45m", 45, False, MISSING,
        make_event("MFS_CASHOUT", account_id="A-1", amount=8000),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-1", amount=3500),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-2", amount=50000),
        make_event("LOGIN"),
        3500, 3500,
    )

    # 11. f.cashouts_10m (key=account_id)
    add(
        "f.cashouts_10m", 10, False, 0,
        make_event("MFS_CASHOUT", account_id="A-1"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-1"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-2"),
        make_event("LOGIN"),
        1, 1,
    )

    # 12. f.cp_senders_30m (TRANSFER, key=counterparty.account_id, distinct account_id, inc=True)
    add(
        "f.cp_senders_30m", 30, True, 0,
        make_event("TRANSFER", account_id="A-CUR", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-PAST", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-OTHER", cp_account_id="X-OTHER"),
        make_event("CARD_TXN"),
        1,
        2,
    )

    # 13. f.cust_amt_60m (TRANSFER | LOGIN, key=customer.id, sum amount, inc=False)
    add(
        "f.cust_amt_60m", 60, False, 0,
        make_event("TRANSFER", customer_id="C-1", amount=7000),
        lambda ts: make_event("TRANSFER", ts=ts, customer_id="C-1", amount=2500),
        lambda ts: make_event("TRANSFER", ts=ts, customer_id="C-2", amount=9000),
        make_event("SESSION_END"),
        2500, 2500,
    )

    # 14. f.dev_big_60m (TRANSFER | MFS_CASHOUT, key=device_id, amount >= 10000, inc=False)
    add(
        "f.dev_big_60m", 60, False, 0,
        make_event("TRANSFER", device_id="DEV-1", amount=25000),
        lambda ts: make_event("TRANSFER", ts=ts, device_id="DEV-1", amount=10000),
        lambda ts: make_event("TRANSFER", ts=ts, device_id="DEV-2", amount=20000),
        make_event("BILL_PAY"),
        1, 1,
    )

    # 15. f.dev_fail_30m (LOGIN, key=device_id, success is False, inc=False)
    add(
        "f.dev_fail_30m", 30, False, 0,
        make_event("LOGIN", device_id="DEV-1", success=False),
        lambda ts: make_event("LOGIN", ts=ts, device_id="DEV-1", success=False),
        lambda ts: make_event("LOGIN", ts=ts, device_id="DEV-2", success=False),
        make_event("BILL_PAY"),
        1, 1,
    )

    # 16. f.dev_people_60m (LOGIN | TRANSFER, key=device_id, distinct customer.id, inc=False)
    add(
        "f.dev_people_60m", 60, False, 0,
        make_event("TRANSFER", device_id="DEV-1", customer_id="C-CUR"),
        lambda ts: make_event("LOGIN", ts=ts, device_id="DEV-1", customer_id="C-PAST"),
        lambda ts: make_event("LOGIN", ts=ts, device_id="DEV-2", customer_id="C-OTHER"),
        make_event("BILL_PAY"),
        1, 1,
    )

    # 17. f.devices_60m (LOGIN, key=customer.id, distinct device_id, inc=False)
    add(
        "f.devices_60m", 60, False, 0,
        make_event("LOGIN", customer_id="C-1", device_id="DEV-CUR"),
        lambda ts: make_event("LOGIN", ts=ts, customer_id="C-1", device_id="DEV-PAST"),
        lambda ts: make_event("LOGIN", ts=ts, customer_id="C-2", device_id="DEV-OTHER"),
        make_event("SESSION_END"),
        1, 1,
    )

    # 18 & 19. f.failed_25m and f.failed_logins_{20,30,45,60}m
    for kw, win in [
        ("f.failed_25m", 25),
        ("f.failed_logins_20m", 20),
        ("f.failed_logins_30m", 30),
        ("f.failed_logins_45m", 45),
        ("f.failed_logins_60m", 60),
    ]:
        add(
            kw, win, False, 0,
            make_event("LOGIN", customer_id="C-1", success=False),
            lambda ts: make_event("LOGIN", ts=ts, customer_id="C-1", success=False),
            lambda ts: make_event("LOGIN", ts=ts, customer_id="C-2", success=False),
            make_event("SESSION_END"),
            1, 1,
        )

    # 20. f.last_memo
    add(
        "f.last_memo", None, False, MISSING,
        make_event("TRANSFER", account_id="A-1", memo="cur-memo"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-1", memo="past-memo"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-2", memo="other-memo"),
        make_event("LOGIN"),
        "past-memo", "past-memo",
    )

    # 21. f.last_out_memo
    add(
        "f.last_out_memo", None, False, MISSING,
        make_event("MFS_CASHOUT", account_id="A-1", memo="cur-memo"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-1", memo="cash-memo"),
        lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-2", memo="other-memo"),
        make_event("LOGIN"),
        "cash-memo", "cash-memo",
    )

    # 22. f.last_reset_method
    add(
        "f.last_reset_method", None, False, MISSING,
        make_event("PASSWORD_RESET", customer_id="C-1", method="CALL_CENTER"),
        lambda ts: make_event("PASSWORD_RESET", ts=ts, customer_id="C-1", method="SMS_OTP"),
        lambda ts: make_event("PASSWORD_RESET", ts=ts, customer_id="C-2", method="APP"),
        make_event("SESSION_END"),
        "SMS_OTP", "SMS_OTP",
    )

    # 23-28. f.mins_since_*
    add(
        "f.mins_since_device_change", None, False, MISSING,
        make_event("DEVICE_CHANGE", customer_id="C-1"),
        lambda ts: make_event("DEVICE_CHANGE", ts=ts, customer_id="C-1"),
        lambda ts: make_event("DEVICE_CHANGE", ts=ts, customer_id="C-2"),
        make_event("SESSION_END"),
        7, 7,
    )
    add(
        "f.mins_since_fail", None, False, MISSING,
        make_event("LOGIN", customer_id="C-1", success=False),
        lambda ts: make_event("LOGIN", ts=ts, customer_id="C-1", success=False),
        lambda ts: make_event("LOGIN", ts=ts, customer_id="C-2", success=False),
        make_event("SESSION_END"),
        7, 7,
    )
    add(
        "f.mins_since_login", None, False, MISSING,
        make_event("LOGIN", customer_id="C-1", success=True),
        lambda ts: make_event("LOGIN", ts=ts, customer_id="C-1", success=True),
        lambda ts: make_event("LOGIN", ts=ts, customer_id="C-2", success=True),
        make_event("SESSION_END"),
        7, 7,
    )
    add(
        "f.mins_since_out", None, False, MISSING,
        make_event("TRANSFER", account_id="A-1"),
        lambda ts: make_event("BILL_PAY", ts=ts, account_id="A-1"),
        lambda ts: make_event("BILL_PAY", ts=ts, account_id="A-2"),
        make_event("LOGIN"),
        7, 7,
    )
    add(
        "f.mins_since_reset", None, False, MISSING,
        make_event("PASSWORD_RESET", customer_id="C-1"),
        lambda ts: make_event("PASSWORD_RESET", ts=ts, customer_id="C-1"),
        lambda ts: make_event("PASSWORD_RESET", ts=ts, customer_id="C-2"),
        make_event("SESSION_END"),
        7, 7,
    )
    add(
        "f.mins_since_sim_swap", None, False, MISSING,
        make_event("SIM_SWAP", customer_id="C-1"),
        lambda ts: make_event("SIM_SWAP", ts=ts, customer_id="C-1"),
        lambda ts: make_event("SIM_SWAP", ts=ts, customer_id="C-2"),
        make_event("SESSION_END"),
        7, 7,
    )

    # 29. f.new_device
    add(
        "f.new_device", None, False, MISSING,
        make_event("DEVICE_CHANGE", customer_id="C-1", new_device_id="DEV-CUR"),
        lambda ts: make_event("DEVICE_CHANGE", ts=ts, customer_id="C-1", new_device_id="DEV-PAST"),
        lambda ts: make_event("DEVICE_CHANGE", ts=ts, customer_id="C-2", new_device_id="DEV-OTHER"),
        make_event("SESSION_END"),
        "DEV-PAST", "DEV-PAST",
    )

    # 30 & 31. f.out_cnt_60m and f.out_count_{10,15,20,25,30}m
    for kw, win in [
        ("f.out_cnt_60m", 60),
        ("f.out_count_10m", 10),
        ("f.out_count_15m", 15),
        ("f.out_count_20m", 20),
        ("f.out_count_25m", 25),
        ("f.out_count_30m", 30),
    ]:
        add(
            kw, win, False, 0,
            make_event("TRANSFER", account_id="A-1"),
            lambda ts: make_event("CARD_TXN", ts=ts, account_id="A-1"),
            lambda ts: make_event("CARD_TXN", ts=ts, account_id="A-2"),
            make_event("LOGIN"),
            1, 1,
        )

    # 32. f.out_new_sum_90m
    add(
        "f.out_new_sum_90m", 90, False, 0,
        make_event("TRANSFER", account_id="A-1", amount=5000, first_seen=None),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-1", amount=3200, first_seen=None),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-2", amount=9900, first_seen=None),
        make_event("LOGIN"),
        3200, 3200,
    )

    # 33. f.out_sum_30m_inc (inc=True)
    add(
        "f.out_sum_30m_inc", 30, True, 0,
        make_event("TRANSFER", account_id="A-1", amount=5000),
        lambda ts: make_event("BILL_PAY", ts=ts, account_id="A-1", amount=2000),
        lambda ts: make_event("BILL_PAY", ts=ts, account_id="A-2", amount=9000),
        make_event("LOGIN"),
        2000,
        7000,
    )

    # 34. f.out_sum_{15,30,60,90}m
    for kw, win in [
        ("f.out_sum_15m", 15),
        ("f.out_sum_30m", 30),
        ("f.out_sum_60m", 60),
        ("f.out_sum_90m", 90),
    ]:
        add(
            kw, win, False, 0,
            make_event("TRANSFER", account_id="A-1", amount=5000),
            lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-1", amount=2000),
            lambda ts: make_event("MFS_CASHOUT", ts=ts, account_id="A-2", amount=9000),
            make_event("LOGIN"),
            2000, 2000,
        )

    # 35. f.payers_60m (inc=False)
    add(
        "f.payers_60m", 60, False, 0,
        make_event("TRANSFER", account_id="A-CUR", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-PAST", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-OTHER", cp_account_id="X-OTHER"),
        make_event("CARD_TXN"),
        1, 1,
    )

    # 36. f.senders_15m (inc=True)
    add(
        "f.senders_15m", 15, True, 0,
        make_event("TRANSFER", account_id="A-CUR", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-PAST", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-OTHER", cp_account_id="X-OTHER"),
        make_event("CARD_TXN"),
        1, 2,
    )

    # 37. f.senders_to_cp_60m (inc=True)
    add(
        "f.senders_to_cp_60m", 60, True, 0,
        make_event("TRANSFER", account_id="A-CUR", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-PAST", cp_account_id="X-9"),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-OTHER", cp_account_id="X-OTHER"),
        make_event("CARD_TXN"),
        1, 2,
    )

    # 38. f.small_card_10m (amount <= 100, inc=False)
    add(
        "f.small_card_10m", 10, False, 0,
        make_event("CARD_TXN", card_id="CARD-1", amount=50),
        lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-1", amount=100),
        lambda ts: make_event("CARD_TXN", ts=ts, card_id="CARD-2", amount=50),
        make_event("TRANSFER"),
        1, 1,
    )

    # 39. f.tr_max_60m (inc=False, MISSING if none)
    add(
        "f.tr_max_60m", 60, False, MISSING,
        make_event("TRANSFER", account_id="A-1", amount=15000),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-1", amount=6500),
        lambda ts: make_event("TRANSFER", ts=ts, account_id="A-2", amount=99000),
        make_event("LOGIN"),
        6500, 6500,
    )

    return rows


FEATURE_MATRIX = _build_feature_matrix()
FEATURE_BY_ID = {row[0]: row for row in FEATURE_MATRIX}
FEATURE_IDS = [row[0] for row in FEATURE_MATRIX]
WINDOWED_FEATURE_IDS = [row[0] for row in FEATURE_MATRIX if row[1] is not None]


def test_matrix_covers_all_49_keywords():
    assert len(FEATURE_IDS) == 49
    assert len(set(FEATURE_IDS)) == 49


class TestAll49FeaturesSystematic:
    @pytest.mark.parametrize("kw", FEATURE_IDS)
    def test_empty_history_and_current_inclusion(self, kw):
        _kw, _win, inc, empty_val, cur_ev, hist_match_fn, _wrong_fn, _no_key_ev, one_hist_exp, with_cur_exp = FEATURE_BY_ID[kw]

        # Empty history with a non-qualifying current event carrying the same key
        non_qual_cur = {
            "type": "SALARY_CREDIT",
            "ts": fmt_ts(BASE_TS),
            "account_id": cur_ev.get("account_id", "A-1"),
            "card_id": cur_ev.get("card_id", "CARD-1"),
            "device_id": cur_ev.get("device_id", "DEV-1"),
            "customer": cur_ev.get("customer", make_customer("C-1")),
            "counterparty": cur_ev.get("counterparty", {"account_id": "X-9", "first_seen": None}),
        }
        empty_res = get_fact(kw, non_qual_cur, make_session(history=[]))
        if empty_val is MISSING:
            assert empty_res is MISSING
        else:
            assert empty_res == empty_val and type(empty_res) is int

        # One matching past event (7m 45s ago -> floor = 7 for mins_since, or exact Wm ago for windowed)
        past_ts = ts_ago(7, 45) if _win is None else ts_ago(_win, 0)
        s_one = make_session(history=[hist_match_fn(past_ts)])

        # With non-qualifying current event: only the 1 history event counts
        res_non_qual = get_fact(kw, non_qual_cur, s_one)
        assert res_non_qual == one_hist_exp

        # With qualifying current event: counts current iff inc is True
        res_qual = get_fact(kw, cur_ev, s_one)
        assert res_qual == with_cur_exp
        if not inc:
            assert res_qual == one_hist_exp

    @pytest.mark.parametrize("kw", FEATURE_IDS)
    def test_missing_key_on_current_event_returns_missing(self, kw):
        _kw, _win, _inc, _empty_val, _cur_ev, hist_match_fn, _wrong_fn, no_key_ev, *_ = FEATURE_BY_ID[kw]
        s = make_session(history=[hist_match_fn(ts_ago(2, 0))])
        assert get_fact(kw, no_key_ev, s) is MISSING

    @pytest.mark.parametrize("kw", FEATURE_IDS)
    def test_wrong_key_in_history_does_not_count(self, kw):
        _kw, _win, _inc, empty_val, cur_ev, _match_fn, hist_wrong_key_fn, *_ = FEATURE_BY_ID[kw]
        non_qual_cur = {
            "type": "SALARY_CREDIT",
            "ts": fmt_ts(BASE_TS),
            "account_id": cur_ev.get("account_id", "A-1"),
            "card_id": cur_ev.get("card_id", "CARD-1"),
            "device_id": cur_ev.get("device_id", "DEV-1"),
            "customer": cur_ev.get("customer", make_customer("C-1")),
            "counterparty": cur_ev.get("counterparty", {"account_id": "X-9", "first_seen": None}),
        }
        s = make_session(history=[hist_wrong_key_fn(ts_ago(2, 0))])
        res = get_fact(kw, non_qual_cur, s)
        if empty_val is MISSING:
            assert res is MISSING
        else:
            assert res == empty_val

    @pytest.mark.parametrize("kw", WINDOWED_FEATURE_IDS)
    def test_window_exact_boundaries(self, kw):
        _kw, win, _inc, empty_val, cur_ev, hist_match_fn, *_ = FEATURE_BY_ID[kw]
        non_qual_cur = {
            "type": "SALARY_CREDIT",
            "ts": fmt_ts(BASE_TS),
            "account_id": cur_ev.get("account_id", "A-1"),
            "card_id": cur_ev.get("card_id", "CARD-1"),
            "device_id": cur_ev.get("device_id", "DEV-1"),
            "customer": cur_ev.get("customer", make_customer("C-1")),
            "counterparty": cur_ev.get("counterparty", {"account_id": "X-9", "first_seen": None}),
        }

        # 1) Exactly W minutes ago (t - W) -> INCLUDED
        s_exact_low = make_session(history=[hist_match_fn(ts_ago(win, 0))])
        res_in = get_fact(kw, non_qual_cur, s_exact_low)
        assert res_in != empty_val

        # 2) Exactly t (0 seconds ago) -> INCLUDED
        s_exact_high = make_session(history=[hist_match_fn(ts_ago(0, 0))])
        assert get_fact(kw, non_qual_cur, s_exact_high) == res_in

        # 3) W minutes + 1 second ago (t - W - 1s) -> EXCLUDED
        s_outside = make_session(history=[hist_match_fn(ts_ago(win, 1))])
        res_out = get_fact(kw, non_qual_cur, s_outside)
        if empty_val is MISSING:
            assert res_out is MISSING
        else:
            assert res_out == empty_val


# ==============================================================================
# 4. Feature-specific semantics & tricky edge cases
# ==============================================================================


class TestFeatureEdgeCases:
    def test_distinct_counts_values_of_different_json_types_separately(self):
        # True (bool), 1 (int), "1" (str), False (bool), 0 (int) must all be distinct!
        history = [
            make_event("MFS_CASHOUT", ts=ts_ago(10), account_id="A-1", agent_id=1),
            make_event("MFS_CASHOUT", ts=ts_ago(9), account_id="A-1", agent_id=True),
            make_event("MFS_CASHOUT", ts=ts_ago(8), account_id="A-1", agent_id="1"),
            make_event("MFS_CASHOUT", ts=ts_ago(7), account_id="A-1", agent_id=0),
            make_event("MFS_CASHOUT", ts=ts_ago(6), account_id="A-1", agent_id=False),
            make_event("MFS_CASHOUT", ts=ts_ago(5), account_id="A-1", agent_id="1"),  # duplicate str "1"
            make_event("MFS_CASHOUT", ts=ts_ago(4), account_id="A-1", agent_id=1),    # duplicate int 1
        ]
        s = make_session(history=history)
        cur = make_event("TRANSFER", account_id="A-1")  # TRANSFER does not qualify as MFS_CASHOUT
        assert get_fact("f.agents_90m", cur, s) == 5

        # Key comparison must also be type-strict: account_id=True must not match account_id=1
        s_mixed_key = make_session(history=[
            make_event("BILL_PAY", ts=ts_ago(5), account_id=True),
            make_event("BILL_PAY", ts=ts_ago(4), account_id="1"),
        ])
        assert get_fact("f.bills_20m", make_event("BILL_PAY", account_id=1), s_mixed_key) == 0

    def test_cust_amt_60m_skips_logins_without_amount_and_other_money_out(self):
        history = [
            make_event("TRANSFER", ts=ts_ago(50), customer_id="C-1", amount=3000),
            make_event("LOGIN", ts=ts_ago(40), customer_id="C-1", success=True),  # no amount -> skipped
            make_event("TRANSFER", ts=ts_ago(30), customer_id="C-1", amount=4500),
            make_event("MFS_CASHOUT", ts=ts_ago(20), customer_id="C-1", amount=9999),  # wrong type
            make_event("CARD_TXN", ts=ts_ago(10), customer_id="C-1", amount=8888),     # wrong type
        ]
        s = make_session(history=history)
        assert get_fact("f.cust_amt_60m", make_event("TRANSFER", customer_id="C-1", amount=50_000), s) == 7500

    def test_dev_big_60m_threshold_and_types(self):
        history = [
            make_event("TRANSFER", ts=ts_ago(30), device_id="D-1", amount=9999),   # < 10000 -> no
            make_event("TRANSFER", ts=ts_ago(25), device_id="D-1", amount=10000),  # == 10000 -> yes
            make_event("MFS_CASHOUT", ts=ts_ago(20), amount=15000, extra={"device_id": "D-1"}),  # yes
            make_event("MFS_CASHOUT", ts=ts_ago(15), amount=20000),  # no device_id -> no
            make_event("CARD_TXN", ts=ts_ago(10), amount=50000, extra={"device_id": "D-1"}),  # wrong type
        ]
        s = make_session(history=history)
        assert get_fact("f.dev_big_60m", make_event("TRANSFER", device_id="D-1", amount=50000), s) == 2

    def test_small_card_10m_threshold_and_bool_guard(self):
        history = [
            make_event("CARD_TXN", ts=ts_ago(9), card_id="K-1", amount=1),
            make_event("CARD_TXN", ts=ts_ago(8), card_id="K-1", amount=100),   # == 100 -> yes
            make_event("CARD_TXN", ts=ts_ago(7), card_id="K-1", amount=101),   # > 100 -> no
            make_event("CARD_TXN", ts=ts_ago(6), card_id="K-1", amount=True),  # bool -> no!
        ]
        s = make_session(history=history)
        assert get_fact("f.small_card_10m", make_event("CARD_TXN", card_id="K-1", amount=10), s) == 2

    def test_out_new_sum_90m_filters_first_seen_null_or_missing_only(self):
        tr_missing_fs = make_event("TRANSFER", ts=ts_ago(40), account_id="A-1", amount=1200)
        del tr_missing_fs["counterparty"]["first_seen"]
        history = [
            make_event("TRANSFER", ts=ts_ago(80), account_id="A-1", amount=2000, first_seen=None),
            tr_missing_fs,
            make_event("TRANSFER", ts=ts_ago(30), account_id="A-1", amount=9000, first_seen="2026-05-01"),
            make_event("MFS_CASHOUT", ts=ts_ago(20), account_id="A-1", amount=5000),
        ]
        s = make_session(history=history)
        assert get_fact("f.out_new_sum_90m", make_event("TRANSFER", account_id="A-1", amount=4000, first_seen=None), s) == 3200

    def test_last_memo_and_last_out_memo_when_latest_lacks_memo(self):
        # Earlier transfer had a memo, but LATEST transfer has memo=None -> MUST be MISSING!
        history = [
            make_event("TRANSFER", ts=ts_ago(30), account_id="A-1", memo="old-transfer-memo"),
            make_event("TRANSFER", ts=ts_ago(10), account_id="A-1", memo=None),
            make_event("MFS_CASHOUT", ts=ts_ago(5), account_id="A-1", memo="latest-cash-memo"),
        ]
        s = make_session(history=history)
        cur = make_event("TRANSFER", account_id="A-1", memo="current")
        # Latest TRANSFER (10m ago) had memo=None -> f.last_memo is MISSING
        assert get_fact("f.last_memo", cur, s) is MISSING
        # Latest TRANSFER|MFS_CASHOUT (5m ago) had memo="latest-cash-memo"
        assert get_fact("f.last_out_memo", cur, s) == "latest-cash-memo"

        # Empty string "" memo on latest event IS present
        s_empty_str = make_session(history=[
            make_event("TRANSFER", ts=ts_ago(5), account_id="A-1", memo=""),
        ])
        assert get_fact("f.last_memo", cur, s_empty_str) == ""

    def test_last_reset_method_and_new_device_when_latest_lacks_field(self):
        rst_no_method = make_event("PASSWORD_RESET", ts=ts_ago(2), customer_id="C-1", method=None)
        dc_no_dev = make_event("DEVICE_CHANGE", ts=ts_ago(2), customer_id="C-1", new_device_id=None)
        s = make_session(history=[
            make_event("PASSWORD_RESET", ts=ts_ago(20), customer_id="C-1", method="SMS_OTP"),
            rst_no_method,
            make_event("DEVICE_CHANGE", ts=ts_ago(20), customer_id="C-1", new_device_id="D-OLD"),
            dc_no_dev,
        ])
        cur = make_event("TRANSFER", customer_id="C-1")
        assert get_fact("f.last_reset_method", cur, s) is MISSING
        assert get_fact("f.new_device", cur, s) is MISSING

    def test_mins_since_flooring_and_login_success_strict_booleans(self):
        history = [
            make_event("LOGIN", ts=ts_ago(10, 59), customer_id="C-1", success=False),
            make_event("LOGIN", ts=ts_ago(5, 1), customer_id="C-1", success=True),
            # Non-boolean 0 / 1 must NOT count as False / True
            make_event("LOGIN", ts=ts_ago(1, 0), customer_id="C-1", success=0),
            make_event("LOGIN", ts=ts_ago(0, 30), customer_id="C-1", success=1),
            # Exact sub-minute SIM swap (59 seconds ago -> 0 minutes)
            make_event("SIM_SWAP", ts=ts_ago(0, 59), customer_id="C-1"),
            # Money-in must NOT count for f.mins_since_out
            make_event("CARD_TXN", ts=ts_ago(12, 40), account_id="A-1"),
            make_event("SALARY_CREDIT", ts=ts_ago(2, 0), account_id="A-1"),
            make_event("REMITTANCE_IN", ts=ts_ago(1, 0), account_id="A-1"),
        ]
        s = make_session(history=history)
        cur = make_event("TRANSFER", customer_id="C-1", account_id="A-1")
        assert get_fact("f.mins_since_fail", cur, s) == 10
        assert get_fact("f.mins_since_login", cur, s) == 5
        assert get_fact("f.mins_since_sim_swap", cur, s) == 0
        assert get_fact("f.mins_since_out", cur, s) == 12


# ==============================================================================
# 5. Night 0 reference scenario (docs/Night_Watch_Night_0.json) & suite fixtures
# ==============================================================================


def test_night_0_seq_6_exact_facts():
    night0_path = ROOT / "docs" / "Night_Watch_Night_0.json"
    data = json.loads(night0_path.read_text(encoding="utf-8"))

    by_seq = {d["event"]["seq"]: d for d in data["deliveries"]}
    start_cfg = by_seq[1]["event"]["config"]
    session = Session(
        session_id="S-014",
        config=start_cfg,
        balances={a["account_id"]: a["balance"] for a in start_cfg["accounts"]},
        history=[by_seq[i]["event"] for i in range(1, 6)],  # seq 1..5 in strict seq order
    )

    ev6 = by_seq[6]["event"]
    expected_facts = by_seq[6]["body"]["facts"]

    for fact_name, expected_val in expected_facts.items():
        actual = get_fact(fact_name, ev6, session)
        assert actual == expected_val
        assert type(actual) is type(expected_val)

    # Also verify all other built-in facts on Night 0 seq 6
    assert get_fact("account.balance", ev6, session) == 80_000
    assert get_fact("txn.hour", ev6, session) == 23
    assert get_fact("txn.geo_is_home", ev6, session) is False  # Dhaka != Rajshahi
    assert get_fact("txn.amount_pct_of_monthly_avg", ev6, session) == 50  # 15000 * 100 // 30000
    assert get_fact("counterparty.first_seen_days", ev6, session) is MISSING
    assert get_fact("counterparty.confirmed_fraud", ev6, session) is False
    assert get_fact("counterparty.mins_since_beneficiary_add", ev6, session) is MISSING


def test_all_night_fixtures_expected_facts():
    fixture_paths = [ROOT / "docs" / "Night_Watch_Night_0.json"]
    nights_dir = ROOT / "tests" / "nights"
    if nights_dir.is_dir():
        fixture_paths.extend(sorted(nights_dir.glob("night_*.json")))

    checked = 0
    for path in fixture_paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        by_sid: dict[str, dict[int, tuple[dict, dict, int]]] = {}
        for delivery in data["deliveries"]:
            if delivery["status"] in (200, 422):
                ev = delivery["event"]
                by_sid.setdefault(ev["session_id"], {}).setdefault(
                    ev["seq"], (ev, delivery["body"], delivery["status"])
                )
        for sid, seq_map in by_sid.items():
            s: Session | None = None
            for seq in sorted(seq_map):
                ev, body, status = seq_map[seq]
                ev_type = ev["type"]
                if ev_type == "SESSION_START":
                    cfg = ev.get("config") or {}
                    s = Session(
                        sid,
                        cfg,
                        balances={a["account_id"]: a["balance"] for a in cfg.get("accounts", [])},
                    )
                elif s is not None:
                    if isinstance(body, dict) and "facts" in body:
                        for fk, fv in body["facts"].items():
                            got = get_fact(fk, ev, s)
                            got_json = None if got is MISSING else got
                            assert got_json == fv and type(got_json) is type(fv), (
                                f"{path.name} sid={sid} seq={seq} {fk}: {got_json!r} != {fv!r}"
                            )
                            checked += 1
                    if status == 200 and ev_type in ("SALARY_CREDIT", "REMITTANCE_IN"):
                        s.balances[ev["account_id"]] += ev["amount"]
                    elif status == 200 and ev_type in MONEY_OUT:
                        dec = body.get("decision")
                        if dec == "APPROVE":
                            s.balances[ev["account_id"]] -= ev["amount"]
                            if ev_type == "TRANSFER" and ev.get("rail") == "INTERNAL":
                                s.balances[ev["counterparty"]["account_id"]] += ev["amount"]
                        elif dec == "HOLD":
                            s.balances[ev["account_id"]] -= ev["amount"]
                            to_acc = (
                                ev["counterparty"]["account_id"]
                                if (ev_type == "TRANSFER" and ev.get("rail") == "INTERNAL")
                                else None
                            )
                            s.holds[seq] = {
                                "account_id": ev["account_id"],
                                "amount": ev["amount"],
                                "to_account": to_acc,
                                "open": True,
                            }
                    elif status == 200 and ev_type == "ANALYST_VERDICT":
                        ref = ev["ref_seq"]
                        verdict = ev["verdict"]
                        hold = s.holds.get(ref)
                        if hold and hold["open"]:
                            if verdict == "FRAUD":
                                s.balances[hold["account_id"]] += hold["amount"]
                            elif verdict == "LEGIT" and hold["to_account"]:
                                s.balances[hold["to_account"]] += hold["amount"]
                            hold["open"] = False
                        if verdict == "FRAUD":
                            for prev in s.history:
                                if prev.get("seq") == ref and prev.get("type") == "TRANSFER":
                                    s.confirmed_fraud.add(prev["counterparty"]["account_id"])
                if s is not None:
                    s.history.append(ev)
    assert checked >= 4
