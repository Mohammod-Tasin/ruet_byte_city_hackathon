from app import bank
from app.models import ACK, CompiledRule, CompiledRuleset
from app.session import Session


def rule(id, decision, when=None, reason="MULE_ACTIVITY", freeze=False, stop=False, prio=10):
    when = when or {"fact": "event.amount", "op": "gte", "value": 0}
    return CompiledRule(id, prio, True, when, {"decision": decision, "reason": reason, "freeze": freeze}, stop)


def sess(rules=None, cap=5, bal=100000, default=None):
    rs = None if rules is None else CompiledRuleset("R", default or {"decision": "APPROVE", "reason": "NONE"}, rules)
    s = Session("S", {"hold_capacity_per_hour": cap}, ruleset=rs, balances={"A-1": bal, "A-2": 1000})
    if default:
        s.default = default
    return s


def ev(seq=2, type="TRANSFER", amount=1000, ts="2026-12-10T22:30:00+06:00", **kw):
    e = {"session_id": "S", "seq": seq, "ts": ts, "type": type, "account_id": "A-1", "amount": amount,
         "rail": "NPSB", "counterparty": {"account_id": "X-1"}}
    e.update(kw)
    return e


def run(s, e):
    st, b = bank.process(s, e)
    assert st == 200
    return b


def test_non_money_is_ack():
    s = sess([])
    for t in ("LOGIN", "SIM_SWAP", "SESSION_END", "BENEFICIARY_ADD"):
        assert run(s, {"type": t, "seq": 3}) == ACK


def test_money_in_even_frozen():
    s = sess([])
    s.frozen.add("A-1")
    b = run(s, ev(type="SALARY_CREDIT", amount=500))
    assert (b["decision"], b["reason_codes"], b["matched_rules"], b["actions"]) == ("APPROVE", ["NONE"], [], [])
    assert b["balance_after"] == 100500 and "facts" not in b and b["explanation"]


def test_frozen_declines_no_facts():
    s = sess([rule("R", "APPROVE")])
    s.frozen.add("A-1")
    b = run(s, ev())
    assert b["decision"] == "DECLINE" and b["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert b["matched_rules"] == [] and b["actions"] == [] and "facts" not in b
    assert b["balance_after"] == 100000


def test_insufficient_funds():
    s = sess([rule("R", "APPROVE")], bal=500)
    b = run(s, ev(amount=501))
    assert b["reason_codes"] == ["INSUFFICIENT_FUNDS"] and b["balance_after"] == 500 and "facts" not in b
    assert run(s, ev(amount=500))["balance_after"] == 0  # exactly equal is fine


def test_ruleset_none_uses_default():
    s = sess(None, default={"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER"})
    b = run(s, ev())
    assert b["decision"] == "DECLINE" and b["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert b["matched_rules"] == [] and b["facts"] == {} and b["balance_after"] == 100000
    s2 = sess(None)
    b = run(s2, ev())
    assert b["decision"] == "APPROVE" and b["balance_after"] == 99000


def test_approve_debits_and_facts_and_explanation():
    s = sess([rule("R-1", "APPROVE", {"fact": "event.memo", "op": "eq", "value": "x"}, reason="NONE")])
    b = run(s, ev(memo="x"))
    # Problem §8.2: "Do not echo event.* fields"
    assert b["balance_after"] == 99000 and b["facts"] == {}
    assert "R-1" in b["explanation"]
    b = run(s, ev(seq=3))
    assert b["facts"] == {} and b["matched_rules"] == []


def test_internal_approve_credits_receiver():
    s = sess([])
    run(s, ev(rail="INTERNAL", counterparty={"account_id": "A-2"}, amount=300))
    assert s.balances == {"A-1": 99700, "A-2": 1300}


def test_hold_reserves_and_records():
    s = sess([rule("H", "HOLD")])
    b = run(s, ev(seq=7, rail="INTERNAL", counterparty={"account_id": "A-2"}, amount=300))
    assert b["decision"] == "HOLD" and b["balance_after"] == 99700
    assert s.balances["A-2"] == 1000  # not credited yet
    assert s.holds[7] == {"account_id": "A-1", "amount": 300, "to_account": "A-2", "open": True}
    assert s.hold_used == {"2026-12-10T22": 1}


def test_hold_capacity_per_dhaka_hour():
    s = sess([rule("H", "HOLD")], cap=2)
    assert run(s, ev(seq=2))["decision"] == "HOLD"
    assert run(s, ev(seq=3, ts="2026-12-10T22:59:59+06:00"))["decision"] == "HOLD"
    b = run(s, ev(seq=4, ts="2026-12-10T22:10:00+06:00"))
    assert (b["decision"], b["reason_codes"], b["matched_rules"]) == ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["H"])
    assert b["balance_after"] == 100000 - 3000 and 4 not in s.holds
    assert s.hold_used == {"2026-12-10T22": 2}
    # next Dhaka hour has fresh capacity; a UTC-expressed ts maps to the Dhaka hour
    assert run(s, ev(seq=5, ts="2026-12-10T17:00:00+00:00"))["decision"] == "HOLD"
    assert s.hold_used["2026-12-10T23"] == 1


def test_capacity_not_returned_by_verdict():
    s = sess([rule("H", "HOLD")], cap=1)
    run(s, ev(seq=2))
    bank.process(s, {"type": "ANALYST_VERDICT", "seq": 3, "ref_seq": 2, "verdict": "FRAUD"})
    assert run(s, ev(seq=4))["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]


def test_decline_with_freeze():
    s = sess([rule("D", "DECLINE", freeze=True)])
    b = run(s, ev())
    assert b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}] and "A-1" in s.frozen
    assert b["balance_after"] == 100000
    assert run(s, ev(seq=3))["reason_codes"] == ["ACCOUNT_FROZEN"]


def test_decline_without_freeze():
    s = sess([rule("D", "DECLINE")])
    b = run(s, ev())
    assert b["actions"] == [] and not s.frozen and b["balance_after"] == 100000


def test_freeze_only_if_final_decline():
    s = sess([rule("D", "DECLINE", freeze=True, prio=10), rule("H", "HOLD", prio=5)])
    # both match; DECLINE wins (DECISIONS 1) and its freeze applies
    assert run(s, ev())["actions"]
    s = sess([rule("H", "HOLD", prio=5)], cap=0)  # capacity -> approve, no freeze
    assert run(s, ev())["actions"] == []


def _held(s, seq=2, **kw):
    run(s, ev(seq=seq, **kw))
    s.history.append(ev(seq=seq, **kw))


def test_verdict_fraud_releases_and_marks_payee():
    s = sess([rule("H", "HOLD")])
    _held(s)
    b = run(s, {"type": "ANALYST_VERDICT", "seq": 3, "ref_seq": 2, "verdict": "FRAUD"})
    assert b == ACK and s.balances["A-1"] == 100000 and not s.holds[2]["open"]
    assert s.confirmed_fraud == {"X-1"}
    run(s, {"type": "ANALYST_VERDICT", "seq": 4, "ref_seq": 2, "verdict": "FRAUD"})  # repeat: nothing more
    assert s.balances["A-1"] == 100000


def test_verdict_legit_captures_and_credits_internal():
    s = sess([rule("H", "HOLD")])
    _held(s, rail="INTERNAL", counterparty={"account_id": "A-2"})
    run(s, {"type": "ANALYST_VERDICT", "seq": 3, "ref_seq": 2, "verdict": "LEGIT"})
    assert s.balances == {"A-1": 99000, "A-2": 2000} and not s.confirmed_fraud
    run(s, {"type": "ANALYST_VERDICT", "seq": 4, "ref_seq": 2, "verdict": "FRAUD"})  # closed: no money
    assert s.balances == {"A-1": 99000, "A-2": 2000}
    assert s.confirmed_fraud == {"A-2"}  # but the payee is still marked


def test_verdict_legit_external_no_credit():
    s = sess([rule("H", "HOLD")])
    _held(s)
    run(s, {"type": "ANALYST_VERDICT", "seq": 3, "ref_seq": 2, "verdict": "LEGIT"})
    assert s.balances == {"A-1": 99000, "A-2": 1000}


def test_verdict_non_hold_and_unknown_ref():
    s = sess([])
    _held(s)  # approved transfer
    run(s, {"type": "ANALYST_VERDICT", "seq": 3, "ref_seq": 2, "verdict": "FRAUD"})
    assert s.balances["A-1"] == 99000  # no money effect
    assert s.confirmed_fraud == {"X-1"}  # transfer: payee still marked
    run(s, {"type": "ANALYST_VERDICT", "seq": 4, "ref_seq": 99, "verdict": "FRAUD"})
    assert s.balances["A-1"] == 99000 and s.confirmed_fraud == {"X-1"}


def test_fraud_on_non_transfer_does_not_mark():
    s = sess([rule("H", "HOLD")])
    _held(s, type="MFS_CASHOUT")
    run(s, {"type": "ANALYST_VERDICT", "seq": 3, "ref_seq": 2, "verdict": "FRAUD"})
    assert s.balances["A-1"] == 100000 and not s.confirmed_fraud


def test_never_raises():
    s = sess([rule("R", "APPROVE")])
    assert bank.process(s, {"type": "TRANSFER"})[0] == 200  # missing fields
    assert bank.process(s, None)[0] == 200


def test_unknown_verdict_value_leaves_hold_open():
    # §10.4: only FRAUD / LEGIT resolve a hold
    s = sess([rule("H", "HOLD")])
    _held(s)
    run(s, {"type": "ANALYST_VERDICT", "seq": 3, "ref_seq": 2, "verdict": "MAYBE"})
    assert s.holds[2]["open"] and s.balances["A-1"] == 99000
