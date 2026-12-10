import asyncio
from dataclasses import dataclass, field
from .models import CompiledRuleset


@dataclass
class Session:
    session_id: str
    config: dict
    ruleset: CompiledRuleset | None = None
    default: dict = field(default_factory=lambda: {"decision": "APPROVE", "reason": "NONE"})
    balances: dict = field(default_factory=dict)      # account_id -> available balance
    frozen: set = field(default_factory=set)
    holds: dict = field(default_factory=dict)         # seq -> {account_id, amount, to_account|None, open}
    history: list = field(default_factory=list)       # valid processed events, seq order
    responses: dict = field(default_factory=dict)     # seq -> (status, body, payload)
    next_seq: int = 1
    given_up: set = field(default_factory=set)
    hold_used: dict = field(default_factory=dict)     # "YYYY-MM-DDTHH" (Dhaka) -> count
    confirmed_fraud: set = field(default_factory=set)
    beneficiary_adds: list = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


SESSIONS: dict[str, Session] = {}
