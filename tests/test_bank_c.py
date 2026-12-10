# Ported from teammate C (branch c-rules-bank, 3846e07): extra bank coverage.
"""Tests for app/bank.py — the decision pipeline of Problem Statement §10.2.

Session objects are built by hand; `features.get_fact` is stubbed so these
tests do not depend on the features module.
"""
import pytest

from app import bank
from app.models import CompiledRule, CompiledRuleset, MISSING
from app.session import Session


# ---------------------------------------------------------------- helpers


def make_session(balances=None, ruleset=None, default=None, hold_capacity=5, **kw):
    config = {"hold_capacity_per_hour": hold_capacity, "gap_timeout_ms": 1500,
              "accounts": [{"account_id": a, "customer_id": "C-1", "balance": b}
                           for a, b in (balances or {}).items()]}
    s = Session("S-1", config, ruleset=ruleset,
                default=default or {"decision": "APPROVE", "reason": "NONE"},
                balances=dict(balances or {}))
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def ruleset(*rules, default=None):
    return CompiledRuleset(version="R", default=default or {"decision": "APPROVE", "reason": "NONE"},
                            rules=list(rules))


def rule(rid="R1", priority=10, enabled=True, when=None, decision="APPROVE",
         reason="NONE", freeze=False, stop=False):
    # Default: a rule that matches every money event.
    return CompiledRule(id=rid, priority=priority, enabled=enabled,
                        when=when if when is not None else {"fact": "event.amount", "op": "gte", "value": 0},
                        then={"decision": decision, "reason": reason, "freeze": freeze},
                        stop=stop)


def stub_facts(monkeypatch, mapping=None, default=MISSING):
    """Stub features.get_fact: a mapping of fact name -> value.

    `event.*` facts fall through to the real implementation, so the tests
    exercise the same event fields the service would see.
    """
    real = bank.features.get_fact

    def get_fact(name, event, session):
        if name.startswith("event."):
            return real(name, event, session)
        return (mapping or {}).get(name, default)
    monkeypatch.setattr(bank.features, "get_fact", get_fact)


def money_event(seq=2, type="TRANSFER", acc="A-1", amount=100, ts="2026-12-10T23:00:00+06:00",
                rail="NPSB", counterparty=None, **kw):
    ev = {"session_id": "S-1", "seq": seq, "type": type, "ts": ts,
          "received_at": ts, "account_id": acc, "amount": amount}
    if rail is not None:
        ev["rail"] = rail
    if counterparty is not None:
        ev["counterparty"] = counterparty
    ev.update(kw)
    return ev


def ack_body():
    return {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


# ---------------------------------------------------------------- non-money


def test_non_money_event_is_plain_ack(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, {"session_id": "S-1", "seq": 2, "type": "LOGIN",
                                     "ts": "2026-12-10T23:00:00+06:00"})
    assert status == 200
    assert body == ack_body()


@pytest.mark.parametrize("t", ["LOGIN", "SIM_SWAP", "DEVICE_CHANGE", "PASSWORD_RESET",
                               "BENEFICIARY_ADD", "SESSION_END"])
def test_other_non_money_types_ack(monkeypatch, t):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, {"session_id": "S-1", "seq": 2, "type": t,
                                     "ts": "2026-12-10T23:00:00+06:00"})
    assert (status, body) == (200, ack_body())


def test_non_money_event_changes_no_state(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    bank.process(s, {"session_id": "S-1", "seq": 2, "type": "LOGIN",
                     "ts": "2026-12-10T23:00:00+06:00"})
    assert s.balances == {"A-1": 1000}
    assert s.frozen == set()
    assert s.holds == {}
    assert s.hold_used == {}
    assert s.confirmed_fraud == set()


# ---------------------------------------------------------------- step 1


def test_money_in_credits(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, money_event(type="SALARY_CREDIT", amount=500))
    assert status == 200
    assert body["decision"] == "APPROVE"
    assert body["reason_codes"] == ["NONE"]
    assert body["matched_rules"] == []
    assert body["actions"] == []
    assert body["balance_after"] == 1500
    assert s.balances["A-1"] == 1500


def test_money_in_ignores_frozen_account(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.frozen.add("A-1")
    status, body = bank.process(s, money_event(type="SALARY_CREDIT", amount=500))
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 1500
    assert s.balances["A-1"] == 1500


def test_money_in_skips_the_rules(monkeypatch):
    # A rule that would DECLINE everything must not run on money coming in.
    stub_facts(monkeypatch)
    rs = ruleset(rule(when={"fact": "event.amount", "op": "gte", "value": 1},
                       decision="DECLINE", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(type="REMITTANCE_IN", amount=500))
    assert body["decision"] == "APPROVE"
    assert body["matched_rules"] == []


def test_money_in_omits_facts(monkeypatch):
    # The task file: facts only if step 4 ran.
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, money_event(type="SALARY_CREDIT", amount=500))
    assert "facts" not in body


# ---------------------------------------------------------------- step 2


def test_frozen_account_declines(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.frozen.add("A-1")
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert body["matched_rules"] == []
    assert body["actions"] == []
    assert body["balance_after"] == 1000
    assert s.balances["A-1"] == 1000


def test_frozen_beats_insufficient_funds(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.frozen.add("A-1")
    status, body = bank.process(s, money_event(amount=99999))
    assert body["reason_codes"] == ["ACCOUNT_FROZEN"]


def test_step2_omits_facts(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.frozen.add("A-1")
    status, body = bank.process(s, money_event(amount=100))
    assert "facts" not in body


def test_frozen_account_keeps_credits(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.frozen.add("A-1")
    bank.process(s, money_event(type="SALARY_CREDIT", amount=500))
    assert s.balances["A-1"] == 1500


# ---------------------------------------------------------------- step 3


def test_insufficient_funds(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 100})
    status, body = bank.process(s, money_event(amount=101))
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert body["matched_rules"] == []
    assert body["actions"] == []
    assert body["balance_after"] == 100
    assert s.balances["A-1"] == 100


def test_exact_balance_is_affordable(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 100})
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 0


def test_step3_omits_facts(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 100})
    status, body = bank.process(s, money_event(amount=101))
    assert "facts" not in body


# ---------------------------------------------------------------- step 4


def test_null_ruleset_uses_default_with_empty_facts(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000}, ruleset=None,
                     default={"decision": "APPROVE", "reason": "NONE"})
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "APPROVE"
    assert body["reason_codes"] == ["NONE"]
    assert body["matched_rules"] == []
    assert body["facts"] == {}
    assert s.balances["A-1"] == 900


def test_null_ruleset_uses_a_hold_default(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000}, ruleset=None,
                     default={"decision": "HOLD", "reason": "MULE_ACTIVITY"})
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "HOLD"
    assert body["reason_codes"] == ["MULE_ACTIVITY"]
    assert body["facts"] == {}
    assert s.holds[2]["amount"] == 100


def test_rules_match_and_facts_are_echoed(monkeypatch):
    stub_facts(monkeypatch, {"f.x": 7, "f.y": MISSING})
    # The rule matches on f.x; f.y is read too, and is missing -> null.
    rs = ruleset(rule(when={"all": [{"fact": "f.x", "op": "eq", "value": 7},
                                   {"fact": "f.y", "op": "is_missing", "value": None}]},
                       decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "HOLD"
    assert body["reason_codes"] == ["MULE_ACTIVITY"]
    assert body["matched_rules"] == ["R1"]
    assert body["facts"] == {"f.x": 7, "f.y": None}


def test_facts_only_cover_enabled_rules(monkeypatch):
    stub_facts(monkeypatch, {"f.a": 1, "f.b": 2})
    rs = ruleset(rule(rid="R1", enabled=False, when={"fact": "f.b", "op": "eq", "value": 2}),
                 rule(rid="R2", when={"fact": "f.a", "op": "eq", "value": 1}))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["facts"] == {"f.a": 1}


def test_event_fields_are_not_echoed_in_facts(monkeypatch):
    # Problem Statement §8.2: "Do not echo event.* fields". Only the features
    # and the built-in facts the rules read are carried.
    stub_facts(monkeypatch)
    rs = ruleset(rule(when={"fact": "event.amount", "op": "gte", "value": 1},
                       decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["facts"] == {}
    assert body["decision"] == "HOLD"  # the rule still matched


def test_builtin_facts_are_kept_next_to_event_fields(monkeypatch):
    stub_facts(monkeypatch, {"counterparty.is_new": True})
    rs = ruleset(rule(when={"all": [{"fact": "event.amount", "op": "gte", "value": 1},
                                   {"fact": "counterparty.is_new", "op": "eq", "value": True}]},
                       decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["facts"] == {"counterparty.is_new": True}
    assert body["decision"] == "HOLD"


def test_lookup_is_shared_between_rules_and_facts(monkeypatch):
    calls = []

    def get_fact(name, event, session):
        calls.append(name)
        return 1

    monkeypatch.setattr(bank.features, "get_fact", get_fact)
    rs = ruleset(rule(when={"fact": "f.a", "op": "eq", "value": 1}))
    s = make_session({"A-1": 1000}, ruleset=rs)
    bank.process(s, money_event(amount=100))
    assert calls.count("f.a") == 1


def test_decline_keeps_the_balance(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(when={"fact": "event.amount", "op": "gte", "value": 1},
                       decision="DECLINE", reason="ACCOUNT_TAKEOVER"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert body["balance_after"] == 1000
    assert s.balances["A-1"] == 1000
    assert s.holds == {}


# ---------------------------------------------------------------- step 5


def test_hold_uses_capacity(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs, hold_capacity=2)
    status, body = bank.process(s, money_event(seq=2, amount=100))
    assert body["decision"] == "HOLD"
    assert body["reason_codes"] == ["MULE_ACTIVITY"]
    assert body["balance_after"] == 900
    assert s.hold_used == {"2026-12-10T23": 1}
    assert s.holds[2]["amount"] == 100
    assert s.holds[2]["open"] is True


def test_hold_capacity_exceeded_becomes_approve(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs, hold_capacity=1)
    bank.process(s, money_event(seq=2, amount=100))
    status, body = bank.process(s, money_event(seq=3, amount=100))
    assert body["decision"] == "APPROVE"
    assert body["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert body["matched_rules"] == ["R1"]  # unchanged
    assert body["balance_after"] == 800
    assert s.hold_used == {"2026-12-10T23": 1}  # no extra capacity used
    assert 3 not in s.holds  # turned into APPROVE, so no hold was opened


def test_hold_capacity_resets_next_dhour(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs, hold_capacity=1)
    bank.process(s, money_event(seq=2, ts="2026-12-10T23:59:59+06:00", amount=100))
    status, body = bank.process(s, money_event(seq=3, ts="2026-12-11T00:00:00+06:00", amount=100))
    assert body["decision"] == "HOLD"
    assert s.hold_used == {"2026-12-10T23": 1, "2026-12-11T00": 1}


def test_hold_capacity_uses_the_dhaka_hour(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs, hold_capacity=1)
    # 18:00 UTC is 00:00 Dhaka time -> a different bucket than 23:00 Dhaka.
    bank.process(s, money_event(seq=2, ts="2026-12-10T23:00:00+06:00", amount=100))
    status, body = bank.process(s, money_event(seq=3, ts="2026-12-10T18:30:00+00:00", amount=100))
    assert body["decision"] == "HOLD"
    assert set(s.hold_used) == {"2026-12-10T23", "2026-12-11T00"}


# ---------------------------------------------------------------- step 6


def test_freeze_action_on_decline(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="DECLINE", reason="ACCOUNT_TAKEOVER", freeze=True))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "DECLINE"
    assert body["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert s.frozen == {"A-1"}


def test_no_freeze_without_the_freeze_flag(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="DECLINE", reason="ACCOUNT_TAKEOVER"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["actions"] == []
    assert s.frozen == set()


def test_freeze_only_on_a_final_decline(monkeypatch):
    # A matched HOLD rule with freeze is not possible (freeze only on DECLINE),
    # but a HOLD decision must never freeze the account.
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "HOLD"
    assert body["actions"] == []
    assert s.frozen == set()


def test_a_later_money_out_from_a_frozen_account_declines(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="DECLINE", reason="ACCOUNT_TAKEOVER", freeze=True))
    s = make_session({"A-1": 1000}, ruleset=rs)
    bank.process(s, money_event(seq=2, amount=100))
    status, body = bank.process(s, money_event(seq=3, amount=100))
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert body["actions"] == []


# ---------------------------------------------------------------- step 7


def test_approve_debits(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, money_event(amount=100))
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 900
    assert s.balances["A-1"] == 900


def test_hold_reserves_the_amount(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert body["balance_after"] == 900
    assert s.balances["A-1"] == 900
    assert s.holds[2] == {"account_id": "A-1", "amount": 100, "to_account": None, "open": True}


def test_internal_transfer_credits_the_receiver(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000, "A-2": 500})
    status, body = bank.process(s, money_event(acc="A-1", amount=100, rail="INTERNAL",
                                                counterparty={"account_id": "A-2"}))
    assert body["balance_after"] == 900
    assert s.balances["A-1"] == 900
    assert s.balances["A-2"] == 600


def test_non_internal_transfer_does_not_credit(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000, "A-2": 500})
    status, body = bank.process(s, money_event(acc="A-1", amount=100, rail="NPSB",
                                                counterparty={"account_id": "A-2"}))
    assert s.balances["A-2"] == 500


def test_held_internal_transfer_credits_nothing_yet(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000, "A-2": 500}, ruleset=rs)
    status, body = bank.process(s, money_event(acc="A-1", amount=100, rail="INTERNAL",
                                                counterparty={"account_id": "A-2"}))
    assert s.balances["A-1"] == 900
    assert s.balances["A-2"] == 500  # not credited until LEGIT
    assert s.holds[2]["to_account"] == "A-2"


@pytest.mark.parametrize("t", ["TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"])
def test_all_money_out_types_debit(monkeypatch, t):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, money_event(type=t, amount=100))
    assert body["decision"] == "APPROVE"
    assert s.balances["A-1"] == 900


# ---------------------------------------------------------------- verdicts


def verdict_event(seq=3, ref_seq=2, v="LEGIT"):
    return {"session_id": "S-1", "seq": seq, "type": "ANALYST_VERDICT",
            "ts": "2026-12-10T23:30:00+06:00", "ref_seq": ref_seq, "verdict": v}


def open_hold(session, seq=2, acc="A-1", amount=100, to_account=None):
    session.holds[seq] = {"account_id": acc, "amount": amount,
                          "to_account": to_account, "open": True}


def test_verdict_fraud_releases_the_hold(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    open_hold(s, 2, amount=100)
    s.balances["A-1"] = 900
    status, body = bank.process(s, verdict_event(ref_seq=2, v="FRAUD"))
    assert (status, body) == (200, ack_body())
    assert s.balances["A-1"] == 1000
    assert s.holds[2]["open"] is False


def test_verdict_legit_captures_the_hold(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    open_hold(s, 2, amount=100)
    s.balances["A-1"] = 900
    status, body = bank.process(s, verdict_event(ref_seq=2, v="LEGIT"))
    assert s.balances["A-1"] == 900  # stays debited
    assert s.holds[2]["open"] is False


def test_verdict_legit_credits_an_internal_receiver(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000, "A-2": 500})
    open_hold(s, 2, amount=100, to_account="A-2")
    s.balances["A-1"] = 900
    bank.process(s, verdict_event(ref_seq=2, v="LEGIT"))
    assert s.balances["A-2"] == 600


def test_verdict_fraud_does_not_credit_an_internal_receiver(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000, "A-2": 500})
    open_hold(s, 2, amount=100, to_account="A-2")
    s.balances["A-1"] = 900
    bank.process(s, verdict_event(ref_seq=2, v="FRAUD"))
    assert s.balances["A-2"] == 500
    assert s.balances["A-1"] == 1000


def test_verdict_on_an_unknown_ref_is_a_no_op(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, verdict_event(ref_seq=99, v="FRAUD"))
    assert (status, body) == (200, ack_body())
    assert s.balances["A-1"] == 1000
    assert s.confirmed_fraud == set()


def test_verdict_on_a_closed_hold_has_no_effect(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000, "A-2": 500})
    open_hold(s, 2, amount=100, to_account="A-2")
    s.holds[2]["open"] = False
    s.balances["A-1"] = 900
    bank.process(s, verdict_event(ref_seq=2, v="LEGIT"))
    assert s.balances["A-2"] == 500  # no second credit
    assert s.balances["A-1"] == 900


def test_verdict_on_a_non_hold_event_has_no_effect(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.history.append(money_event(seq=2, amount=100))
    s.balances["A-1"] = 900
    status, body = bank.process(s, verdict_event(ref_seq=2, v="LEGIT"))
    assert s.balances["A-1"] == 900


def test_fraud_on_a_transfer_marks_the_payee(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.history.append(money_event(seq=2, amount=100,
                                 counterparty={"account_id": "X-771", "bank": "EB"}))
    status, body = bank.process(s, verdict_event(ref_seq=2, v="FRAUD"))
    assert s.confirmed_fraud == {"X-771"}


def test_fraud_marks_the_payee_even_when_the_transfer_was_not_a_hold(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.history.append(money_event(seq=2, amount=100,
                                 counterparty={"account_id": "X-777", "bank": "EB"}))
    bank.process(s, verdict_event(ref_seq=2, v="FRAUD"))
    assert s.confirmed_fraud == {"X-777"}
    assert s.balances["A-1"] == 1000  # no money effect


def test_legit_does_not_mark_the_payee(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.history.append(money_event(seq=2, amount=100,
                                 counterparty={"account_id": "X-771", "bank": "EB"}))
    bank.process(s, verdict_event(ref_seq=2, v="LEGIT"))
    assert s.confirmed_fraud == set()


def test_fraud_on_a_non_transfer_marks_nothing(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    s.history.append({"session_id": "S-1", "seq": 2, "type": "LOGIN",
                      "ts": "2026-12-10T23:00:00+06:00"})
    bank.process(s, verdict_event(ref_seq=2, v="FRAUD"))
    assert s.confirmed_fraud == set()


def test_verdict_on_a_future_event_has_no_effect(monkeypatch):
    # The referenced seq has not been processed yet: there is no hold for it,
    # so the verdict has no money effect.
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, verdict_event(ref_seq=5, v="FRAUD"))
    assert (status, body) == (200, ack_body())
    assert s.balances["A-1"] == 1000
    assert s.holds == {}
    assert s.confirmed_fraud == set()


def test_verdict_with_a_broken_ref_seq_is_a_no_op(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    ev = verdict_event(v="FRAUD")
    ev["ref_seq"] = "not a seq"
    status, body = bank.process(s, ev)
    assert (status, body) == (200, ack_body())
    assert s.balances["A-1"] == 1000


def test_verdict_with_an_unknown_verdict_closes_nothing(monkeypatch):
    # An unrecognised verdict is not FRAUD and not LEGIT: the hold stays open.
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    open_hold(s, 2, amount=100)
    s.balances["A-1"] = 900
    status, body = bank.process(s, verdict_event(ref_seq=2, v="MAYBE"))
    assert s.balances["A-1"] == 900
    assert s.holds[2]["open"] is True


# ---------------------------------------------------------------- body shape


def test_body_has_the_graded_fields(monkeypatch):
    stub_facts(monkeypatch)
    rs = ruleset(rule(decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    for key in ("decision", "reason_codes", "matched_rules", "actions",
                "balance_after", "facts", "explanation"):
        assert key in body
    assert body["explanation"]
    assert "R1" in body["explanation"]


def test_explanation_names_the_rules_and_facts(monkeypatch):
    stub_facts(monkeypatch, {"f.x": 3})
    rs = ruleset(rule(when={"fact": "f.x", "op": "eq", "value": 3},
                       decision="HOLD", reason="MULE_ACTIVITY"))
    s = make_session({"A-1": 1000}, ruleset=rs)
    status, body = bank.process(s, money_event(amount=100))
    assert "R1" in body["explanation"]
    assert "f.x" in body["explanation"]


def test_explanation_is_never_empty(monkeypatch):
    stub_facts(monkeypatch)
    s = make_session({"A-1": 1000})
    status, body = bank.process(s, money_event(amount=100))
    assert body["explanation"].strip()
