"""Independent oracle for Night Watch facts (RL s1.5, s1.6, s2). Stdlib only.

get(name, event, history, state) -> value, or MISSING.
  event   : the current event (dict).
  history : list of prior valid processed events, seq order, current excluded.
  state   : dict. Read: state["balances"][account_id] = available balance just before this event.
            Nothing else is read (confirmed_fraud is derived from history: FRAUD ANALYST_VERDICT whose
            ref_seq names a TRANSFER that is in history).
Never raises.
"""
import json
from datetime import datetime, timedelta, timezone

MISSING = object()
DHAKA = timezone(timedelta(hours=6))
MONEY_OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")


def _num(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _path(obj, path):
    """Dotted lookup. null/absent -> MISSING; traversing a list -> MISSING."""
    cur = obj
    for p in path.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return MISSING
        cur = cur[p]
    return MISSING if cur is None else cur


def _k(v):
    """Type-strict hashable identity of a value (1, True, "1" all differ); None for missing."""
    if v is MISSING or v is None:
        return None
    return (type(v).__name__, json.dumps(v, sort_keys=True))


def _ts(e):
    try:
        d = datetime.fromisoformat(e["ts"])
        return d if d.tzinfo else d.replace(tzinfo=DHAKA)
    except Exception:
        return None


def _amt_ok(e, pred):
    a = _path(e, "amount")
    return _num(a) and pred(a)


# ---- feature table -------------------------------------------------------------
# name -> (kind, types, key, window_min, include_current, filter, field)
# kind: count | distinct | sum | max | last | since
def _succ(v):
    return lambda e: _path(e, "success") is v


def _first_seen_null(e):
    return _path(e, "counterparty.first_seen") is MISSING


_OUT = MONEY_OUT
F = {
    "f.agents_90m": ("distinct", ("MFS_CASHOUT",), "account_id", 90, True, None, "agent_id"),
    "f.bills_20m": ("count", ("BILL_PAY",), "account_id", 20, False, None, None),
    "f.card_30m": ("count", ("CARD_TXN",), "card_id", 30, False, None, None),
    "f.card_cnt_5m": ("count", ("CARD_TXN",), "card_id", 5, False, None, None),
    "f.card_count_10m": ("count", ("CARD_TXN",), "card_id", 10, False, None, None),
    "f.card_max_120m": ("max", ("CARD_TXN",), "card_id", 120, True, None, "amount"),
    "f.card_max_30m": ("max", ("CARD_TXN",), "card_id", 30, False, None, "amount"),
    "f.card_txn_15m": ("count", ("CARD_TXN",), "card_id", 15, False, None, None),
    "f.cash_count_60m": ("count", ("MFS_CASHOUT",), "customer.id", 60, False, None, None),
    "f.cash_max_45m": ("max", ("MFS_CASHOUT",), "account_id", 45, False, None, "amount"),
    "f.cashouts_10m": ("count", ("MFS_CASHOUT",), "account_id", 10, False, None, None),
    "f.cp_senders_30m": ("distinct", ("TRANSFER",), "counterparty.account_id", 30, True, None, "account_id"),
    "f.cust_amt_60m": ("sum", ("TRANSFER", "LOGIN"), "customer.id", 60, False, None, "amount"),
    "f.dev_big_60m": ("count", ("TRANSFER", "MFS_CASHOUT"), "device_id", 60, False,
                      lambda e: _amt_ok(e, lambda a: a >= 10000), None),
    "f.dev_fail_30m": ("count", ("LOGIN",), "device_id", 30, False, _succ(False), None),
    "f.dev_people_60m": ("distinct", ("LOGIN", "TRANSFER"), "device_id", 60, False, None, "customer.id"),
    "f.devices_60m": ("distinct", ("LOGIN",), "customer.id", 60, False, None, "device_id"),
    "f.failed_25m": ("count", ("LOGIN",), "customer.id", 25, False, _succ(False), None),
    "f.last_memo": ("last", ("TRANSFER",), "account_id", None, False, None, "memo"),
    "f.last_out_memo": ("last", ("TRANSFER", "MFS_CASHOUT"), "account_id", None, False, None, "memo"),
    "f.last_reset_method": ("last", ("PASSWORD_RESET",), "customer.id", None, False, None, "method"),
    "f.mins_since_device_change": ("since", ("DEVICE_CHANGE",), "customer.id", None, False, None, None),
    "f.mins_since_fail": ("since", ("LOGIN",), "customer.id", None, False, _succ(False), None),
    "f.mins_since_login": ("since", ("LOGIN",), "customer.id", None, False, _succ(True), None),
    "f.mins_since_out": ("since", _OUT, "account_id", None, False, None, None),
    "f.mins_since_reset": ("since", ("PASSWORD_RESET",), "customer.id", None, False, None, None),
    "f.mins_since_sim_swap": ("since", ("SIM_SWAP",), "customer.id", None, False, None, None),
    "f.new_device": ("last", ("DEVICE_CHANGE",), "customer.id", None, False, None, "new_device_id"),
    "f.out_cnt_60m": ("count", _OUT, "account_id", 60, False, None, None),
    "f.out_new_sum_90m": ("sum", ("TRANSFER",), "account_id", 90, False, _first_seen_null, "amount"),
    "f.out_sum_30m_inc": ("sum", _OUT, "account_id", 30, True, None, "amount"),
    "f.payers_60m": ("distinct", ("TRANSFER",), "counterparty.account_id", 60, False, None, "account_id"),
    "f.senders_15m": ("distinct", ("TRANSFER",), "counterparty.account_id", 15, True, None, "account_id"),
    "f.senders_to_cp_60m": ("distinct", ("TRANSFER",), "counterparty.account_id", 60, True, None, "account_id"),
    "f.small_card_10m": ("count", ("CARD_TXN",), "card_id", 10, False,
                         lambda e: _amt_ok(e, lambda a: a <= 100), None),
    "f.tr_max_60m": ("max", ("TRANSFER",), "account_id", 60, False, None, "amount"),
}
for _n in (20, 30, 45, 60):
    F[f"f.failed_logins_{_n}m"] = ("count", ("LOGIN",), "customer.id", _n, False, _succ(False), None)
for _n in (10, 15, 20, 25, 30):
    F[f"f.out_count_{_n}m"] = ("count", _OUT, "account_id", _n, False, None, None)
for _n in (15, 30, 60, 90):
    F[f"f.out_sum_{_n}m"] = ("sum", _OUT, "account_id", _n, False, None, "amount")


def _feature(spec, event, history):
    kind, types, key, win, inc, flt, field = spec
    ck = _k(_path(event, key))
    t = _ts(event)
    if ck is None or t is None:
        return MISSING

    def qual(e):  # right type, same key, filter ok
        return (e.get("type") in types and _k(_path(e, key)) == ck and (flt is None or flt(e)))

    pool = []  # (ts, idx, event) of qualifying earlier events
    for i, e in enumerate(history):
        if not isinstance(e, dict) or not qual(e):
            continue
        pt = _ts(e)
        if pt is None:
            continue
        pool.append((pt, i, e))

    if kind in ("last", "since"):
        if not pool:
            return MISSING
        pt, _, e = max(pool, key=lambda x: (x[0], x[1]))
        if kind == "since":
            return int((t - pt).total_seconds() // 60)
        v = _path(e, field)
        return MISSING if v is MISSING else v

    lo = t - timedelta(minutes=win)
    evs = [e for pt, _, e in pool if lo <= pt <= t]
    if inc and isinstance(event, dict) and qual(event):
        evs.append(event)

    if kind == "count":
        return len(evs)
    if kind == "distinct":
        return len({_k(_path(e, field)) for e in evs} - {None})
    amts = [_path(e, "amount") for e in evs]
    amts = [a for a in amts if _num(a)]
    if kind == "sum":
        return sum(amts)
    return max(amts) if amts else MISSING  # max


def _builtin(name, event, history, state):
    typ = event.get("type")
    out = typ in MONEY_OUT
    if name == "account.balance":
        if not out:
            return MISSING
        b = (state.get("balances") or {}).get(event.get("account_id"), MISSING)
        return b if _num(b) else MISSING
    if name == "txn.hour":
        t = _ts(event)
        return t.astimezone(DHAKA).hour if out and t else MISSING
    if name == "txn.geo_is_home":
        g, h = _path(event, "geo"), _path(event, "customer.home_geo")
        if not out or g is MISSING or h is MISSING:
            return MISSING
        return g == h
    if name == "txn.amount_pct_of_monthly_avg":
        a, m = _path(event, "amount"), _path(event, "customer.avg_monthly_out")
        if not out or not _num(a) or not _num(m):
            return MISSING
        return a * 100 // max(1, m)
    if not name.startswith("counterparty.") or typ != "TRANSFER":
        return MISSING
    cp = _path(event, "counterparty.account_id")
    if name == "counterparty.is_new":
        return _path(event, "counterparty.first_seen") is MISSING
    if name == "counterparty.first_seen_days":
        fs, t = _path(event, "counterparty.first_seen"), _ts(event)
        if fs is MISSING or t is None:
            return MISSING
        try:
            d = datetime.fromisoformat(str(fs)[:10]).date()
        except Exception:
            return MISSING
        return (t.astimezone(DHAKA).date() - d).days
    if name == "counterparty.confirmed_fraud":
        if cp is MISSING:
            return MISSING
        by_seq = {e.get("seq"): e for e in history if isinstance(e, dict)}
        for e in history:
            if e.get("type") == "ANALYST_VERDICT" and e.get("verdict") == "FRAUD":
                r = by_seq.get(e.get("ref_seq"))
                if r and r.get("type") == "TRANSFER" and _path(r, "counterparty.account_id") == cp:
                    return True
        return False
    if name == "counterparty.mins_since_beneficiary_add":
        cid, t = _path(event, "customer.id"), _ts(event)
        if cp is MISSING or cid is MISSING or t is None:
            return MISSING
        best = None
        for e in history:
            if (e.get("type") == "BENEFICIARY_ADD" and _path(e, "customer.id") == cid
                    and _path(e, "beneficiary.account_id") == cp):
                pt = _ts(e)
                if pt and (best is None or pt >= best):
                    best = pt
        return MISSING if best is None else int((t - best).total_seconds() // 60)
    return MISSING


def get(name, event, history, state):
    try:
        if not isinstance(name, str) or not isinstance(event, dict):
            return MISSING
        if name.startswith("event."):
            return _path(event, name[6:])
        if name.startswith("f."):
            spec = F.get(name)
            return MISSING if spec is None else _feature(spec, event, list(history))
        return _builtin(name, event, list(history), state or {})
    except Exception:
        return MISSING


if __name__ == "__main__":
    def ev(seq, typ, minute, **kw):
        h, m = divmod(minute, 60)
        d = {"seq": seq, "type": typ, "ts": f"2026-12-10T{20 + h:02d}:{m:02d}:00+06:00"}
        d.update(kw)
        return d

    cust = {"id": "C1", "home_geo": "Rajshahi", "avg_monthly_out": 30000}
    tr = lambda s, m, **k: ev(s, "TRANSFER", m, customer=cust, account_id="A1", amount=k.pop("amount", 100),
                              device_id="D1", geo="Dhaka",
                              counterparty=k.pop("cp", {"account_id": "X1", "first_seen": None}), **k)
    hist = [ev(1, "SIM_SWAP", 0, customer=cust), tr(2, 10), tr(3, 20, amount=5),
            ev(4, "LOGIN", 25, customer=cust, device_id="D1", success=False),
            ev(5, "BENEFICIARY_ADD", 26, customer=cust, beneficiary={"account_id": "X1"})]
    cur = tr(6, 30, amount=15000, memo="")
    st = {"balances": {"A1": 777}}
    g = lambda n: get(n, cur, hist, st)
    assert g("event.amount") == 15000 and g("event.memo") == "" and g("event.counterparty.first_seen") is MISSING
    assert g("event.customer.segment") is MISSING and g("nonsense") is MISSING and g("f.out_count_11m") is MISSING
    assert g("account.balance") == 777 and g("txn.hour") == 20 and g("txn.geo_is_home") is False
    assert g("txn.amount_pct_of_monthly_avg") == 50 and g("counterparty.is_new") is True
    assert g("counterparty.first_seen_days") is MISSING and g("counterparty.confirmed_fraud") is False
    assert g("counterparty.mins_since_beneficiary_add") == 4
    assert g("f.mins_since_sim_swap") == 30 and g("f.out_count_10m") == 1 and g("f.out_count_30m") == 2
    assert g("f.out_sum_15m") == 5 and g("f.out_sum_30m_inc") == 15105 and g("f.out_sum_60m") == 105
    assert g("f.tr_max_60m") == 100 and g("f.failed_logins_20m") == 1 and g("f.failed_logins_45m") == 1
    assert g("f.mins_since_fail") == 5 and g("f.mins_since_login") is MISSING and g("f.last_memo") is MISSING
    assert g("f.dev_big_60m") == 0 and g("f.cp_senders_30m") == 1 and g("f.payers_60m") == 1
    assert g("f.out_new_sum_90m") == 105 and g("f.agents_90m") == 0
