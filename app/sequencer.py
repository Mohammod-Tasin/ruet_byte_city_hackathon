from . import bank, validate as V
from .compiler import compile_ruleset, CompileError
from .models import ACK
from .session import Session, SESSIONS


async def _compile(s: Session, rules: dict):
    try:
        s.ruleset = await compile_ruleset(rules)
        s.default = s.ruleset.default
        return 200, dict(ACK)
    except CompileError:
        return 422, {"error": "COMPILATION_FAILED"}


async def submit(event: dict) -> tuple[int, dict]:
    err = V.validate(event, SESSIONS)
    if err:
        return err[0], {"error": err[1]}
    sid, seq, t = event.get("session_id"), event.get("seq"), event.get("type")
    if t == "SESSION_START":
        cfg = event.get("config") or {}
        s = SESSIONS[sid] = Session(sid, cfg, balances={a["account_id"]: a["balance"] for a in cfg.get("accounts", [])})
        status, body = await _compile(s, cfg.get("rules") or {})
    else:
        s = SESSIONS[sid]
        if t == "RULES_UPDATE":
            status, body = await _compile(s, event.get("rules") or {})
        else:
            status, body = bank.process(s, event)
    # ponytail: arrival order only; reorder/dedupe/gap handling goes here
    s.responses[seq] = (status, body, event)
    s.history.append(event)
    s.next_seq = max(s.next_seq, seq + 1)
    return status, body
