"""Rule engine: evaluate a compiled ruleset against the facts of one event.

Rule Language §1.3-1.4: every condition is exactly true or false, never raises.
Problem Statement §10.2 step 4, DECISIONS.md 1-3.
"""
import unicodedata
from typing import Any, Callable

from .models import CompiledRuleset, MISSING

# DECISIONS.md 1: the most severe decision among the matched rules wins.
_SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def _is_int(v) -> bool:
    """bool is a subclass of int; a number check must exclude it (AGENTS.md rule 2)."""
    return isinstance(v, int) and not isinstance(v, bool)


def _missing(v) -> bool:
    """The fact has no value: the sentinel or null."""
    return v is MISSING or v is None


def _norm(s: str) -> str:
    """NFC-normalize and lower-case both sides of contains_any."""
    return unicodedata.normalize("NFC", s).lower()


# ---------------------------------------------------------------- conditions


def _leaf(fact: str, op: str, value: Any, lookup: Callable[[str], Any]) -> bool:
    """One comparison. Exactly true or false; never raises."""
    try:
        f = lookup(fact)
    except Exception:
        return False

    if op == "is_missing":
        return _missing(f)

    # Every other operator: a missing/null fact is false (RL §1.4).
    if _missing(f):
        return False

    if op in ("eq", "neq"):
        if value is None:
            return False  # RL §1.4: a null value is no type; only is_missing tests null
        # Same JSON type required: bool != int, int != str.
        if isinstance(f, bool) != isinstance(value, bool):
            return False
        if isinstance(f, int) and isinstance(value, int) and not isinstance(f, bool):
            same = f == value
        elif isinstance(f, bool) and isinstance(value, bool):
            same = f == value
        elif isinstance(f, str) and isinstance(value, str):
            same = f == value  # strings compare exactly: case-sensitive, no trimming
        elif isinstance(f, (int, float)) and isinstance(value, (int, float)) \
                and not isinstance(f, bool) and not isinstance(value, bool):
            same = f == value
        elif f is None or value is None:
            same = f is value
        else:
            return False  # different types never equal
        return same if op == "eq" else not same

    if op in ("gt", "gte", "lt", "lte"):
        if not (_is_int(f) and _is_int(value)):
            return False
        if op == "gt":
            return f > value
        if op == "gte":
            return f >= value
        if op == "lt":
            return f < value
        return f <= value

    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        if not value:
            return op == "not_in"  # empty array: in is false, not_in is true
        # RL §1.4: the leaf is false if the fact is of a type the operator or
        # value does not accept. The fact's type must match an element's type.
        if not any(_same_json_type(f, e) for e in value):
            return False
        hit = any(_json_equal(f, e) for e in value)
        return hit if op == "in" else not hit

    if op == "contains_any":
        if not isinstance(f, str):
            return False
        if not isinstance(value, list):
            return False
        nf = _norm(f)
        return any(isinstance(e, str) and _norm(e) in nf for e in value)

    return False  # unknown operator: a leaf is false, never an error


def _same_json_type(a, b) -> bool:
    """Do a and b have the same JSON type? Booleans are not numbers."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool)
    if isinstance(a, str) or isinstance(b, str):
        return isinstance(a, str) and isinstance(b, str)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return True
    return False


def _json_equal(a, b) -> bool:
    """Equality with strict JSON types: an element of another type never equals."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, bool):
        return a == b
    if isinstance(a, int) and isinstance(b, int):
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if isinstance(a, float) and isinstance(b, float):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return False


def _cond(c, lookup: Callable[[str], Any]) -> bool:
    """Evaluate a condition tree. Exactly true or false."""
    try:
        if not isinstance(c, dict):
            return False
        if "all" in c:
            kids = c["all"]
            if not isinstance(kids, list):
                return False
            return all(_cond(k, lookup) for k in kids)  # empty all is true
        if "any" in c:
            kids = c["any"]
            if not isinstance(kids, list):
                return False
            return any(_cond(k, lookup) for k in kids)  # empty any is false
        if "not" in c:
            return not _cond(c["not"], lookup)
        return _leaf(c.get("fact"), c.get("op"), c.get("value"), lookup)
    except Exception:
        return False  # a leaf is exactly true or false; nothing ever raises


# ---------------------------------------------------------------- facts


def _leaf_names(c, out: list) -> None:
    """Append the fact names of every leaf of a condition tree, in order."""
    if not isinstance(c, dict):
        return
    if "all" in c and isinstance(c["all"], list):
        for k in c["all"]:
            _leaf_names(k, out)
        return
    if "any" in c and isinstance(c["any"], list):
        for k in c["any"]:
            _leaf_names(k, out)
        return
    if "not" in c:
        _leaf_names(c["not"], out)
        return
    name = c.get("fact")
    if isinstance(name, str) and name:
        out.append(name)


def fact_names(rs: CompiledRuleset) -> list[str]:
    """Leaf facts of ENABLED rules, first-appearance order, no duplicates."""
    out: list[str] = []
    seen: set[str] = set()
    for rule in rs.rules:
        if not rule.enabled:
            continue
        leaves: list[str] = []
        _leaf_names(rule.when, leaves)
        for name in leaves:
            if name not in seen:
                seen.add(name)
                out.append(name)
    return out


# ---------------------------------------------------------------- evaluation


def evaluate(rs: CompiledRuleset, lookup: Callable[[str], Any]) -> dict:
    """-> {decision, reason_codes, matched_rules, freeze}.

    DECISIONS.md 1-3. `rs.rules` is already sorted by (priority, id).
    """
    cache: dict = {}

    def cached(name: str) -> Any:
        if name not in cache:
            try:
                cache[name] = lookup(name)
            except Exception:
                cache[name] = MISSING
        return cache[name]

    matched: list[str] = []
    decisions: list[str] = []
    reasons: list[str] = []
    freeze = False

    for rule in rs.rules:
        if not rule.enabled:
            continue
        if not _cond(rule.when, cached):
            continue
        matched.append(rule.id)
        decision = rule.then.get("decision")
        reason = rule.then.get("reason")
        decisions.append(decision)
        if reason is not None and reason not in reasons:
            reasons.append(reason)
        if rule.then.get("freeze") is True and decision == "DECLINE":
            freeze = True
        if rule.stop:
            break

    if not matched:
        default = rs.default or {}
        return {"decision": default.get("decision", "APPROVE"),
                "reason_codes": [default.get("reason", "NONE")],
                "matched_rules": [],
                "freeze": False}

    # DECISIONS.md 1: the most severe decision among the matched rules wins.
    decision = max(decisions, key=lambda d: _SEVERITY.get(d, 0))
    # DECISIONS.md 2: reasons in evaluation order, duplicates removed; NONE dropped
    # when any other reason is present.
    codes = [r for r in reasons if r != "NONE"] or reasons or ["NONE"]
    return {"decision": decision, "reason_codes": codes,
            "matched_rules": matched, "freeze": freeze}
