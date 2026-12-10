"""Tests for app/rules.py — the rule evaluator (RL §1.3-1.4, DECISIONS.md 1-3)."""
import pytest

from app.models import CompiledRule, CompiledRuleset, MISSING
from app.rules import evaluate, fact_names


def rule(rid="R1", priority=10, enabled=True, when=None, decision="APPROVE",
         reason="NONE", freeze=False, stop=False):
    return CompiledRule(id=rid, priority=priority, enabled=enabled,
                        when=when if when is not None else {"fact": "x", "op": "eq", "value": 1},
                        then={"decision": decision, "reason": reason, "freeze": freeze},
                        stop=stop)


def ruleset(*rules, default=None, version="R"):
    return CompiledRuleset(version=version,
                            default=default or {"decision": "APPROVE", "reason": "NONE"},
                            rules=list(rules))


def lookup_of(mapping):
    def lookup(name):
        return mapping.get(name, MISSING)
    return lookup


def leaf(fact, op, value):
    return {"fact": fact, "op": op, "value": value}


# ------------------------------------------------------------------ evaluate


def test_no_match_uses_default():
    rs = ruleset(rule(when=leaf("a", "eq", 1)))
    res = evaluate(rs, lookup_of({}))
    assert res == {"decision": "APPROVE", "reason_codes": ["NONE"],
                    "matched_rules": [], "freeze": False}


def test_default_reason_used_on_no_match():
    rs = ruleset(rule(when=leaf("a", "eq", 1)),
                 default={"decision": "HOLD", "reason": "MULE_ACTIVITY"})
    res = evaluate(rs, lookup_of({}))
    assert res["decision"] == "HOLD"
    assert res["reason_codes"] == ["MULE_ACTIVITY"]


def test_single_match():
    rs = ruleset(rule(when=leaf("a", "eq", 1), decision="DECLINE", reason="ACCOUNT_TAKEOVER"))
    res = evaluate(rs, lookup_of({"a": 1}))
    assert res["decision"] == "DECLINE"
    assert res["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert res["matched_rules"] == ["R1"]
    assert res["freeze"] is False


def test_disabled_rule_is_skipped():
    rs = ruleset(rule(rid="R1", enabled=False, when=leaf("a", "eq", 1), decision="DECLINE"))
    res = evaluate(rs, lookup_of({"a": 1}))
    assert res["matched_rules"] == []
    assert res["decision"] == "APPROVE"


def test_stop_halts_evaluation():
    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="DECLINE", stop=True),
                 rule(rid="R2", when=leaf("a", "eq", 1), decision="HOLD"))
    res = evaluate(rs, lookup_of({"a": 1}))
    assert res["matched_rules"] == ["R1"]
    assert res["decision"] == "DECLINE"


def test_non_matching_stop_rule_does_not_stop():
    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), stop=True),
                 rule(rid="R2", when=leaf("b", "eq", 1), decision="HOLD"))
    res = evaluate(rs, lookup_of({"a": 2, "b": 1}))
    assert res["matched_rules"] == ["R2"]


def test_rules_are_evaluated_in_given_order():
    # rs.rules is already sorted; the evaluator must not re-sort it.
    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="HOLD", reason="CARD_TESTING"),
                 rule(rid="R2", when=leaf("a", "eq", 1), decision="DECLINE", reason="MULE_ACTIVITY"))
    res = evaluate(rs, lookup_of({"a": 1}))
    assert res["matched_rules"] == ["R1", "R2"]
    assert res["reason_codes"] == ["CARD_TESTING", "MULE_ACTIVITY"]


def test_priority_then_id_order_is_the_caller_contract():
    # Same content, sorted by (priority, id): R-A before R-B.
    rs = ruleset(rule(rid="R-A", priority=10, when=leaf("a", "eq", 1), decision="HOLD"),
                 rule(rid="R-B", priority=20, when=leaf("a", "eq", 1), decision="HOLD"))
    res = evaluate(rs, lookup_of({"a": 1}))
    assert res["matched_rules"] == ["R-A", "R-B"]


def test_most_severe_decision_wins():
    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="APPROVE"),
                 rule(rid="R2", when=leaf("a", "eq", 1), decision="HOLD"))
    assert evaluate(rs, lookup_of({"a": 1}))["decision"] == "HOLD"

    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="HOLD"),
                 rule(rid="R2", when=leaf("a", "eq", 1), decision="DECLINE"))
    assert evaluate(rs, lookup_of({"a": 1}))["decision"] == "DECLINE"

    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="APPROVE"),
                 rule(rid="R2", when=leaf("a", "eq", 1), decision="DECLINE"))
    assert evaluate(rs, lookup_of({"a": 1}))["decision"] == "DECLINE"


def test_reasons_deduplicated_and_none_dropped():
    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="HOLD", reason="NONE"),
                 rule(rid="R2", when=leaf("a", "eq", 1), decision="HOLD", reason="CARD_TESTING"),
                 rule(rid="R3", when=leaf("a", "eq", 1), decision="HOLD", reason="CARD_TESTING"))
    res = evaluate(rs, lookup_of({"a": 1}))
    assert res["reason_codes"] == ["CARD_TESTING"]


def test_reason_none_kept_when_it_is_the_only_reason():
    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="HOLD", reason="NONE"))
    assert evaluate(rs, lookup_of({"a": 1}))["reason_codes"] == ["NONE"]


def test_freeze_only_from_decline_rule():
    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="DECLINE", freeze=True))
    assert evaluate(rs, lookup_of({"a": 1}))["freeze"] is True

    rs = ruleset(rule(rid="R1", when=leaf("a", "eq", 1), decision="HOLD", freeze=True))
    assert evaluate(rs, lookup_of({"a": 1}))["freeze"] is False


def test_lookup_is_cached_per_name():
    calls = []

    def lookup(name):
        calls.append(name)
        return 1

    rs = ruleset(rule(rid="R1", when={"all": [leaf("a", "eq", 1), leaf("a", "gt", 0)]},
                       decision="HOLD"),
                 rule(rid="R2", when=leaf("a", "eq", 1), decision="HOLD"))
    evaluate(rs, lookup)
    assert calls.count("a") == 1


def test_lookup_raising_never_escapes():
    def lookup(name):
        raise RuntimeError("boom")

    rs = ruleset(rule(when=leaf("a", "eq", 1)))
    res = evaluate(rs, lookup)
    assert res["matched_rules"] == []


# ------------------------------------------------------------------ operators


@pytest.mark.parametrize("op,value,fact,expected", [
    # eq / neq
    ("eq", 1, 1, True), ("eq", 1, 2, False),
    ("eq", "a", "a", True), ("eq", "a", "A", False),      # case-sensitive
    ("eq", " a", "a", False),                             # no trimming
    ("eq", True, True, True),
    ("eq", 1, True, False), ("eq", True, 1, False),       # bool is not a number
    ("eq", "1", 1, False), ("eq", 1, "1", False),         # int vs str differ
    ("neq", 1, 2, True), ("neq", 1, 1, False),
    ("neq", 1, True, False),                              # type mismatch -> false
    ("neq", 1, "1", False),
    # gt / gte / lt / lte
    ("gt", 5, 6, True), ("gt", 5, 5, False),
    ("gte", 5, 5, True), ("gte", 5, 4, False),
    ("lt", 5, 4, True), ("lt", 5, 5, False),
    ("lte", 5, 5, True), ("lte", 5, 6, False),
    ("gt", 5, True, False), ("gt", 5, "6", False), ("gt", 5, 6.5, False),
    # in / not_in
    ("in", [1, 2], 1, True), ("in", [1, 2], 3, False),
    ("in", [], 1, False),
    ("in", [1, 2], True, False), ("in", [True], 1, False),  # element of another type
    ("in", ["1"], 1, False),
    ("not_in", [1, 2], 3, True), ("not_in", [1, 2], 1, False),
    ("not_in", [], 1, True),
    # no element shares the fact's type: an element of another type never equals
    # (RL §1.4) -> in false, not_in true
    ("not_in", [1], True, True),
    ("not_in", [1], "1", True),
    ("not_in", [True], 1, True),
    ("in", [1], "1", False),
    # contains_any
    ("contains_any", ["cash"], "Cash", True),
    ("contains_any", ["CASH"], "cash", True),
    ("contains_any", [], "cash", False),
    ("contains_any", ["x"], 5, False),                    # fact is not a string
    ("contains_any", [""], "anything", True),             # "" matches any string
])
def test_operator_truth_table(op, value, fact, expected):
    rs = ruleset(rule(when=leaf("a", op, value)))
    res = evaluate(rs, lookup_of({"a": fact}))
    assert (res["matched_rules"] == ["R1"]) is expected


def test_contains_any_substring_and_nfc():
    rs = ruleset(rule(when=leaf("a", "contains_any", ["grocer"])))
    assert evaluate(rs, lookup_of({"a": "the GROCERY store"}))["matched_rules"] == ["R1"]


def test_contains_any_normalizes_nfc():
    # U+00E9 (NFC) and e + U+0301 (NFD) normalize to the same string.
    rs = ruleset(rule(when=leaf("a", "contains_any", ["café"])))
    assert evaluate(rs, lookup_of({"a": "café"}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": "cafe\u0301"}))["matched_rules"] == ["R1"]


@pytest.mark.parametrize("op,value", [
    ("eq", 1), ("neq", 1), ("gt", 1), ("gte", 1), ("lt", 1), ("lte", 1),
    ("in", [1]), ("not_in", [1]), ("contains_any", ["x"]),
])
def test_missing_fact_is_false_for_every_other_operator(op, value):
    rs = ruleset(rule(when=leaf("a", op, value)))
    assert evaluate(rs, lookup_of({}))["matched_rules"] == []


@pytest.mark.parametrize("op,value", [
    ("eq", 1), ("neq", 1), ("gt", 1), ("gte", 1), ("lt", 1), ("lte", 1),
    ("in", [1]), ("not_in", [1]), ("contains_any", ["x"]),
])
def test_null_fact_is_false_for_every_other_operator(op, value):
    rs = ruleset(rule(when=leaf("a", op, value)))
    assert evaluate(rs, lookup_of({"a": None}))["matched_rules"] == []


@pytest.mark.parametrize("op,value", [
    ("eq", 1), ("neq", 1), ("gt", 1), ("gte", 1), ("lt", 1), ("lte", 1),
    ("in", [1]), ("contains_any", ["x"]),
])
def test_wrong_type_fact_is_false(op, value):
    rs = ruleset(rule(when=leaf("a", op, value)))
    assert evaluate(rs, lookup_of({"a": {"x": 1}}))["matched_rules"] == []


def test_is_missing_true_for_missing_and_null():
    rs = ruleset(rule(when=leaf("a", "is_missing", None)))
    assert evaluate(rs, lookup_of({}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": None}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": 0}))["matched_rules"] == []
    assert evaluate(rs, lookup_of({"a": ""}))["matched_rules"] == []


def test_empty_string_is_present_not_missing():
    rs = ruleset(rule(when=leaf("a", "eq", "")))
    assert evaluate(rs, lookup_of({"a": ""}))["matched_rules"] == ["R1"]


def test_in_with_mixed_type_list():
    rs = ruleset(rule(when=leaf("a", "in", [True, 1])))
    assert evaluate(rs, lookup_of({"a": 1}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": True}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": 2}))["matched_rules"] == []


def test_in_with_mixed_type_list_not_in():
    rs = ruleset(rule(when=leaf("a", "not_in", [True, 1])))
    assert evaluate(rs, lookup_of({"a": 1}))["matched_rules"] == []
    assert evaluate(rs, lookup_of({"a": True}))["matched_rules"] == []
    assert evaluate(rs, lookup_of({"a": 2}))["matched_rules"] == ["R1"]


# ------------------------------------------------------------------ groups


def test_empty_all_is_true_and_empty_any_is_false():
    rs = ruleset(rule(when={"all": []}, decision="HOLD"))
    assert evaluate(rs, lookup_of({}))["matched_rules"] == ["R1"]

    rs = ruleset(rule(when={"any": []}, decision="HOLD"))
    assert evaluate(rs, lookup_of({}))["matched_rules"] == []


def test_not_negates():
    rs = ruleset(rule(when={"not": leaf("a", "eq", 1)}, decision="HOLD"))
    assert evaluate(rs, lookup_of({"a": 2}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": 1}))["matched_rules"] == []


def test_not_over_a_false_missing_leaf_is_true():
    # A missing fact makes the leaf false; `not` flips it to true (RL §1.4).
    rs = ruleset(rule(when={"not": leaf("a", "eq", 1)}, decision="HOLD"))
    assert evaluate(rs, lookup_of({}))["matched_rules"] == ["R1"]


def test_not_over_a_false_null_leaf_is_true():
    rs = ruleset(rule(when={"not": leaf("a", "neq", 1)}, decision="HOLD"))
    assert evaluate(rs, lookup_of({"a": None}))["matched_rules"] == ["R1"]


def test_not_over_a_false_wrong_type_leaf_is_true():
    rs = ruleset(rule(when={"not": leaf("a", "gt", 5)}, decision="HOLD"))
    assert evaluate(rs, lookup_of({"a": "x"}))["matched_rules"] == ["R1"]


def test_not_over_an_empty_any_is_true():
    rs = ruleset(rule(when={"not": {"any": []}}, decision="HOLD"))
    assert evaluate(rs, lookup_of({}))["matched_rules"] == ["R1"]


def test_all_requires_every_child():
    rs = ruleset(rule(when={"all": [leaf("a", "eq", 1), leaf("b", "eq", 1)]}, decision="HOLD"))
    assert evaluate(rs, lookup_of({"a": 1, "b": 1}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": 1, "b": 2}))["matched_rules"] == []
    assert evaluate(rs, lookup_of({"a": 1}))["matched_rules"] == []


def test_any_requires_one_child():
    rs = ruleset(rule(when={"any": [leaf("a", "eq", 1), leaf("b", "eq", 1)]}, decision="HOLD"))
    assert evaluate(rs, lookup_of({"a": 1}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"b": 1}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": 2, "b": 2}))["matched_rules"] == []


def test_nested_groups():
    rs = ruleset(rule(when={"all": [
        {"any": [leaf("a", "eq", 1), leaf("a", "eq", 2)]},
        {"not": leaf("b", "eq", 9)},
    ]}, decision="HOLD"))
    assert evaluate(rs, lookup_of({"a": 2, "b": 1}))["matched_rules"] == ["R1"]
    assert evaluate(rs, lookup_of({"a": 3, "b": 1}))["matched_rules"] == []
    assert evaluate(rs, lookup_of({"a": 2, "b": 9}))["matched_rules"] == []


def test_malformed_condition_is_false_not_an_error():
    rs = ruleset(rule(when={"garbage": True}))
    res = evaluate(rs, lookup_of({}))
    assert res["matched_rules"] == []


# ------------------------------------------------------------------ fact_names


def test_fact_names_first_appearance_order_no_duplicates():
    rs = ruleset(
        rule(rid="R1", when={"all": [leaf("b", "eq", 1), leaf("a", "eq", 1)]}),
        rule(rid="R2", when={"any": [leaf("a", "eq", 1), leaf("c", "eq", 1)]}),
    )
    assert fact_names(rs) == ["b", "a", "c"]


def test_fact_names_skip_disabled_rules():
    rs = ruleset(
        rule(rid="R1", enabled=False, when=leaf("z", "eq", 1)),
        rule(rid="R2", when=leaf("a", "eq", 1)),
    )
    assert fact_names(rs) == ["a"]


def test_fact_names_look_inside_not_and_groups():
    rs = ruleset(rule(when={"all": [{"not": leaf("x", "eq", 1)}, {"any": [leaf("y", "eq", 1)]}]}))
    assert fact_names(rs) == ["x", "y"]


def test_fact_names_empty_ruleset():
    assert fact_names(ruleset()) == []
