from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import chain
from typing import Any, Callable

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


def _typed_key(val: Any) -> tuple[type, Any]:
    return (type(val), val)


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


def _pred_login_failed(ev: dict) -> bool:
    return _walk(ev, ("success",)) is False


def _pred_login_succeeded(ev: dict) -> bool:
    return _walk(ev, ("success",)) is True


def _pred_amt_gte_10000(ev: dict) -> bool:
    amt = _walk(ev, ("amount",))
    return _is_int(amt) and amt >= 10000


def _pred_amt_lte_100(ev: dict) -> bool:
    amt = _walk(ev, ("amount",))
    return _is_int(amt) and amt <= 100


def _pred_cp_first_seen_missing(ev: dict) -> bool:
    return _walk(ev, ("counterparty", "first_seen")) is MISSING


@dataclass(frozen=True)
class _FeatureSpec:
    event_types: frozenset[str]
    key_path: tuple[str, ...]
    window_mins: int | None
    include_current: bool
    agg: str  # "count" | "sum" | "max" | "distinct" | "mins_since" | "last_field"
    field_path: tuple[str, ...] = ()
    pred: Callable[[dict], bool] | None = None


def _build_features() -> dict[str, _FeatureSpec]:
    specs: dict[str, _FeatureSpec] = {
        "f.agents_90m": _FeatureSpec(
            frozenset({"MFS_CASHOUT"}), ("account_id",), 90, True, "distinct", ("agent_id",)
        ),
        "f.bills_20m": _FeatureSpec(
            frozenset({"BILL_PAY"}), ("account_id",), 20, False, "count"
        ),
        "f.card_30m": _FeatureSpec(
            frozenset({"CARD_TXN"}), ("card_id",), 30, False, "count"
        ),
        "f.card_cnt_5m": _FeatureSpec(
            frozenset({"CARD_TXN"}), ("card_id",), 5, False, "count"
        ),
        "f.card_count_10m": _FeatureSpec(
            frozenset({"CARD_TXN"}), ("card_id",), 10, False, "count"
        ),
        "f.card_max_120m": _FeatureSpec(
            frozenset({"CARD_TXN"}), ("card_id",), 120, True, "max", ("amount",)
        ),
        "f.card_max_30m": _FeatureSpec(
            frozenset({"CARD_TXN"}), ("card_id",), 30, False, "max", ("amount",)
        ),
        "f.card_txn_15m": _FeatureSpec(
            frozenset({"CARD_TXN"}), ("card_id",), 15, False, "count"
        ),
        "f.cash_count_60m": _FeatureSpec(
            frozenset({"MFS_CASHOUT"}), ("customer", "id"), 60, False, "count"
        ),
        "f.cash_max_45m": _FeatureSpec(
            frozenset({"MFS_CASHOUT"}), ("account_id",), 45, False, "max", ("amount",)
        ),
        "f.cashouts_10m": _FeatureSpec(
            frozenset({"MFS_CASHOUT"}), ("account_id",), 10, False, "count"
        ),
        "f.cp_senders_30m": _FeatureSpec(
            frozenset({"TRANSFER"}), ("counterparty", "account_id"), 30, True, "distinct", ("account_id",)
        ),
        "f.cust_amt_60m": _FeatureSpec(
            frozenset({"TRANSFER", "LOGIN"}), ("customer", "id"), 60, False, "sum", ("amount",)
        ),
        "f.dev_big_60m": _FeatureSpec(
            frozenset({"TRANSFER", "MFS_CASHOUT"}), ("device_id",), 60, False, "count", (), _pred_amt_gte_10000
        ),
        "f.dev_fail_30m": _FeatureSpec(
            frozenset({"LOGIN"}), ("device_id",), 30, False, "count", (), _pred_login_failed
        ),
        "f.dev_people_60m": _FeatureSpec(
            frozenset({"LOGIN", "TRANSFER"}), ("device_id",), 60, False, "distinct", ("customer", "id")
        ),
        "f.devices_60m": _FeatureSpec(
            frozenset({"LOGIN"}), ("customer", "id"), 60, False, "distinct", ("device_id",)
        ),
        "f.failed_25m": _FeatureSpec(
            frozenset({"LOGIN"}), ("customer", "id"), 25, False, "count", (), _pred_login_failed
        ),
        "f.last_memo": _FeatureSpec(
            frozenset({"TRANSFER"}), ("account_id",), None, False, "last_field", ("memo",)
        ),
        "f.last_out_memo": _FeatureSpec(
            frozenset({"TRANSFER", "MFS_CASHOUT"}), ("account_id",), None, False, "last_field", ("memo",)
        ),
        "f.last_reset_method": _FeatureSpec(
            frozenset({"PASSWORD_RESET"}), ("customer", "id"), None, False, "last_field", ("method",)
        ),
        "f.mins_since_device_change": _FeatureSpec(
            frozenset({"DEVICE_CHANGE"}), ("customer", "id"), None, False, "mins_since"
        ),
        "f.mins_since_fail": _FeatureSpec(
            frozenset({"LOGIN"}), ("customer", "id"), None, False, "mins_since", (), _pred_login_failed
        ),
        "f.mins_since_login": _FeatureSpec(
            frozenset({"LOGIN"}), ("customer", "id"), None, False, "mins_since", (), _pred_login_succeeded
        ),
        "f.mins_since_out": _FeatureSpec(
            _OUT_TYPES, ("account_id",), None, False, "mins_since"
        ),
        "f.mins_since_reset": _FeatureSpec(
            frozenset({"PASSWORD_RESET"}), ("customer", "id"), None, False, "mins_since"
        ),
        "f.mins_since_sim_swap": _FeatureSpec(
            frozenset({"SIM_SWAP"}), ("customer", "id"), None, False, "mins_since"
        ),
        "f.new_device": _FeatureSpec(
            frozenset({"DEVICE_CHANGE"}), ("customer", "id"), None, False, "last_field", ("new_device_id",)
        ),
        "f.out_cnt_60m": _FeatureSpec(
            _OUT_TYPES, ("account_id",), 60, False, "count"
        ),
        "f.out_new_sum_90m": _FeatureSpec(
            frozenset({"TRANSFER"}), ("account_id",), 90, False, "sum", ("amount",), _pred_cp_first_seen_missing
        ),
        "f.out_sum_30m_inc": _FeatureSpec(
            _OUT_TYPES, ("account_id",), 30, True, "sum", ("amount",)
        ),
        "f.payers_60m": _FeatureSpec(
            frozenset({"TRANSFER"}), ("counterparty", "account_id"), 60, False, "distinct", ("account_id",)
        ),
        "f.senders_15m": _FeatureSpec(
            frozenset({"TRANSFER"}), ("counterparty", "account_id"), 15, True, "distinct", ("account_id",)
        ),
        "f.senders_to_cp_60m": _FeatureSpec(
            frozenset({"TRANSFER"}), ("counterparty", "account_id"), 60, True, "distinct", ("account_id",)
        ),
        "f.small_card_10m": _FeatureSpec(
            frozenset({"CARD_TXN"}), ("card_id",), 10, False, "count", (), _pred_amt_lte_100
        ),
        "f.tr_max_60m": _FeatureSpec(
            frozenset({"TRANSFER"}), ("account_id",), 60, False, "max", ("amount",)
        ),
    }

    for n in (20, 30, 45, 60):
        specs[f"f.failed_logins_{n}m"] = _FeatureSpec(
            frozenset({"LOGIN"}), ("customer", "id"), n, False, "count", (), _pred_login_failed
        )

    for n in (10, 15, 20, 25, 30):
        specs[f"f.out_count_{n}m"] = _FeatureSpec(
            _OUT_TYPES, ("account_id",), n, False, "count"
        )

    for n in (15, 30, 60, 90):
        specs[f"f.out_sum_{n}m"] = _FeatureSpec(
            _OUT_TYPES, ("account_id",), n, False, "sum", ("amount",)
        )

    return specs


_FEATURES: dict[str, _FeatureSpec] = _build_features()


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


def _eval_feature(spec: _FeatureSpec, event: dict, session: Session) -> Any:
    key_val = _walk(event, spec.key_path)
    if key_val is MISSING:
        return MISSING

    cur_ts = _event_ts(event)
    if "ts" in event and cur_ts is None:
        return MISSING
    if cur_ts is None and (spec.window_mins is not None or spec.agg == "mins_since"):
        return MISSING

    lower_ts = (cur_ts - timedelta(minutes=spec.window_mins)) if (cur_ts is not None and spec.window_mins is not None) else None

    history = session.history if isinstance(session.history, list) else []
    candidates = chain(history, (event,)) if spec.include_current else history

    count = 0
    total = 0
    best: Any = MISSING
    seen: set[tuple[type, Any]] = set()
    latest_ts: datetime | None = None
    matched_last: list[tuple[datetime | None, int, dict]] = []

    for idx, cand in enumerate(candidates):
        if not isinstance(cand, dict):
            continue
        if cand.get("type") not in spec.event_types:
            continue
        if not _same_val(_walk(cand, spec.key_path), key_val):
            continue

        if spec.window_mins is not None:
            cand_ts = _event_ts(cand)
            if cand_ts is None or lower_ts is None or cur_ts is None:
                continue
            if cand_ts < lower_ts or cand_ts > cur_ts:
                continue
        elif spec.agg == "mins_since":
            cand_ts = _event_ts(cand)
            if cand_ts is None or cur_ts is None or cand_ts > cur_ts:
                continue
        else:
            cand_ts = _event_ts(cand)
            if cur_ts is not None and cand_ts is not None and cand_ts > cur_ts:
                continue

        if spec.pred is not None and not spec.pred(cand):
            continue

        if spec.agg == "count":
            count += 1
        elif spec.agg == "sum":
            val = _walk(cand, spec.field_path)
            if _is_int(val):
                total += val
        elif spec.agg == "max":
            val = _walk(cand, spec.field_path)
            if _is_int(val) and (best is MISSING or val > best):
                best = val
        elif spec.agg == "distinct":
            val = _walk(cand, spec.field_path)
            if val is not MISSING:
                seen.add(_typed_key(val))
        elif spec.agg == "mins_since":
            if latest_ts is None or cand_ts >= latest_ts:  # type: ignore[operator]
                latest_ts = cand_ts
        elif spec.agg == "last_field":
            matched_last.append((cand_ts, idx, cand))

    if spec.agg == "count":
        return count
    if spec.agg == "sum":
        return total
    if spec.agg == "max":
        return best
    if spec.agg == "distinct":
        return len(seen)
    if spec.agg == "mins_since":
        if latest_ts is None or cur_ts is None:
            return MISSING
        return _mins_floor(cur_ts, latest_ts)
    if spec.agg == "last_field":
        if not matched_last:
            return MISSING
        if all(item[0] is not None for item in matched_last):
            latest_ev = max(matched_last, key=lambda item: (item[0], item[1]))[2]  # type: ignore[arg-type, return-value]
        else:
            latest_ev = matched_last[-1][2]
        return _walk(latest_ev, spec.field_path)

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
        spec = _FEATURES.get(name)
        if spec is not None:
            return _eval_feature(spec, event, session)
        return MISSING
    except Exception:
        return MISSING
