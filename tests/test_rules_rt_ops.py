"""Red-team: leaf operators, RL 1.3/1.4 + MISSING FACTS box."""
import pytest
from app.models import CompiledRule, CompiledRuleset, MISSING
from app.rules import evaluate

M = MISSING
BIG = 2**40


def run(op, value, fact, wrap_not=False):
    when = {"fact": "f", "op": op, "value": value}
    if wrap_not:
        when = {"not": when}
    r = CompiledRule(id="R", priority=1, enabled=True, when=when,
                     then={"decision": "DECLINE", "reason": "NONE", "freeze": False}, stop=False)
    rs = CompiledRuleset(version="v", default={"decision": "APPROVE", "reason": "NONE"}, rules=[r])
    res = evaluate(rs, lambda n: fact if n == "f" else M)
    return res["matched_rules"] == ["R"]


CASES = [
    # eq
    ("eq", "abc", "abc", True), ("eq", "abc", "ABC", False), ("eq", "abc", " abc", False),
    ("eq", "abc", "abc ", False), ("eq", "", "", True), ("eq", "", M, False), ("eq", "", None, False),
    ("eq", 5, 5, True), ("eq", 5, 6, False), ("eq", BIG, BIG, True), ("eq", BIG, BIG + 1, False),
    ("eq", 1, True, False), ("eq", True, 1, False), ("eq", 0, False, False), ("eq", False, 0, False),
    ("eq", True, True, True), ("eq", False, False, True), ("eq", True, False, False),
    ("eq", 1, "1", False), ("eq", "1", 1, False), ("eq", 1, M, False), ("eq", 1, None, False),
    ("eq", True, M, False), ("eq", True, None, False), ("eq", 0, 0, True),
    # neq
    ("neq", "abc", "ABC", True), ("neq", "abc", "abc", False), ("neq", "abc", M, False),
    ("neq", "abc", None, False), ("neq", 1, M, False), ("neq", 1, None, False),
    ("neq", 1, "2", False), ("neq", "a", 5, False), ("neq", 1, True, False), ("neq", True, 1, False),
    ("neq", 0, False, False), ("neq", True, False, True), ("neq", 5, 6, True), ("neq", 5, 5, False),
    ("neq", BIG, BIG + 1, True), ("neq", "a", " a", True), ("neq", "", "x", True),
    # gt gte lt lte
    ("gt", 5, 6, True), ("gt", 5, 5, False), ("gt", 5, 4, False),
    ("gte", 5, 5, True), ("gte", 5, 4, False), ("lt", 5, 4, True), ("lt", 5, 5, False),
    ("lte", 5, 5, True), ("lte", 5, 6, False),
    ("gt", BIG, BIG + 1, True), ("lt", BIG, BIG - 1, True), ("gte", BIG, BIG, True), ("lte", BIG, BIG, True),
    ("gt", 0, True, False), ("gte", 1, True, False), ("lt", 2, True, False), ("lte", 1, True, False),
    ("gte", 0, False, False), ("lte", 0, False, False), ("lt", 1, False, False), ("gt", -1, False, False),
    ("gt", 5, "9", False), ("gte", 5, "5", False), ("lt", 5, "1", False), ("lte", 5, "5", False),
    ("gt", 5, M, False), ("gte", 5, M, False), ("lt", 5, M, False), ("lte", 5, M, False),
    ("gt", 5, None, False), ("gte", 5, None, False), ("lt", 5, None, False), ("lte", 5, None, False),
    ("gt", 5, [9], False), ("lt", 5, [1], False),
    ("gt", -5, -4, True), ("lt", -5, -6, True),
    # in
    ("in", [1, 2], 1, True), ("in", [1, 2], 3, False), ("in", [], 1, False), ("in", ["a", "b"], "a", True),
    ("in", ["a"], "A", False), ("in", ["a"], " a", False), ("in", [1], True, False), ("in", [True], 1, False),
    ("in", [0], False, False), ("in", [False], 0, False), ("in", [True], True, True),
    ("in", [1], "1", False), ("in", ["1"], 1, False), ("in", [1, "a"], "a", True), ("in", [1, "a"], 1, True),
    ("in", [BIG], BIG, True), ("in", [BIG], BIG + 1, False), ("in", [1], M, False), ("in", [1], None, False),
    ("in", [""], "", True), ("in", [], M, False), ("in", ["a"], M, False),
    # not_in
    ("not_in", [1, 2], 3, True), ("not_in", [1, 2], 1, False), ("not_in", [], 1, True),
    ("not_in", [], "x", True), ("not_in", ["a"], "A", True), ("not_in", ["a"], "a", False),
    pytest.param("not_in", [1], True, True, marks=pytest.mark.skip(reason="AMBIGUOUS: not_in, fact type matches no element type")), pytest.param("not_in", [True], 1, True, marks=pytest.mark.skip(reason="AMBIGUOUS: not_in, fact type matches no element type")), pytest.param("not_in", [0], False, True, marks=pytest.mark.skip(reason="AMBIGUOUS: not_in, fact type matches no element type")),
    ("not_in", [1], M, False), ("not_in", [1], None, False), ("not_in", ["a"], M, False),
    ("not_in", ["a"], None, False), ("not_in", [BIG], BIG, False), ("not_in", [BIG], BIG + 1, True),
    ("not_in", [1, "a"], "b", True), ("not_in", [""], "", False),
    # contains_any
    ("contains_any", ["abc"], "xxabcxx", True), ("contains_any", ["ABC"], "xxabcxx", True),
    ("contains_any", ["abc"], "XXABCXX", True), ("contains_any", ["abcd"], "abc", False),
    ("contains_any", ["x", "abc"], "abc", True), ("contains_any", ["x", "y"], "abc", False),
    ("contains_any", [], "abc", False), ("contains_any", [], M, False), ("contains_any", [], "", False),
    ("contains_any", [""], "abc", True), ("contains_any", [""], "", True),
    ("contains_any", ["x", ""], "abc", True), ("contains_any", [""], M, False),
    ("contains_any", [""], None, False), ("contains_any", [""], 5, False), ("contains_any", [""], True, False),
    ("contains_any", [""], ["abc"], False), ("contains_any", ["5"], 5, False),
    ("contains_any", ["tru"], True, False), ("contains_any", ["a"], ["a"], False),
    ("contains_any", ["a"], M, False), ("contains_any", ["a"], None, False),
    ("contains_any", ["\u00e9"], "caf\u0065\u0301", True), ("contains_any", ["e\u0301"], "caf\u00e9", True),
    ("contains_any", ["\u00c9"], "caf\u0065\u0301", True), ("contains_any", ["E\u0301"], "caf\u00e9", True),
    ("contains_any", ["\u00e9"], "CAFE\u0301", True),
    ("contains_any", [" a"], "xa", False), ("contains_any", ["a b"], "A B", True),
    ("contains_any", ["1"], "a1", True),
    # is_missing
    ("is_missing", None, M, True), ("is_missing", None, None, True), ("is_missing", None, "", False),
    ("is_missing", None, 0, False), ("is_missing", None, False, False), ("is_missing", None, [], False),
    ("is_missing", None, "x", False), ("is_missing", None, True, False),
    ("is_missing", 123, M, True), ("is_missing", "zz", None, True), ("is_missing", False, "x", False),
    ("is_missing", True, 5, False),
]


@pytest.mark.parametrize("op,value,fact,expected", CASES, ids=lambda x: repr(x)[:20])
def test_leaf(op, value, fact, expected):
    assert run(op, value, fact) is expected


NOT_CASES = [
    ("eq", 1, M, True), ("eq", 1, None, True), ("eq", 1, "1", True), ("eq", 1, True, True),
    ("neq", 1, M, True), ("neq", 1, "x", True), ("neq", 1, 2, False), ("neq", 1, 1, True),
    ("gt", 1, M, True), ("gt", 1, True, True), ("gt", 1, 0, True), ("gt", 1, 2, False),
    ("in", [1], M, True), ("in", [1], 1, False), ("in", [1], True, True),
    ("not_in", [1], M, True), ("not_in", [1], 2, False), ("not_in", [1], 1, True),
    ("contains_any", ["a"], M, True), ("contains_any", ["a"], 5, True), ("contains_any", ["a"], "a", False),
    ("is_missing", None, M, False), ("is_missing", None, "x", True), ("is_missing", None, 0, True),
]


@pytest.mark.parametrize("op,value,fact,expected", NOT_CASES, ids=lambda x: repr(x)[:20])
def test_not(op, value, fact, expected):
    assert run(op, value, fact, wrap_not=True) is expected


def test_unknown_fact_missing():
    r = CompiledRule(id="R", priority=1, enabled=True,
                     when={"all": [{"fact": "nope.x", "op": "is_missing", "value": None},
                                   {"not": {"fact": "nope.x", "op": "eq", "value": 1}},
                                   {"not": {"fact": "nope.x", "op": "neq", "value": 1}}]},
                     then={"decision": "DECLINE", "reason": "NONE", "freeze": False}, stop=False)
    rs = CompiledRuleset(version="v", default={"decision": "APPROVE", "reason": "NONE"}, rules=[r])
    assert evaluate(rs, lambda n: M)["matched_rules"] == ["R"]


@pytest.mark.parametrize("op,value", [("eq", 1), ("is_missing", None), ("in", [1]), ("contains_any", ["a"])])
def test_lookup_raises_no_exception(op, value):
    r = CompiledRule(id="R", priority=1, enabled=True, when={"fact": "f", "op": op, "value": value},
                     then={"decision": "DECLINE", "reason": "NONE", "freeze": False}, stop=False)
    rs = CompiledRuleset(version="v", default={"decision": "APPROVE", "reason": "NONE"}, rules=[r])

    def boom(n):
        raise RuntimeError("x")
    evaluate(rs, boom)  # "nothing ever raises an error"


def test_empty_all_any():
    for when, exp in [({"all": []}, True), ({"any": []}, False), ({"not": {"any": []}}, True)]:
        r = CompiledRule(id="R", priority=1, enabled=True, when=when,
                         then={"decision": "DECLINE", "reason": "NONE", "freeze": False}, stop=False)
        rs = CompiledRuleset(version="v", default={"decision": "APPROVE", "reason": "NONE"}, rules=[r])
        assert (evaluate(rs, lambda n: M)["matched_rules"] == ["R"]) is exp


@pytest.mark.skip(reason="AMBIGUOUS: eq with list fact/value - 'same JSON type' table unclear")
def test_amb_list_eq():
    pass
