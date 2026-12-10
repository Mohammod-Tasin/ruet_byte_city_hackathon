"""Red-team: RL §1.4 null values, compiler leniency (a 422 costs every later answer)."""
import pytest

from app.compiler import validate_compiled
from app.models import CompiledRule, CompiledRuleset
from app.rules import evaluate


def _rs(when):
    r = CompiledRule("R", 1, True, when, {"decision": "DECLINE", "reason": "NONE", "freeze": False}, False)
    return CompiledRuleset("v", {"decision": "APPROVE", "reason": "NONE"}, [r])


@pytest.mark.parametrize("op", ["eq", "neq"])
@pytest.mark.parametrize("fact", ["abc", 5, True])
def test_null_value_never_matches(op, fact):
    # RL §1.4: leaf false for every op except is_missing when the value type is not accepted.
    out = evaluate(_rs({"fact": "a", "op": op, "value": None}), lambda n: fact)
    assert out["matched_rules"] == []


def _body(when, freeze=False, decision="DECLINE"):
    return {"when": when, "then": {"decision": decision, "reason": "NONE", "freeze": freeze}, "stop": False}


def test_is_missing_value_ignored():
    # RL §1.4: is_missing "value: ignored" -> must not fail compilation.
    b = validate_compiled(_body({"fact": "event.memo", "op": "is_missing", "value": True}))
    assert b["when"]["op"] == "is_missing"


def test_six_nested_levels_accepted():
    c = {"fact": "event.amount", "op": "gt", "value": 1}
    for _ in range(5):
        c = {"not": c}
    validate_compiled(_body(c))  # RL §1.1: at most 5 levels of nesting
