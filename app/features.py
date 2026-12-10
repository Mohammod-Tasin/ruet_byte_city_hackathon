from datetime import date, datetime, timedelta
from itertools import chain
from typing import Any

from .models import DHAKA, MISSING, MONEY_OUT, parse_ts
from .session import Session

_ONE_MINUTE = timedelta(minutes=1)
_GEO_MONEY_OUT = frozenset({"TRANSFER", "MFS_CASHOUT"})
_OUT_TYPES = frozenset(MONEY_OUT)


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _walk(obj: Any, path: tuple[str, ...]) -> Any:
    if not path:
        return MISSING
    cur = obj
    for part in path:
        if not part or not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    if not isinstance(cur, (str, int, float, bool)):
        return MISSING
    return cur


def _same_val(a: Any, b: Any) -> bool:
    if a is MISSING or b is MISSING:
        return False
    return type(a) is type(b) and a == b


def _event_ts(ev: Any) -> datetime | None:
    if not isinstance(ev, dict):
        return None
    raw = ev.get("ts")
    if not isinstance(raw, str):
        return None
    try:
        dt = parse_ts(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt


def _mins_floor(cur_ts: datetime, past_ts: datetime) -> int:
    return (cur_ts - past_ts) // _ONE_MINUTE


def _eval_builtin(name: str, event: dict, session: Session) -> Any:
    ev_type = event.get("type")

    if name == "account.balance":
        if ev_type not in _OUT_TYPES:
            return MISSING
        acc_id = _walk(event, ("account_id",))
        if acc_id is MISSING or not isinstance(session.balances, dict) or acc_id not in session.balances:
            return MISSING
        bal = session.balances[acc_id]
        return bal if _is_int(bal) else MISSING

    if name == "txn.hour":
        if ev_type not in _OUT_TYPES:
            return MISSING
        dt = _event_ts(event)
        if dt is None:
            return MISSING
        return dt.astimezone(DHAKA).hour

    if name == "txn.geo_is_home":
        if ev_type not in _GEO_MONEY_OUT:
            return MISSING
        geo = _walk(event, ("geo",))
        home_geo = _walk(event, ("customer", "home_geo"))
        if not isinstance(geo, str) or not isinstance(home_geo, str):
            return MISSING
        return geo == home_geo

    if name == "txn.amount_pct_of_monthly_avg":
        if ev_type not in _OUT_TYPES:
            return MISSING
        amt = _walk(event, ("amount",))
        avg = _walk(event, ("customer", "avg_monthly_out"))
        if not _is_int(amt) or not _is_int(avg):
            return MISSING
        return (amt * 100) // max(1, avg)

    if name == "counterparty.is_new":
        if ev_type != "TRANSFER":
            return MISSING
        cp = event.get("counterparty")
        if not isinstance(cp, dict) or "first_seen" not in cp:
            return MISSING
        fs = cp["first_seen"]
        if fs is None:
            return True
        if isinstance(fs, str):
            return False
        return MISSING

    if name == "counterparty.first_seen_days":
        if ev_type != "TRANSFER":
            return MISSING
        fs = _walk(event, ("counterparty", "first_seen"))
        if not isinstance(fs, str) or len(fs) != 10 or fs[4] != "-" or fs[7] != "-":
            return MISSING
        try:
            fs_date = date.fromisoformat(fs)
        except ValueError:
            return MISSING
        dt = _event_ts(event)
        if dt is None:
            return MISSING
        ev_date = dt.astimezone(DHAKA).date()
        return (ev_date - fs_date).days

    if name == "counterparty.confirmed_fraud":
        if ev_type != "TRANSFER":
            return MISSING
        cp_acc = _walk(event, ("counterparty", "account_id"))
        if cp_acc is MISSING or session.confirmed_fraud is None:
            return MISSING
        if isinstance(cp_acc, str) and isinstance(session.confirmed_fraud, (set, frozenset, dict)):
            return cp_acc in session.confirmed_fraud
        return any(_same_val(cp_acc, x) for x in session.confirmed_fraud)

    if name == "counterparty.mins_since_beneficiary_add":
        if ev_type != "TRANSFER":
            return MISSING
        cust_id = _walk(event, ("customer", "id"))
        cp_acc = _walk(event, ("counterparty", "account_id"))
        cur_ts = _event_ts(event)
        if cust_id is MISSING or cp_acc is MISSING or cur_ts is None:
            return MISSING
        history = session.history if isinstance(session.history, list) else []
        extra_adds = session.beneficiary_adds if isinstance(getattr(session, "beneficiary_adds", None), list) else []
        latest_ts: datetime | None = None
        for h in chain(history, extra_adds):
            if not isinstance(h, dict) or h.get("type") != "BENEFICIARY_ADD":
                continue
            if not _same_val(_walk(h, ("customer", "id")), cust_id):
                continue
            if not _same_val(_walk(h, ("beneficiary", "account_id")), cp_acc):
                continue
            h_ts = _event_ts(h)
            if h_ts is None or h_ts > cur_ts:
                continue
            if latest_ts is None or h_ts >= latest_ts:
                latest_ts = h_ts
        if latest_ts is None:
            return MISSING
        return _mins_floor(cur_ts, latest_ts)

    return MISSING


_BUILTINS = frozenset({
    "account.balance",
    "txn.hour",
    "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new",
    "counterparty.first_seen_days",
    "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
})


def get_fact(name: str, event: dict, session: Session) -> Any:
    """Value of fact `name` for this event, or MISSING. Never raises."""
    try:
        if not isinstance(name, str) or not isinstance(event, dict) or session is None:
            return MISSING
        if name.startswith("event."):
            sub = name[6:]
            if not sub:
                return MISSING
            return _walk(event, tuple(sub.split(".")))
        if name in _BUILTINS:
            return _eval_builtin(name, event, session)
        return MISSING
    except Exception:
        return MISSING
