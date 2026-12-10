"""Red-team: fact_names + never-raise. Derived from PLAN.md, RL 1.1-1.4, AGENTS.md."""
import time
import pytest
from app.models import CompiledRule, CompiledRuleset, MISSING
from app.rules import evaluate, fact_names


def L(f, op="eq", v=1):
    return {"fact": f, "op": op, "value": v}


def R(when, rid="R", enabled=True, pr=1, decision="DECLINE", reason="X"):
    return CompiledRule(id=rid, priority=pr, enabled=enabled, when=when,
                        then={"decision": decision, "reason": reason, "freeze": False}, stop=False)


def RS(*rules):
    return CompiledRuleset(version="v", default={"decision": "APPROVE", "reason": "NONE"}, rules=list(rules))


def lk(m):
    return lambda n: m.get(n, MISSING)


# ---------------- fact_names
def test_empty():
    assert fact_names(RS()) == []


def test_disabled_first_contributes_nothing():
    assert fact_names(RS(R(L("a"), "1", enabled=False), R(L("b"), "2"))) == ["b"]


def test_disabled_shared_fact_does_not_reorder():
    rs = RS(R(L("a"), "1", enabled=False), R(L("b"), "2"), R(L("a"), "3", enabled=False), R(L("c"), "4"))
    assert fact_names(rs) == ["b", "c"]


def test_all_disabled():
    assert fact_names(RS(R(L("a"), enabled=False))) == []


def test_order_across_rules_and_nests():
    w1 = {"all": [L("c"), {"any": [L("a"), {"not": L("d")}]}, L("b")]}
    w2 = {"any": [L("e"), L("a"), L("f")]}
    assert fact_names(RS(R(w1, "1"), R(w2, "2"))) == ["c", "a", "d", "b", "e", "f"]


def test_dups_in_one_rule_and_across():
    w = {"all": [L("a"), L("a", "gt", 3), L("b")]}
    assert fact_names(RS(R(w, "1"), R(L("b"), "2"), R(L("a"), "3"))) == ["a", "b"]


def test_deep_nesting_and_not():
    w = {"not": {"all": [{"any": [{"not": {"all": [{"not": L("deep")}]}}]}]}}
    assert fact_names(RS(R(w))) == ["deep"]


def test_is_missing_counted():
    assert fact_names(RS(R(L("m", "is_missing", None)))) == ["m"]


def test_empty_all_any_contribute_nothing():
    assert fact_names(RS(R({"all": []}, "1"), R({"any": []}, "2"))) == []


def test_unknown_names_returned():
    assert fact_names(RS(R({"all": [L("f.bogus"), L("event.x.y")]}))) == ["f.bogus", "event.x.y"]


def test_case_sensitive():
    assert fact_names(RS(R({"all": [L("Event.Amount"), L("event.amount")]}))) == ["Event.Amount", "event.amount"]


def test_returns_list_of_str():
    out = fact_names(RS(R(L("a"))))
    assert isinstance(out, list) and all(isinstance(x, str) for x in out)


MALFORMED_WHEN = [{}, None, "x", 5, [], {"all": None}, {"any": None}, {"not": None}, {"all": "x"},
                  {"all": [None, 5, "x", {}]}, {"fact": "a"}, {"op": "eq"}, {"fact": 5, "op": "eq", "value": 1},
                  {"fact": None, "op": "eq", "value": 1}, {"fact": "a", "op": "bogus", "value": 1},
                  {"fact": "a", "op": None, "value": None}, {"not": {}}]


@pytest.mark.parametrize("w", MALFORMED_WHEN, ids=repr)
def test_fact_names_malformed_never_raises(w):
    out = fact_names(RS(R(w)))
    assert isinstance(out, list) and all(isinstance(x, str) for x in out)


@pytest.mark.parametrize("w", MALFORMED_WHEN, ids=repr)
def test_evaluate_malformed_shape(w):
    res = evaluate(RS(R(w)), lk({"a": 1}))
    assert set(res) == {"decision", "reason_codes", "matched_rules", "freeze"}


def test_leaf_missing_keys_false():
    for w in [{"fact": "a"}, {"fact": "a", "op": "eq"}, {"op": "eq", "value": 1}, {}]:
        assert evaluate(RS(R(w)), lk({"a": 1}))["matched_rules"] == []


def test_unknown_op_false_even_under_not_stays_defined():
    assert evaluate(RS(R(L("a", "bogus", 1))), lk({"a": 1}))["matched_rules"] == []


# wrong-shaped values per operator: leaf false
BAD = [
    ("in", 5, 5), ("in", "abc", "a"), ("in", None, 1), ("not_in", 5, 5), ("not_in", "x", "x"),
    ("contains_any", "ab", "ab"), ("contains_any", 5, "ab"), ("contains_any", None, "ab"),
    ("contains_any", [1, 2], "ab"), ("contains_any", [None, {}], "ab"),
    ("gt", "5", 6), ("gte", "5", 6), ("lt", "5", 4), ("lte", "5", 4),
    ("gt", None, 6), ("gt", True, 6), ("gt", [1], 6), ("gt", 1.5, 6),
    ("eq", [1], 1), ("eq", {"a": 1}, 1),
]


@pytest.mark.parametrize("op,val,fact", BAD, ids=lambda x: repr(x))
def test_bad_value_shape_false(op, val, fact):
    res = evaluate(RS(R(L("a", op, val))), lk({"a": fact}))
    assert res["matched_rules"] == []
    res = evaluate(RS(R({"not": L("a", op, val)})), lk({"a": fact}))
    assert set(res) == {"decision", "reason_codes", "matched_rules", "freeze"}


def test_gt_bool_fact_not_number():
    assert evaluate(RS(R(L("a", "gt", 0))), lk({"a": True}))["matched_rules"] == []
    assert evaluate(RS(R(L("a", "gte", 1))), lk({"a": True}))["matched_rules"] == []


def test_gt_string_fact():
    assert evaluate(RS(R(L("a", "gt", 1))), lk({"a": "5"}))["matched_rules"] == []


def test_eq_bool_int_distinct():
    assert evaluate(RS(R(L("a", "eq", 1))), lk({"a": True}))["matched_rules"] == []
    assert evaluate(RS(R(L("a", "eq", True))), lk({"a": 1}))["matched_rules"] == []
    assert evaluate(RS(R(L("a", "eq", True))), lk({"a": True}))["matched_rules"] == ["R"]


def test_neq_missing_false_and_not_neq_true():
    assert evaluate(RS(R(L("a", "neq", 1))), lk({}))["matched_rules"] == []
    assert evaluate(RS(R({"not": L("a", "neq", 1)})), lk({}))["matched_rules"] == ["R"]


def test_neq_type_mismatch_false():  # RL 1.4: type mismatch -> false incl neq
    assert evaluate(RS(R(L("a", "neq", 1))), lk({"a": "x"}))["matched_rules"] == []


def test_in_element_type_mismatch():
    assert evaluate(RS(R(L("a", "in", [True]))), lk({"a": 1}))["matched_rules"] == []
    assert evaluate(RS(R(L("a", "in", ["1", 1]))), lk({"a": 1}))["matched_rules"] == ["R"]


def test_empty_arrays():
    assert evaluate(RS(R(L("a", "in", []))), lk({"a": 1}))["matched_rules"] == []
    assert evaluate(RS(R(L("a", "not_in", []))), lk({"a": 1}))["matched_rules"] == ["R"]
    assert evaluate(RS(R(L("a", "contains_any", []))), lk({"a": "x"}))["matched_rules"] == []


def test_contains_empty_string_matches_any_present_string():
    assert evaluate(RS(R(L("a", "contains_any", [""]))), lk({"a": ""}))["matched_rules"] == ["R"]
    assert evaluate(RS(R(L("a", "contains_any", [""]))), lk({"a": 5}))["matched_rules"] == []


def test_contains_mixed_elements():
    assert evaluate(RS(R(L("a", "contains_any", [1, "AB"]))), lk({"a": "xabx"}))["matched_rules"] == ["R"]


def test_contains_nfc():
    assert evaluate(RS(R(L("a", "contains_any", ["é"]))), lk({"a": "é"}))["matched_rules"] == ["R"]


def test_huge_ints():
    big = 10 ** 40
    assert evaluate(RS(R(L("a", "gt", big))), lk({"a": big + 1}))["matched_rules"] == ["R"]
    assert evaluate(RS(R(L("a", "eq", big))), lk({"a": big}))["matched_rules"] == ["R"]
    assert evaluate(RS(R(L("a", "in", [big]))), lk({"a": big}))["matched_rules"] == ["R"]
    assert evaluate(RS(R(L("a", "lt", -big))), lk({"a": -big - 1}))["matched_rules"] == ["R"]


def test_deep_5_levels():
    w = L("a", "eq", 1)
    for _ in range(5):
        w = {"all": [{"any": [w]}]}
    assert evaluate(RS(R(w)), lk({"a": 1}))["matched_rules"] == ["R"]
    assert fact_names(RS(R(w))) == ["a"]


def test_1000_rules_perf():
    rules = [R({"all": [L(f"f{i%50}", "gt", i), L(f"g{i}", "is_missing", None)]}, f"r{i}", pr=i) for i in range(1000)]
    rs = RS(*rules)
    t = time.time()
    fact_names(rs)
    evaluate(rs, lk({f"f{i}": 10 ** 6 for i in range(50)}))
    assert time.time() - t < 0.5


@pytest.mark.parametrize("val", [[1], {"a": 1}, float("nan"), b"bytes", 1.5, object(), (1,), True, 0, ""],
                         ids=repr)
@pytest.mark.parametrize("op,v", [("eq", 1), ("neq", 1), ("gt", 1), ("in", [1]), ("not_in", [1]),
                                  ("contains_any", ["a"]), ("is_missing", None)])
def test_odd_lookup_values_no_raise(val, op, v):
    res = evaluate(RS(R(L("a", op, v))), lambda n: val)
    assert set(res) == {"decision", "reason_codes", "matched_rules", "freeze"}


def test_odd_values_are_false_for_non_json_types():
    for val in ([1], {"a": 1}, b"x"):
        for op, v in [("eq", 1), ("gt", 1), ("contains_any", ["a"]), ("in", [1])]:
            assert evaluate(RS(R(L("a", op, v))), lambda n: val)["matched_rules"] == []


def test_nan_gt_false():
    assert evaluate(RS(R(L("a", "gt", 1))), lambda n: float("nan"))["matched_rules"] == []


def test_lookup_raises_is_missing_semantics():
    def bad(n):
        raise RuntimeError
    res = evaluate(RS(R(L("a", "eq", 1)), R(L("a", "is_missing", None), "M", pr=2)), bad)
    assert res["matched_rules"] == ["M"]  # anything undefined counts as missing


def test_none_is_missing():
    assert evaluate(RS(R(L("a", "is_missing", None))), lambda n: None)["matched_rules"] == ["R"]
    assert evaluate(RS(R(L("a", "eq", None))), lambda n: None)["matched_rules"] == []


def test_empty_all_true_empty_any_false_not():
    assert evaluate(RS(R({"all": []})), lk({}))["matched_rules"] == ["R"]
    assert evaluate(RS(R({"any": []})), lk({}))["matched_rules"] == []
    assert evaluate(RS(R({"not": {"any": []}})), lk({}))["matched_rules"] == ["R"]


def test_lookup_called_only_for_needed_facts_enabled():
    seen = []

    def lookup(n):
        seen.append(n)
        return MISSING
    evaluate(RS(R(L("dis"), "1", enabled=False), R(L("en"), "2")), lookup)
    assert "dis" not in seen


@pytest.mark.skip(reason="AMBIGUOUS: not_in with fact of a type no element shares ('a' not_in [1,2]). RL 1.4 says type mismatch -> false incl not_in, but also 'element of different type never equals' -> true")
def test_not_in_type_mismatch():
    assert evaluate(RS(R(L("a", "not_in", [1, 2]))), lk({"a": "x"}))["matched_rules"] == []


@pytest.mark.skip(reason="AMBIGUOUS: float facts/values; RL says every number is whole, so behaviour for 1.5 is undefined")
def test_float_values():
    pass
