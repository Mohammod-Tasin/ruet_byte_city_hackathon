from typing import Callable, Any
from .models import CompiledRuleset


def fact_names(rs: CompiledRuleset) -> list[str]:
    """[teammate C] Leaf facts of ENABLED rules, first-appearance order."""
    return []


def evaluate(rs: CompiledRuleset, lookup: Callable[[str], Any]) -> dict:
    """[teammate C] -> {decision, reason_codes, matched_rules, freeze}"""
    return {"decision": rs.default["decision"], "reason_codes": [rs.default["reason"]],
            "matched_rules": [], "freeze": False}
