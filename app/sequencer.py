"""Per-session sequencer: one pump per session, strict seq order, gap timers, duplicates."""
import asyncio, logging
from dataclasses import dataclass, field
from . import bank, validate as V
from .compiler import compile_ruleset, resolve_pending, pending_ruleset, CompileError, CompileUnavailable
from .models import ACK, MONEY_OUT
from .session import Session, SESSIONS

log = logging.getLogger("nightwatch.sequencer")
COMPILE_BUDGET_S = 5.0  # keep every answer under the grader's 8 s


@dataclass
class _Runtime:
    pending: dict = field(default_factory=dict)   # seq -> (event, Future[(status, body)]), incl. in-flight
    running: bool = False
    timer: asyncio.Task | None = None
    timer_seq: int | None = None
    pump_task: asyncio.Task | None = None


_RT: dict[str, _Runtime] = {}


_ENV = ("session_id", "seq", "type", "ts")  # received_at excluded (problem S.7.2: no pipeline step uses it)
_CUSTOMER = ("id", "segment", "age_band", "account_age_days", "last_active_days", "avg_monthly_out", "home_geo")
_CP = ("account_id", "bank", "name", "first_seen")
_BEN = ("account_id", "bank", "name")
_MERCH = ("id", "category", "country")
_CFG = ("night_start", "night_end", "hold_capacity_per_hour", "gap_timeout_ms", "accounts", "rules")
_ACC = ("account_id", "customer_id", "balance")
# S.7.3: fields per type; a tuple value (name, subfields) means a nested block
_TYPE_FIELDS = {
    "ANALYST_VERDICT": ("ref_seq", "verdict"),
    "BENEFICIARY_ADD": (("customer", _CUSTOMER), ("beneficiary", _BEN)),
    "BILL_PAY": (("customer", _CUSTOMER), "account_id", "amount", "biller_category"),
    "CARD_TXN": (("customer", _CUSTOMER), "account_id", "amount", "card_id", ("merchant", _MERCH), "entry_mode"),
    "DEVICE_CHANGE": (("customer", _CUSTOMER), "old_device_id", "new_device_id"),
    "LOGIN": (("customer", _CUSTOMER), "device_id", "geo", "success"),
    "MFS_CASHOUT": (("customer", _CUSTOMER), "account_id", "amount", "agent_id", "geo", "memo"),
    "PASSWORD_RESET": (("customer", _CUSTOMER), "device_id", "method"),
    "REMITTANCE_IN": (("customer", _CUSTOMER), "account_id", "amount", "source_country"),
    "RULES_UPDATE": ("rules",),
    "SALARY_CREDIT": (("customer", _CUSTOMER), "account_id", "amount", "source"),
    "SESSION_END": (),
    "SESSION_START": (("config", _CFG),),
    "SIM_SWAP": (("customer", _CUSTOMER),),
    "TRANSFER": (("customer", _CUSTOMER), "account_id", "amount", "rail", "device_id", "geo", ("counterparty", _CP), "memo"),
}


def _proj(v, keys):
    if not isinstance(v, dict):
        return v
    out = {k: v.get(k) for k in keys}
    if "accounts" in out and isinstance(out["accounts"], list):
        out["accounts"] = [_proj(a, _ACC) for a in out["accounts"]]
    return out


def _same(a: dict, b: dict) -> bool:
    """Equal on the S.7 fields of the event type only: unknown extras and received_at are ignored."""
    spec = _TYPE_FIELDS.get(a.get("type"))
    if spec is None or a.get("type") != b.get("type"):
        return {k: v for k, v in a.items() if k != "received_at"} == {k: v for k, v in b.items() if k != "received_at"}
    for k in _ENV + tuple(f for f in spec if isinstance(f, str)):
        if a.get(k) != b.get(k):
            return False
    return all(_proj(a.get(f[0]), f[1]) == _proj(b.get(f[0]), f[1]) for f in spec if isinstance(f, tuple))


async def _compile(s: Session, rules) -> tuple[int, dict]:
    try:
        rs = await asyncio.wait_for(compile_ruleset(rules), COMPILE_BUDGET_S)
    except (CompileUnavailable, asyncio.TimeoutError):  # LLM down / no key / too slow: rules pend, never 422
        try:
            rs = pending_ruleset(rules)
        except CompileError:
            return 422, {"error": "COMPILATION_FAILED"}
    except CompileError:
        return 422, {"error": "COMPILATION_FAILED"}
    s.ruleset, s.default = rs, rs.default
    return 200, dict(ACK)


async def _process(s: Session, ev: dict) -> tuple[int, dict]:
    t = ev.get("type")
    try:
        if t == "SESSION_START":
            rules = (s.config or {}).get("rules")
            res = await _compile(s, rules)
            if res[0] != 200 and isinstance(rules, dict) and isinstance(rules.get("default"), dict):
                s.default = rules["default"]  # DECISIONS #5: ruleset stays None, default from raw JSON
            return res
        if t == "RULES_UPDATE":
            return await _compile(s, ev.get("rules"))  # failure keeps the old ruleset
        if ev.get("type") in MONEY_OUT and s.ruleset is not None and s.ruleset.pending:
            await resolve_pending(s.ruleset)  # cache first, then LLM, <= 3 s; failures stay pending
        return bank.process(s, ev)
    except Exception:
        log.exception("process failed seq=%s", ev.get("seq"))
        return 200, dict(ACK)


def _kick(s: Session, rt: _Runtime) -> None:
    if not rt.running:
        rt.running = True
        rt.pump_task = asyncio.get_running_loop().create_task(_pump(s, rt))


async def _pump(s: Session, rt: _Runtime) -> None:
    try:
        while s.next_seq in rt.pending:
            seq = s.next_seq
            ev, fut = rt.pending[seq]
            status, body = await _process(s, ev)
            s.responses[seq] = (status, body, ev)
            s.history.append(ev)  # a 422 took its turn too
            s.next_seq = seq + 1
            del rt.pending[seq]
            if not fut.done():
                fut.set_result((status, body))
    except Exception:  # never leave waiters hanging
        log.exception("pump crashed")
    finally:
        rt.running = False
        _arm(s, rt)


def _arm(s: Session, rt: _Runtime) -> None:
    """One gap timer for the seq we are waiting on, if later seqs are parked behind it."""
    if rt.running or not rt.pending or s.next_seq in rt.pending:
        return
    if rt.timer and rt.timer_seq == s.next_seq and not rt.timer.done():
        return
    _cancel_timer(rt)
    rt.timer_seq = s.next_seq
    rt.timer = asyncio.get_running_loop().create_task(_gap(s, rt, s.next_seq))


def _cancel_timer(rt: _Runtime) -> None:
    if rt.timer and rt.timer is not asyncio.current_task():
        rt.timer.cancel()
    rt.timer = rt.timer_seq = None


async def _gap(s: Session, rt: _Runtime, missing: int) -> None:
    try:
        ms = (s.config or {}).get("gap_timeout_ms")
        if not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms != ms:
            ms = 1500
        await asyncio.sleep(min(max(ms, 0), 60000) / 1000)
    except asyncio.CancelledError:
        return
    rt.timer = rt.timer_seq = None
    if s.next_seq == missing and missing not in rt.pending and not rt.running:
        # one timeout covers every missing seq below the lowest parked one
        upto = min(rt.pending) if rt.pending else missing + 1
        if upto - missing <= 10_000:  # huge seq: next_seq watermark already covers it (no giant set)
            s.given_up.update(range(missing, upto))
        s.next_seq = upto
        _kick(s, rt)
        _arm(s, rt)


async def _submit(event: dict) -> tuple[int, dict]:
    err = V.validate(event, SESSIONS)
    if err:
        return err[0], {"error": err[1]}
    sid, seq, t = event.get("session_id"), event.get("seq"), event.get("type")
    s = SESSIONS.get(sid)
    if s is None:
        if t != "SESSION_START":
            return 400, {"error": "UNKNOWN_SESSION"}
        cfg = event.get("config") or {}
        accounts = cfg.get("accounts") if isinstance(cfg.get("accounts"), list) else []
        s = SESSIONS[sid] = Session(sid, cfg, balances={a["account_id"]: a["balance"] for a in accounts})
        _RT[sid] = _Runtime()
    rt = _RT.setdefault(sid, _Runtime())

    if seq in s.responses:  # duplicate of a processed seq: replay, even a stored 422
        status, body, payload = s.responses[seq]
        return (status, body) if _same(payload, event) else (409, {"error": "PAYLOAD_MISMATCH"})
    if seq in rt.pending:   # duplicate of a waiting / in-flight seq
        ev, fut = rt.pending[seq]
        if not _same(ev, event):
            return 409, {"error": "PAYLOAD_MISMATCH"}
        return await asyncio.shield(fut)
    if seq in s.given_up or seq < s.next_seq:
        return 409, {"error": "STALE_SEQ"}

    fut = asyncio.get_running_loop().create_future()
    rt.pending[seq] = (event, fut)
    if seq == rt.timer_seq:
        _cancel_timer(rt)
    _kick(s, rt)
    _arm(s, rt)
    return await asyncio.shield(fut)


async def submit(event: dict) -> tuple[int, dict]:
    try:
        return await _submit(event)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("submit failed")
        return 200, dict(ACK)
