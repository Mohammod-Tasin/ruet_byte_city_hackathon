"""Request validation for POST /decide.

Problem Statement §7 (request schema) and §8.4 (error responses).
Returns the FIRST problem found as (400, CODE), or None when the event is valid.
The caller (sequencer) turns a returned error into a 400 that changes no state
and does not take the seq's turn (Problem Statement §8.4).
"""
import re
from datetime import datetime

from .models import EVENT_TYPES

# ---------------------------------------------------------------- constants

RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODES = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}
SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}

# Problem Statement §7.2: timestamps are always YYYY-MM-DDTHH:MM:SS+06:00.
_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00", re.ASCII)
# Problem Statement §7.6: counterparty.first_seen is a YYYY-MM-DD date.
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


class _Err(Exception):
    """Internal carrier for the first validation problem."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- helpers


def _is_int(v) -> bool:
    """bool is a subclass of int in Python (AGENTS.md coding rule 2)."""
    return isinstance(v, int) and not isinstance(v, bool)


def _is_str(v) -> bool:
    return isinstance(v, str)


def _present(ev: dict, key: str):
    """Return the value of key, or raise _Err(MISSING_FIELD) if absent or null.

    "A required field is absent, or present with the value null" (Problem §8.4).
    """
    if key not in ev or ev[key] is None:
        raise _Err("MISSING_FIELD")
    return ev[key]


def _req_str(ev: dict, key: str) -> str:
    v = _present(ev, key)
    if not _is_str(v):
        raise _Err("INVALID_FIELD")
    return v


def _req_int(ev: dict, key: str, *, positive: bool = False) -> int:
    v = _present(ev, key)
    if not _is_int(v):
        raise _Err("INVALID_FIELD")
    if positive and v <= 0:
        raise _Err("INVALID_FIELD")
    return v


def _req_bool(ev: dict, key: str) -> bool:
    v = _present(ev, key)
    if not isinstance(v, bool):
        raise _Err("INVALID_FIELD")
    return v


def _req_enum(ev: dict, key: str, allowed: set) -> str:
    v = _present(ev, key)
    if not _is_str(v) or v not in allowed:
        raise _Err("INVALID_FIELD")
    return v


def _ts_ok(v) -> bool:
    """Exactly YYYY-MM-DDTHH:MM:SS+06:00 and a real date/time."""
    if not _is_str(v) or not _TS_RE.fullmatch(v):
        return False
    try:
        datetime.fromisoformat(v)
    except ValueError:
        return False
    return True


def _req_ts(ev: dict, key: str) -> str:
    v = _present(ev, key)
    if not _ts_ok(v):
        raise _Err("INVALID_FIELD")
    return v


def _block(ev: dict, key: str) -> dict:
    """A nested block: required, an object, and not null."""
    v = _present(ev, key)
    if not isinstance(v, dict):
        raise _Err("INVALID_FIELD")
    return v


def _block_str(blk: dict, key: str) -> str:
    if key not in blk or blk[key] is None:
        raise _Err("MISSING_FIELD")
    if not _is_str(blk[key]):
        raise _Err("INVALID_FIELD")
    return blk[key]


def _block_int(blk: dict, key: str, *, positive: bool = False) -> int:
    if key not in blk or blk[key] is None:
        raise _Err("MISSING_FIELD")
    if not _is_int(blk[key]):
        raise _Err("INVALID_FIELD")
    if positive and blk[key] <= 0:
        raise _Err("INVALID_FIELD")
    return blk[key]


# ---------------------------------------------------------------- envelope


def _check_envelope(ev: dict) -> None:
    _req_str(ev, "session_id")
    _req_int(ev, "seq", positive=True)
    _req_ts(ev, "ts")
    _req_ts(ev, "received_at")


# ---------------------------------------------------------------- blocks


def _check_customer(ev: dict) -> None:
    c = _block(ev, "customer")
    _block_str(c, "id")
    _block_str(c, "segment")
    if c["segment"] not in SEGMENTS:
        raise _Err("INVALID_FIELD")
    _block_str(c, "age_band")
    if c["age_band"] not in AGE_BANDS:
        raise _Err("INVALID_FIELD")
    _block_int(c, "account_age_days")
    _block_int(c, "last_active_days")
    _block_int(c, "avg_monthly_out")  # can be 0, never negative (§7.5)
    if c["avg_monthly_out"] < 0:
        raise _Err("INVALID_FIELD")
    _block_str(c, "home_geo")


def _check_counterparty(ev: dict) -> None:
    c = _block(ev, "counterparty")
    _block_str(c, "account_id")
    _block_str(c, "bank")
    _block_str(c, "name")
    # The KEY is required; the VALUE may be null (Problem §7.6).
    if "first_seen" not in c:
        raise _Err("MISSING_FIELD")
    fs = c["first_seen"]
    if fs is None:
        return
    if not _is_str(fs) or not _DATE_RE.fullmatch(fs):
        raise _Err("INVALID_FIELD")
    try:
        datetime.strptime(fs, "%Y-%m-%d")
    except ValueError:
        raise _Err("INVALID_FIELD")


def _check_beneficiary(ev: dict) -> None:
    b = _block(ev, "beneficiary")
    _block_str(b, "account_id")
    _block_str(b, "bank")
    _block_str(b, "name")


def _check_merchant(ev: dict) -> None:
    m = _block(ev, "merchant")
    _block_str(m, "id")
    _block_str(m, "category")
    _block_str(m, "country")


def _check_config(ev: dict) -> None:
    cfg = _block(ev, "config")
    _req_ts(cfg, "night_start")
    _req_ts(cfg, "night_end")
    _req_int(cfg, "hold_capacity_per_hour")
    _req_int(cfg, "gap_timeout_ms")
    accounts = _present(cfg, "accounts")
    if not isinstance(accounts, list):
        raise _Err("INVALID_FIELD")
    for a in accounts:
        if not isinstance(a, dict):
            raise _Err("INVALID_FIELD")
        _block_str(a, "account_id")
        _block_str(a, "customer_id")
        _block_int(a, "balance")
    # The ruleset itself is well-formed by construction (RL §1.2); do not
    # validate its contents.
    if "rules" not in cfg or cfg["rules"] is None:
        raise _Err("MISSING_FIELD")
    if not isinstance(cfg["rules"], dict):
        raise _Err("INVALID_FIELD")


# ---------------------------------------------------------------- per type

_MONEY_FIELDS = ("account_id", "amount")


def _check_money_common(ev: dict) -> None:
    _req_str(ev, "account_id")
    _req_int(ev, "amount", positive=True)


def _check_type_fields(ev: dict, typ: str) -> None:
    if typ == "SESSION_START":
        _check_config(ev)
    elif typ == "SESSION_END":
        pass
    elif typ == "RULES_UPDATE":
        rules = _present(ev, "rules")
        if not isinstance(rules, dict):
            raise _Err("INVALID_FIELD")
    elif typ == "SIM_SWAP":
        _check_customer(ev)
    elif typ == "LOGIN":
        _check_customer(ev)
        _req_str(ev, "device_id")
        _req_str(ev, "geo")
        _req_bool(ev, "success")
    elif typ == "DEVICE_CHANGE":
        _check_customer(ev)
        _req_str(ev, "old_device_id")
        _req_str(ev, "new_device_id")
    elif typ == "PASSWORD_RESET":
        _check_customer(ev)
        _req_str(ev, "device_id")
        _req_str(ev, "method")
    elif typ == "BENEFICIARY_ADD":
        _check_customer(ev)
        _check_beneficiary(ev)
    elif typ == "BILL_PAY":
        _check_customer(ev)
        _check_money_common(ev)
        _req_str(ev, "biller_category")
    elif typ == "CARD_TXN":
        _check_customer(ev)
        _check_money_common(ev)
        _req_str(ev, "card_id")
        _check_merchant(ev)
        _req_enum(ev, "entry_mode", ENTRY_MODES)
    elif typ == "MFS_CASHOUT":
        _check_customer(ev)
        _check_money_common(ev)
        _req_str(ev, "agent_id")
        _req_str(ev, "geo")
        _check_memo(ev)
    elif typ == "TRANSFER":
        _check_customer(ev)
        _check_money_common(ev)
        _req_enum(ev, "rail", RAILS)
        _req_str(ev, "device_id")
        _req_str(ev, "geo")
        _check_counterparty(ev)
        _check_memo(ev)
    elif typ == "SALARY_CREDIT":
        _check_customer(ev)
        _check_money_common(ev)
        _req_str(ev, "source")
    elif typ == "REMITTANCE_IN":
        _check_customer(ev)
        _check_money_common(ev)
        _req_str(ev, "source_country")
    elif typ == "ANALYST_VERDICT":
        _req_int(ev, "ref_seq", positive=True)
        _req_enum(ev, "verdict", VERDICTS)


def _check_memo(ev: dict) -> None:
    """memo is optional and may be null; if present it must be a string."""
    if "memo" not in ev or ev["memo"] is None:
        return
    if not _is_str(ev["memo"]):
        raise _Err("INVALID_FIELD")


# ---------------------------------------------------------------- entry point


def validate(event: dict, sessions: dict) -> tuple[int, str] | None:
    """Return (400, CODE) for the first problem found, or None if the event is valid.

    `sessions` maps session_id -> Session. It is used for the reference checks
    (UNKNOWN_SESSION, UNKNOWN_ACCOUNT) that need the night's configuration.
    """
    if not isinstance(event, dict):
        return 400, "MALFORMED_JSON"
    try:
        _check_envelope(event)

        # type: a string, but not one of the 15 event types (§7.3).
        typ = _present(event, "type")
        if not _is_str(typ):
            raise _Err("INVALID_FIELD")
        if typ not in EVENT_TYPES:
            raise _Err("UNKNOWN_TYPE")

        _check_type_fields(event, typ)

        # Reference checks need a valid type first.
        _check_refs(event, typ, sessions)
    except _Err as e:
        return 400, e.code
    return None


def _check_refs(event: dict, typ: str, sessions: dict) -> None:
    """UNKNOWN_SESSION and UNKNOWN_ACCOUNT (Problem Statement §8.4).

    A SESSION_START creates the session, so it is never an unknown session.
    """
    sid = event.get("session_id")
    if typ == "SESSION_START":
        return
    session = sessions.get(sid) if isinstance(sessions, dict) else None
    if session is None:
        raise _Err("UNKNOWN_SESSION")

    config = getattr(session, "config", None) or {}
    accounts = config.get("accounts") if isinstance(config, dict) else None
    known = set()
    if isinstance(accounts, list):
        for a in accounts:
            if isinstance(a, dict) and isinstance(a.get("account_id"), str):
                known.add(a["account_id"])

    if typ in ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY",
               "SALARY_CREDIT", "REMITTANCE_IN"):
        acc = event.get("account_id")
        if isinstance(acc, str) and acc not in known:
            raise _Err("UNKNOWN_ACCOUNT")

    # On INTERNAL the counterparty is another A- account of the night.
    if typ == "TRANSFER" and event.get("rail") == "INTERNAL":
        cp = event.get("counterparty")
        if isinstance(cp, dict):
            cp_acc = cp.get("account_id")
            if isinstance(cp_acc, str) and cp_acc not in known:
                raise _Err("UNKNOWN_ACCOUNT")
