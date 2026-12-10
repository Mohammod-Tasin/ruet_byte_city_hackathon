from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta

EVENT_TYPES = {
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN",
    "MFS_CASHOUT", "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT",
    "SESSION_END", "SESSION_START", "SIM_SWAP", "TRANSFER",
}
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}


class _Missing:
    def __repr__(self): return "MISSING"
    def __bool__(self): return False


MISSING = _Missing()  # unique sentinel: fact has no value
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
DHAKA = timezone(timedelta(hours=6))


def parse_ts(s: str) -> datetime:
    """'YYYY-MM-DDTHH:MM:SS+06:00' -> aware datetime."""
    return datetime.fromisoformat(s)


@dataclass
class CompiledRule:
    id: str
    priority: int
    enabled: bool
    when: object          # compiled condition tree (shape owned by compiler/rules)
    then: dict            # decision, reason, freeze
    stop: bool


@dataclass
class CompiledRuleset:
    version: str
    default: dict         # decision, reason
    rules: list = field(default_factory=list)  # sorted by (priority, id codepoint)
    next_retry: float = 0.0  # time.monotonic() before which LLM retries of pending rules are skipped
    pending: list = field(default_factory=list)  # [{id, priority, enabled, text}] not compiled yet (LLM quota/network)
