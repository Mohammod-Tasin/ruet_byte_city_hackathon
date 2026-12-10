"""Bank mechanics: the decision pipeline of Problem Statement §10.2.

`process(session, event) -> (200, body)` for every event type except
SESSION_START and RULES_UPDATE (the sequencer owns those).
"""
from . import features, rules
from .models import ACK, DHAKA, MONEY_IN, MONEY_OUT, MISSING, parse_ts

MONEY_OUT_TYPES = set(MONEY_OUT)


def _is_int(v) -> bool:
    """bool is a subclass of int; a number check must exclude it (AGENTS.md rule 2)."""
    return isinstance(v, int) and not isinstance(v, bool)


def _amount(event: dict) -> int:
    """The amount of a money event, 0 when it is not a usable integer."""
    a = event.get("amount")
    return a if _is_int(a) else 0


def _hour_key(event: dict) -> str:
    """The Dhaka hour of the event's ts: 'YYYY-MM-DDTHH' (DECISIONS.md 7)."""
    try:
        ts = parse_ts(event.get("ts"))
    except Exception:
        return ""
    return ts.astimezone(DHAKA).strftime("%Y-%m-%dT%H")


def _internal_counterparty(event: dict):
    """The receiving A- account of an INTERNAL transfer, else None."""
    if event.get("rail") != "INTERNAL":
        return None
    cp = event.get("counterparty")
    if isinstance(cp, dict):
        acc = cp.get("account_id")
        if isinstance(acc, str) and acc:
            return acc
    return None


def _explanation(decision: str, reasons, matched, facts: dict | None) -> str:
    """A non-empty string naming the rule ids and the facts (not scored)."""
    parts = [decision]
    if reasons:
        parts.append(" ".join(str(r) for r in reasons))
    if matched:
        parts.append("rules matched: " + ", ".join(matched))
    if facts is not None:
        if facts:
            parts.append("facts: " + ", ".join(f"{k}={v!r}" for k, v in facts.items()))
        else:
            parts.append("no facts")
    return "; ".join(parts)


def _ack() -> tuple[int, dict]:
    return 200, dict(ACK)


# ---------------------------------------------------------------- verdicts


def _verdict(session, event: dict) -> tuple[int, dict]:
    """ANALYST_VERDICT (§10.4). Money effect first, then the plain ACK."""
    ref_seq = event.get("ref_seq")
    verdict = event.get("verdict")
    hold = session.holds.get(ref_seq) if _is_int(ref_seq) else None

    if isinstance(hold, dict) and hold.get("open") and verdict in ("FRAUD", "LEGIT"):
        acc = hold.get("account_id")
        amount = hold.get("amount")
        amount = amount if _is_int(amount) else 0
        to_account = hold.get("to_account")
        if verdict == "FRAUD":
            # Release: the reserved amount goes back to the sender.
            if isinstance(acc, str):
                session.balances[acc] = session.balances.get(acc, 0) + amount
        else:  # LEGIT
            # Capture: the balance stays reduced, and an INTERNAL transfer
            # credits the receiving account.
            if to_account and isinstance(to_account, str):
                session.balances[to_account] = session.balances.get(to_account, 0) + amount
        hold["open"] = False

    # A FRAUD verdict on a TRANSFER marks the payee as a fraudster, whatever
    # was decided about that transfer.
    if verdict == "FRAUD":
        ref = None
        for ev in session.history:
            if ev.get("seq") == ref_seq:
                ref = ev
                break
        if ref is not None and ref.get("type") == "TRANSFER":
            cp = ref.get("counterparty")
            if isinstance(cp, dict):
                cp_acc = cp.get("account_id")
                if isinstance(cp_acc, str) and cp_acc:
                    session.confirmed_fraud.add(cp_acc)

    return _ack()


# ---------------------------------------------------------------- money in


def _money_in(session, event: dict) -> tuple[int, dict]:
    """Step 1: money coming in is always credited, even into a frozen account."""
    acc = event.get("account_id")
    amount = _amount(event)
    balance = session.balances.get(acc, 0) + amount
    session.balances[acc] = balance
    body = {
        "decision": "APPROVE",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
        "balance_after": balance,
        "explanation": _explanation("APPROVE", ["NONE"], [], None),
    }
    return 200, body


# ---------------------------------------------------------------- pipeline


def _money_out(session, event: dict) -> tuple[int, dict]:
    """The decision pipeline of §10.2, steps 2 to 7."""
    acc = event.get("account_id")
    amount = _amount(event)
    balance = session.balances.get(acc, 0)

    # Step 2: a frozen account. Beats INSUFFICIENT_FUNDS.
    if acc in session.frozen:
        body = {
            "decision": "DECLINE",
            "reason_codes": ["ACCOUNT_FROZEN"],
            "matched_rules": [],
            "actions": [],
            "balance_after": balance,
            "explanation": _explanation("DECLINE", ["ACCOUNT_FROZEN"], [], None),
        }
        return 200, body

    # Step 3: not enough money.
    if balance < amount:
        body = {
            "decision": "DECLINE",
            "reason_codes": ["INSUFFICIENT_FUNDS"],
            "matched_rules": [],
            "actions": [],
            "balance_after": balance,
            "explanation": _explanation("DECLINE", ["INSUFFICIENT_FUNDS"], [], None),
        }
        return 200, body

    # Step 4: the rule engine.
    rs = session.ruleset
    if rs is None:
        # DECISIONS.md 5: no rules -> the default, no matched rules, empty facts.
        default = session.default or {}
        decision = default.get("decision", "APPROVE")
        reasons = [default.get("reason", "NONE")]
        matched = []
        freeze = False
        facts: dict = {}
    else:
        # One lookup per fact name, shared by the rule engine and the facts.
        cache: dict = {}

        def lookup(name):
            if name not in cache:
                cache[name] = features.get_fact(name, event, session)
            return cache[name]

        res = rules.evaluate(rs, lookup)
        decision = res["decision"]
        reasons = res["reason_codes"]
        matched = res["matched_rules"]
        freeze = res["freeze"]
        # The features and built-in facts the live rules read, with null for a
        # missing value. Problem Statement §8.2: do not echo event.* fields.
        facts = {n: (None if lookup(n) is MISSING else lookup(n))
                 for n in rules.fact_names(rs)
                 if not n.startswith("event.")}

    # Step 5: hold capacity. Only a final HOLD uses capacity.
    if decision == "HOLD":
        hour_key = _hour_key(event)
        capacity = (session.config or {}).get("hold_capacity_per_hour")
        used = session.hold_used.get(hour_key, 0)
        if _is_int(capacity) and used >= capacity:
            decision = "APPROVE"
            reasons = ["HOLD_CAPACITY_EXCEEDED"]
        else:
            session.hold_used[hour_key] = used + 1

    # Step 6: freeze. Only on a final DECLINE.
    actions = []
    if decision == "DECLINE" and freeze:
        actions = [{"type": "FREEZE", "account_id": acc}]
        session.frozen.add(acc)

    # Step 7: apply the money effect.
    to_account = _internal_counterparty(event)
    if decision == "APPROVE":
        session.balances[acc] = balance - amount
        if to_account:
            session.balances[to_account] = session.balances.get(to_account, 0) + amount
    elif decision == "HOLD":
        session.balances[acc] = balance - amount
        session.holds[event.get("seq")] = {
            "account_id": acc,
            "amount": amount,
            "to_account": to_account,
            "open": True,
        }

    body = {
        "decision": decision,
        "reason_codes": reasons,
        "matched_rules": matched,
        "actions": actions,
        "balance_after": session.balances.get(acc, 0),
        "facts": facts,
        "explanation": _explanation(decision, reasons, matched, facts),
    }
    return 200, body


# ---------------------------------------------------------------- entry point


def process(session, event: dict) -> tuple[int, dict]:
    """[teammate C] All types except SESSION_START and RULES_UPDATE."""
    try:
        t = event.get("type")
        if t == "ANALYST_VERDICT":
            return _verdict(session, event)
        if t in MONEY_IN:
            return _money_in(session, event)
        if t in MONEY_OUT_TYPES:
            return _money_out(session, event)
        # LOGIN, SIM_SWAP, DEVICE_CHANGE, PASSWORD_RESET, BENEFICIARY_ADD, ...
        # no state change here; the sequencer keeps the history.
        return _ack()
    except Exception:
        # Never let an exception escape (AGENTS.md rule 1).
        return _ack()
