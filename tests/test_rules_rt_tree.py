"""Red-team: condition trees and ruleset semantics (RL 1.2, 1.3; DECISIONS 1-3)."""
import asyncio
import pytest
from app.models import CompiledRule, CompiledRuleset, MISSING
from app.rules import evaluate

T = {"fact": "t", "op": "eq", "value": 1}   # true when t=1
F = {"fact": "f", "op": "eq", "value": 1}   # false when f=0
LK = {"t": 1, "f": 0}


def R(rid="R", when=T, decision="APPROVE", reason="NONE", freeze=False, stop=False, enabled=True, priority=10):
    return CompiledRule(id=rid, priority=priority, enabled=enabled, when=when,
                        then={"decision": decision, "reason": reason, "freeze": freeze}, stop=stop)


def RS(*rules, default=None):
    return CompiledRuleset(version="v", default=default or {"decision": "APPROVE", "reason": "NONE"},
                           rules=list(rules))


def ev(*rules, default=None, lk=LK):
    return evaluate(RS(*rules, default=default), lambda n: lk.get(n, MISSING))


def m(when):
    return bool(ev(R(when=when))["matched_rules"])


# ---- conditions
def test_empty_all_true():
    assert m({"all": []})

def test_empty_any_false():
    assert not m({"any": []})

def test_not_empty_any_true():
    assert m({"not": {"any": []}})

def test_not_empty_all_false():
    assert not m({"not": {"all": []}})

def test_not_not():
    assert m({"not": {"not": T}})
    assert not m({"not": {"not": F}})

def test_all_any_basic():
    assert m({"all": [T, T]}) and not m({"all": [T, F]})
    assert m({"any": [F, T]}) and not m({"any": [F, F]})

def test_depth5():
    c = T
    for k in ["all", "any", "all", "any"]:
        c = {k: [c]}
    c = {"not": {"not": c}}  # 6 wrappers incl leaf-level
    assert m(c)
    d = F
    for k in ["any", "all", "any", "all", "any"]:
        d = {k: [d]}
    assert not m(d)
    assert m({"not": d})

def test_mixed_nested():
    c = {"all": [{"any": [F, {"not": F}]}, {"not": {"all": [T, F]}}]}
    assert m(c)

def test_not_missing_leaf_true():
    assert m({"not": {"fact": "zz", "op": "eq", "value": 1}})  # RL 1.4 not turns false into true


# ---- enabled / stop / order
def test_disabled_skipped_fully():
    called = []
    def lk(n):
        called.append(n); return 1
    r = evaluate(RS(R("A", when={"fact": "dis", "op": "eq", "value": 1}, decision="DECLINE",
                      reason="ATO", freeze=True, stop=True, enabled=False),
                    R("B", decision="HOLD", reason="MULE")), lk)
    assert r == {"decision": "HOLD", "reason_codes": ["MULE"], "matched_rules": ["B"], "freeze": False}
    assert "dis" not in called
    assert r["freeze"] is False

def test_disabled_stop_does_not_halt():
    r = ev(R("A", stop=True, enabled=False), R("B"))
    assert r["matched_rules"] == ["B"]

def test_nonmatching_stop_no_effect():
    r = ev(R("A", when=F, stop=True), R("B"))
    assert r["matched_rules"] == ["B"]

def test_matching_stop_halts():
    r = ev(R("A", stop=True), R("B", decision="DECLINE", reason="ATO"))
    assert r["matched_rules"] == ["A"] and r["decision"] == "APPROVE"

def test_stop_rule_still_contributes():
    r = ev(R("A", decision="HOLD", reason="MULE", stop=True), R("B", decision="DECLINE", reason="ATO"))
    assert r["decision"] == "HOLD" and r["reason_codes"] == ["MULE"]

def test_matched_order_is_given_order():
    r = ev(R("Z"), R("A"), R("M"))
    assert r["matched_rules"] == ["Z", "A", "M"]


# ---- decision severity (D1)
@pytest.mark.parametrize("ds,exp", [
    (["APPROVE", "HOLD"], "HOLD"), (["HOLD", "APPROVE"], "HOLD"),
    (["HOLD", "DECLINE"], "DECLINE"), (["DECLINE", "HOLD", "APPROVE"], "DECLINE"),
    (["APPROVE", "APPROVE"], "APPROVE"), (["DECLINE", "APPROVE"], "DECLINE")])
def test_severity(ds, exp):
    r = ev(*[R(f"R{i}", decision=d) for i, d in enumerate(ds)])
    assert r["decision"] == exp

def test_no_match_default():
    r = ev(R("A", when=F), default={"decision": "HOLD", "reason": "MULE"})
    assert r == {"decision": "HOLD", "reason_codes": ["MULE"], "matched_rules": [], "freeze": False}

def test_matched_approve_beats_default_hold():
    r = ev(R("A"), default={"decision": "HOLD", "reason": "MULE"})
    assert r["decision"] == "APPROVE"

def test_empty_rules_default_decline():
    r = ev(default={"decision": "DECLINE", "reason": "ATO"})
    assert r == {"decision": "DECLINE", "reason_codes": ["ATO"], "matched_rules": [], "freeze": False}

def test_all_disabled_default():
    r = ev(R("A", enabled=False, decision="DECLINE", reason="ATO"), default={"decision": "HOLD", "reason": "MULE"})
    assert r["decision"] == "HOLD" and r["reason_codes"] == ["MULE"] and r["matched_rules"] == []

def test_default_none_reason_passthrough():
    r = ev(default={"decision": "APPROVE", "reason": "NONE"})
    assert r["reason_codes"] == ["NONE"]


# ---- reasons (D2)
def test_reason_dedupe_order():
    r = ev(R("A", reason="MULE"), R("B", reason="ATO"), R("C", reason="MULE"))
    assert r["reason_codes"] == ["MULE", "ATO"]

def test_none_dropped():
    r = ev(R("A", reason="NONE"), R("B", reason="ATO"), R("C", reason="NONE"))
    assert r["reason_codes"] == ["ATO"]

def test_only_none_stays():
    r = ev(R("A"), R("B"))
    assert r["reason_codes"] == ["NONE"]

def test_nondefault_default_reason_not_used_on_match():
    r = ev(R("A", reason="NONE"), default={"decision": "HOLD", "reason": "MULE"})
    assert r["reason_codes"] == ["NONE"]


# ---- freeze (D3)
def test_freeze_decline():
    r = ev(R("A", decision="DECLINE", reason="ATO", freeze=True))
    assert r["freeze"] is True

def test_freeze_on_hold_ignored():
    assert ev(R("A", decision="HOLD", reason="MULE", freeze=True))["freeze"] is False

def test_freeze_on_approve_ignored():
    assert ev(R("A", freeze=True))["freeze"] is False

def test_freeze_rule_not_matched():
    r = ev(R("A", when=F, decision="DECLINE", reason="ATO", freeze=True), R("B", decision="DECLINE", reason="MULE"))
    assert r["freeze"] is False

def test_freeze_decline_alongside_others():
    r = ev(R("A", decision="APPROVE"), R("B", decision="DECLINE", reason="ATO", freeze=True),
           R("C", decision="HOLD", reason="MULE"))
    assert r["decision"] == "DECLINE" and r["freeze"] is True

def test_freeze_needs_decline_rule_with_freeze_not_any_decline():
    r = ev(R("A", decision="DECLINE", reason="ATO"), R("B", decision="HOLD", reason="MULE", freeze=True))
    assert r["decision"] == "DECLINE" and r["freeze"] is False

def test_freeze_after_stop_not_reached():
    r = ev(R("A", stop=True), R("B", decision="DECLINE", reason="ATO", freeze=True))
    assert r["freeze"] is False

def test_no_match_freeze_false():
    assert ev(R("A", when=F, decision="DECLINE", freeze=True))["freeze"] is False


# ---- robustness
def test_lookup_raising_never_escapes():
    def lk(n): raise RuntimeError("x")
    r = evaluate(RS(R("A"), R("B", when={"fact": "q", "op": "is_missing", "value": None})), lk)
    assert isinstance(r, dict)

def test_result_shape():
    for r in (ev(), ev(R("A")), ev(R("A", when=F))):
        assert set(r) == {"decision", "reason_codes", "matched_rules", "freeze"}
        assert isinstance(r["freeze"], bool) and isinstance(r["reason_codes"], list)

def test_many_rules_no_stop_all_matched():
    r = ev(*[R(f"R{i}") for i in range(50)])
    assert len(r["matched_rules"]) == 50


# ---- compiler sort (codepoint ties)
def test_compiler_sorts_by_priority_then_codepoint(monkeypatch):
    import app.compiler as c
    async def fake(text, deadline):
        return {"when": T, "then": {"decision": "APPROVE", "reason": "NONE", "freeze": False}, "stop": False}
    monkeypatch.setattr(c, "compile_text", fake)
    monkeypatch.setattr(c, "_config", lambda *a, **k: None)
    monkeypatch.setattr(c, "_system_prompt", lambda *a, **k: "")
    ids = ["R2", "R10", "a", "B", "R1", "Z"]
    rules = [{"id": i, "priority": 10, "enabled": True, "text": "x"} for i in ids]
    rules.append({"id": "first", "priority": 1, "enabled": True, "text": "x"})
    rules.append({"id": "off", "priority": 0, "enabled": False, "text": "x"})
    rs = asyncio.run(c.compile_ruleset({"version": "v", "default": {"decision": "APPROVE", "reason": "NONE"},
                                        "rules": rules}))
    assert [r.id for r in rs.rules] == ["first", "B", "R1", "R10", "R2", "Z", "a"]
