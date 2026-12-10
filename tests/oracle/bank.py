"""Independent oracle: rule evaluation (RL 1.3-1.4, DECISIONS 1-2) + bank pipeline (PS 10.2-10.5).

STATE LAYOUT (plain dict, built by the caller / seq.py):
  state = {
    "history":   [event, ...]      valid processed events in seq order; the CURRENT event is NOT in it
                                   (the caller appends it after process() returns; process never appends).
    "balances":  {account_id: int} AVAILABLE balance; seeded from config.accounts[*].balance.
    "frozen":    set[account_id]
    "holds":     {seq: {"account": str, "amount": int, "credit_to": str|None, "open": bool}}
    "hold_used": {"YYYY-MM-DDTHH": int}   Dhaka-hour -> final HOLDs used
    "confirmed_fraud": set[payee account_id]
    "hold_capacity_per_hour": int  (copied from config at SESSION_START)
    "ruleset":   compiled dict {"version","default":{decision,reason},"rules":[{id,priority,enabled,when,then,stop}]}
                 or None (failed compile)
    "default":   {"decision","reason"}  used when ruleset is None
  }
  Missing keys are created with setdefault, so a partial dict works.
  Not handled here (caller's job): SESSION_START, RULES_UPDATE, ordering, duplicates, validation.

facts module: tests/oracle/facts.py must expose get(name, event, history, state) -> value; None = missing.
"""
import unicodedata
from datetime import datetime, timedelta, timezone

try:
    from tests.oracle import facts as _facts
except ImportError:  # pragma: no cover
    try:
        from . import facts as _facts
    except ImportError:
        import facts as _facts

MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "CARD_TXN", "BILL_PAY", "MFS_CASHOUT"}
SEV = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


# ---------------------------------------------------------------- rule engine
def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _same_type_eq(a, b):
    if _num(a) and _num(b):
        return a == b
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return False


def _leaf(f, op, v):
    if op == "is_missing":
        return f is None
    if f is None:
        return False
    if op in ("eq", "neq"):
        # type mismatch -> false for both (incl. neq)
        ok = (_num(f) and _num(v)) or (isinstance(f, bool) and isinstance(v, bool)) \
            or (isinstance(f, str) and isinstance(v, str))
        if not ok:
            return False
        return (f == v) if op == "eq" else (f != v)
    if op in ("gt", "gte", "lt", "lte"):
        if not (_num(f) and _num(v)):
            return False
        return {"gt": f > v, "gte": f >= v, "lt": f < v, "lte": f <= v}[op]
    if op in ("in", "not_in"):
        if not isinstance(v, list):
            return False
        hit = any(_same_type_eq(f, e) for e in v)
        return hit if op == "in" else not hit
    if op == "contains_any":
        if not isinstance(f, str) or not isinstance(v, list):
            return False
        n = lambda s: unicodedata.normalize("NFC", s).lower()
        nf = n(f)
        return any(isinstance(e, str) and n(e) in nf for e in v)
    return False


def _cond(c, get):
    if not isinstance(c, dict):
        return False
    if "all" in c:
        return all(_cond(x, get) for x in c["all"])
    if "any" in c:
        return any(_cond(x, get) for x in c["any"])
    if "not" in c:
        return not _cond(c["not"], get)
    return _leaf(get(c.get("fact")), c.get("op"), c.get("value"))


def _names(c, out):
    if not isinstance(c, dict):
        return
    for k in ("all", "any"):
        if k in c:
            for x in c[k]:
                _names(x, out)
    if "not" in c:
        _names(c["not"], out)
    if "fact" in c and c["fact"] not in out:
        out.append(c["fact"])


def fact_names(rs):
    """Facts read by ENABLED rules, first-appearance order (priority, id), event.* excluded."""
    out = []
    for r in sorted(rs["rules"], key=lambda r: (r["priority"], r["id"])):
        if r.get("enabled", True):
            _names(r["when"], out)
    return [n for n in out if not n.startswith("event.")]


def evaluate(rs, lookup):
    """lookup(name) -> value or None(missing). Returns decision/reason_codes/matched_rules/freeze
    plus 'facts' (all non-event facts of enabled rules; extra key, harmless)."""
    cache = {}

    def get(n):
        if n not in cache:
            try:
                v = lookup(n)
            except Exception:
                v = None
            cache[n] = v
        return cache[n]

    matched, reasons, decisions, freeze = [], [], [], False
    for r in sorted(rs["rules"], key=lambda r: (r["priority"], r["id"])):
        if not r.get("enabled", True):
            continue
        if _cond(r["when"], get):
            t = r["then"]
            matched.append(r["id"])
            decisions.append(t["decision"])
            if t["reason"] not in reasons:
                reasons.append(t["reason"])
            if t["decision"] == "DECLINE" and t.get("freeze"):
                freeze = True
            if r.get("stop"):
                break
    facts = {n: get(n) for n in fact_names(rs)}
    if not matched:
        d = rs["default"]
        return {"decision": d["decision"], "reason_codes": [d["reason"]], "matched_rules": [],
                "freeze": False, "facts": facts}
    dec = max(decisions, key=lambda x: SEV[x])
    if len(reasons) > 1 and "NONE" in reasons:
        reasons = [x for x in reasons if x != "NONE"]
    return {"decision": dec, "reason_codes": reasons, "matched_rules": matched,
            "freeze": dec == "DECLINE" and freeze, "facts": facts}


# ---------------------------------------------------------------- bank
_DHAKA = timezone(timedelta(hours=6))


def _hour_key(ts):
    return datetime.fromisoformat(ts).astimezone(_DHAKA).strftime("%Y-%m-%dT%H")


def _init(s):
    s.setdefault("history", [])
    s.setdefault("balances", {})
    s.setdefault("frozen", set())
    s.setdefault("holds", {})
    s.setdefault("hold_used", {})
    s.setdefault("confirmed_fraud", set())
    s.setdefault("ruleset", None)


def _money(s, e, decision, reasons, matched, actions, facts, expl):
    return 200, {"decision": decision, "reason_codes": reasons, "matched_rules": matched,
                 "actions": actions, "balance_after": s["balances"].get(e["account_id"], 0),
                 "facts": facts, "explanation": expl}


def _verdict(s, e):
    h = s["holds"].get(e["ref_seq"])
    if h and h["open"]:
        h["open"] = False
        if e["verdict"] == "FRAUD":
            s["balances"][h["account"]] = s["balances"].get(h["account"], 0) + h["amount"]
        elif e["verdict"] == "LEGIT" and h["credit_to"]:
            s["balances"][h["credit_to"]] = s["balances"].get(h["credit_to"], 0) + h["amount"]
    if e["verdict"] == "FRAUD":
        for x in s["history"]:
            if x.get("seq") == e["ref_seq"]:
                if x.get("type") == "TRANSFER":
                    s["confirmed_fraud"].add(x["counterparty"]["account_id"])
                break
    return 200, dict(ACK, reason_codes=["NONE"], matched_rules=[], actions=[])


def process(s, e):
    """-> (200, body). Not for SESSION_START / RULES_UPDATE. Mutates s; does not append to history."""
    _init(s)
    t, acc = e["type"], e.get("account_id")
    if t == "ANALYST_VERDICT":
        return _verdict(s, e)
    if t in MONEY_IN:
        s["balances"][acc] = s["balances"].get(acc, 0) + e["amount"]
        return _money(s, e, "APPROVE", ["NONE"], [], [], {}, "Money in credited; no rules.")
    if t not in MONEY_OUT:
        return 200, dict(ACK, reason_codes=["NONE"], matched_rules=[], actions=[])
    amt = e["amount"]
    if acc in s["frozen"]:
        return _money(s, e, "DECLINE", ["ACCOUNT_FROZEN"], [], [], {}, "Account is frozen.")
    if s["balances"].get(acc, 0) < amt:
        return _money(s, e, "DECLINE", ["INSUFFICIENT_FUNDS"], [], [], {}, "Insufficient funds.")
    # step 4
    rs = s["ruleset"]
    if rs is None:
        d = s.get("default") or {"decision": "APPROVE", "reason": "NONE"}
        res = {"decision": d["decision"], "reason_codes": [d["reason"]], "matched_rules": [],
               "freeze": False, "facts": {}}
    else:
        res = evaluate(rs, lambda n: _facts.get(n, e, s["history"], s))
    dec, reasons, matched, facts = res["decision"], res["reason_codes"], res["matched_rules"], res["facts"]
    expl = "%s by %s; facts: %s" % (dec, matched or "default", facts)
    # step 5
    hk = _hour_key(e["ts"])
    if dec == "HOLD":
        if s["hold_used"].get(hk, 0) >= s.get("hold_capacity_per_hour", 0):
            dec, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
        else:
            s["hold_used"][hk] = s["hold_used"].get(hk, 0) + 1
    # step 6
    actions = []
    if dec == "DECLINE" and res["freeze"]:
        actions = [{"type": "FREEZE", "account_id": acc}]
        s["frozen"].add(acc)
    # step 7
    internal = t == "TRANSFER" and e.get("rail") == "INTERNAL"
    to = e["counterparty"]["account_id"] if internal else None
    if dec == "APPROVE":
        s["balances"][acc] -= amt
        if to:
            s["balances"][to] = s["balances"].get(to, 0) + amt
    elif dec == "HOLD":
        s["balances"][acc] -= amt
        s["holds"][e["seq"]] = {"account": acc, "amount": amt, "credit_to": to, "open": True}
    return _money(s, e, dec, reasons, matched, actions, facts, expl)
