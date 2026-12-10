"""Bank mechanics: Problem Statement Â§10 (pipeline, holds, verdicts, freeze)."""
import logging

from . import features, rules
from .models import ACK, DHAKA, MISSING, MONEY_IN, MONEY_OUT, parse_ts
from .session import Session

log = logging.getLogger("nightwatch.bank")


def _hour_key(ts: str) -> str:
    return parse_ts(ts).astimezone(DHAKA).strftime("%Y-%m-%dT%H")


def _body(decision, reasons, matched, actions, balance, facts=None, explanation=""):
    body = {"decision": decision, "reason_codes": reasons, "matched_rules": matched,
            "actions": actions, "balance_after": balance}
    if facts is not None:
        body["facts"] = facts
    body["explanation"] = explanation or f"{decision} ({', '.join(reasons)})."
    return body


def _verdict(session: Session, ev: dict) -> None:
    ref, verdict = ev.get("ref_seq"), ev.get("verdict")
    h = session.holds.get(ref)
    if h and h.get("open") and verdict in ("FRAUD", "LEGIT"):  # §10.4
        acc, amt = h["account_id"], h["amount"]
        if verdict == "FRAUD":
            session.balances[acc] = session.balances.get(acc, 0) + amt  # released
        elif verdict == "LEGIT":  # captured; INTERNAL receiver is credited now
            if h.get("to_account"):
                session.balances[h["to_account"]] = session.balances.get(h["to_account"], 0) + amt
        h["open"] = False
    if verdict == "FRAUD":  # Â§10.4: payee is a fraudster whatever we decided
        for old in session.history:
            if old.get("seq") == ref:
                if old.get("type") == "TRANSFER":
                    payee = (old.get("counterparty") or {}).get("account_id")
                    if payee:
                        session.confirmed_fraud.add(payee)
                break


def _money(session: Session, ev: dict) -> dict:
    acc, amt, t = ev["account_id"], ev["amount"], ev["type"]
    bal = session.balances.get(acc, 0)

    if t in MONEY_IN:  # step 1
        session.balances[acc] = bal + amt
        return _body("APPROVE", ["NONE"], [], [], bal + amt,
                     explanation=f"APPROVE: {t} of {amt} credited to {acc}.")
    if acc in session.frozen:  # step 2
        return _body("DECLINE", ["ACCOUNT_FROZEN"], [], [], bal,
                     explanation=f"DECLINE: account {acc} is frozen.")
    if bal < amt:  # step 3
        return _body("DECLINE", ["INSUFFICIENT_FUNDS"], [], [], bal,
                     explanation=f"DECLINE: available balance {bal} is lower than amount {amt}.")

    # step 4
    rs = session.ruleset
    if rs is None:  # DECISIONS 5
        d = session.default or {}
        decision, reasons = d.get("decision", "APPROVE"), [d.get("reason", "NONE")]
        matched, freeze, facts = [], False, {}
    else:
        cache: dict = {}  # one get_fact per name, shared by the rule engine and the facts dict

        def lookup(n):
            if n not in cache:
                cache[n] = features.get_fact(n, ev, session)
            return cache[n]
        res = rules.evaluate(rs, lookup)
        decision, reasons = res["decision"], list(res["reason_codes"])
        matched, freeze = list(res["matched_rules"]), bool(res["freeze"])
        facts = {}
        for n in rules.fact_names(rs):
            if n.startswith("event."):  # Problem Â§8.2: "Do not echo event.* fields"
                continue
            v = lookup(n)
            facts[n] = None if v is MISSING else v

    # step 5
    hkey = None
    if decision == "HOLD":
        hkey = _hour_key(ev["ts"])
        cap = (session.config or {}).get("hold_capacity_per_hour")
        if isinstance(cap, int) and not isinstance(cap, bool) and session.hold_used.get(hkey, 0) >= cap:
            decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
        else:
            session.hold_used[hkey] = session.hold_used.get(hkey, 0) + 1

    # step 6
    actions = []
    if decision == "DECLINE" and freeze:
        actions = [{"type": "FREEZE", "account_id": acc}]
        session.frozen.add(acc)

    # step 7
    internal = ev.get("rail") == "INTERNAL"
    cp = (ev.get("counterparty") or {}).get("account_id") if internal else None
    if decision == "APPROVE":
        session.balances[acc] = bal - amt
        if cp:
            session.balances[cp] = session.balances.get(cp, 0) + amt
    elif decision == "HOLD":
        session.balances[acc] = bal - amt
        session.holds[ev["seq"]] = {"account_id": acc, "amount": amt, "to_account": cp, "open": True}

    ids = ", ".join(matched) if matched else "no rule"
    fs = ", ".join(f"{k}={_fmt(v)}" for k, v in facts.items())
    expl = f"{decision} by {ids} ({', '.join(reasons)})" + (f"; facts: {fs}." if fs else ".")
    return _body(decision, reasons, matched, actions, session.balances[acc] if decision != "DECLINE" else bal,
                 facts, expl)


def _fmt(v) -> str:
    return "null" if v is None else str(v).lower() if isinstance(v, bool) else str(v)


def process(session: Session, event: dict) -> tuple[int, dict]:
    """All types except SESSION_START and RULES_UPDATE. Never raises."""
    try:
        t = event.get("type")
        if t == "ANALYST_VERDICT":
            _verdict(session, event)
        elif t in MONEY_IN or t in MONEY_OUT:
            return 200, _money(session, event)
        return 200, dict(ACK)
    except Exception:
        log.exception("bank.process failed seq=%s", event.get("seq") if isinstance(event, dict) else None)
        return 200, dict(ACK)
