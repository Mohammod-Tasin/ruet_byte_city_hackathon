"""Independent oracle: delivery handling for Night Watch (offline, deterministic).

Sources only: Problem Statement §5-§8.4, §6.2, Rule Language §1.8, DECISIONS.md.

INTERFACE
    run_night(deliveries, bank) -> list[(status:int, body:dict)]   one per delivery, input order
        deliveries: [{"t_ms": int|float, "event": <parsed JSON value>}, ...]
                    (t_ms = simulated arrival time; order of the list breaks ties; need not be sorted)
        bank: object with  bank.process(state: dict, event: dict) -> (status, body)
              called exactly once per event whose turn has come, in seq order, for EVERY valid
              type incl. SESSION_START / RULES_UPDATE (the bank may return 422 for those).
    Sequencer(bank): .submit(idx, event, t_ms) / .advance(t_ms) / .finish() / .results (idx -> (status, body))
    validate(event, sessions) -> None | (400, CODE)   (pure; sessions = {sid: state})

STATE handed to bank.process (plain dict, one per session, created at the first valid SESSION_START):
    {"session_id", "config" (raw), "accounts": {account_id: customer_id},
     "gap_timeout_ms", "next_seq", "responses": {seq: (event, (status, body))}, "history": [events processed, seq order,
     the current event NOT yet included], "given_up": set(seqs)}
    The bank may add its own keys. The sequencer appends the event to "history" and stores the response
    AFTER bank.process returns (history includes 422'd events; 400/409 events are never stored).

SEMANTICS
    * 400 events change nothing, are not stored, do not take their seq's turn.
    * seq < next_seq and stored  -> duplicate: same payload -> replay stored (status, body) (also a stored 422);
      different payload -> 409 PAYLOAD_MISMATCH.  seq < next_seq and not stored (given up) -> 409 STALE_SEQ.
    * seq == next_seq -> process now, then drain consecutive pending seqs.
    * seq > next_seq  -> held; duplicate of a held seq: same payload -> answered with the same response when
      released, different payload -> 409 PAYLOAD_MISMATCH at once (first copy kept).
    * Gap timer: starts when a session becomes blocked (pending non-empty, next_seq missing). It is NOT
      restarted by further arrivals; it restarts at the moment the block is re-entered after progress.
      After gap_timeout_ms (config, default 1500) ALL missing seqs below the lowest pending seq are given up
      at once, then the pending run is processed. A late copy of a given-up seq -> 409 STALE_SEQ.
    * An arrival exactly at the deadline instant is handled BEFORE the timer fires (deadline < t fires first).
    * At the end of the list, every remaining timer is fired (nothing waits forever).
    * Payload comparison: only the §7 fields of the type (+ session_id, seq, type, ts), received_at excluded,
      unlisted extra fields ignored, optional memo absent == null.

AMBIGUITIES: see the bottom of this file.
"""
import re
from datetime import datetime

MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_EVENTS = {"TRANSFER", "CARD_TXN", "BILL_PAY", "MFS_CASHOUT"} | MONEY_IN
DEFAULT_GAP_MS = 1500

# field kinds: s=str i=int>=0 p=int>0 b=bool t=timestamp e=enum(set) d=dict(subspec) l=list a=any
_TS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+06:00$")
CUSTOMER = {"id": "s", "segment": {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"},
            "age_band": {"18-25", "26-35", "36-45", "46-59", "60+"}, "account_age_days": "i",
            "last_active_days": "i", "avg_monthly_out": "i", "home_geo": "s"}
COUNTERPARTY = {"account_id": "s", "bank": "s", "name": "s", "first_seen": "N"}  # N: key required, null ok
MERCHANT = {"id": "s", "category": "s", "country": "s"}
BENEFICIARY = {"account_id": "s", "bank": "s", "name": "s"}
ACCOUNT = {"account_id": "s", "customer_id": "s", "balance": "i"}
CONFIG = {"night_start": "t", "night_end": "t", "hold_capacity_per_hour": "i", "gap_timeout_ms": "i",
          "accounts": ("l", ACCOUNT), "rules": "o"}
TYPES = {
    "ANALYST_VERDICT": {"ref_seq": "p", "verdict": {"FRAUD", "LEGIT"}},
    "BENEFICIARY_ADD": {"customer": CUSTOMER, "beneficiary": BENEFICIARY},
    "BILL_PAY": {"customer": CUSTOMER, "account_id": "s", "amount": "p", "biller_category": "s"},
    "CARD_TXN": {"customer": CUSTOMER, "account_id": "s", "amount": "p", "card_id": "s",
                 "merchant": MERCHANT, "entry_mode": {"ONLINE", "POS"}},
    "DEVICE_CHANGE": {"customer": CUSTOMER, "old_device_id": "s", "new_device_id": "s"},
    "LOGIN": {"customer": CUSTOMER, "device_id": "s", "geo": "s", "success": "b"},
    "MFS_CASHOUT": {"customer": CUSTOMER, "account_id": "s", "amount": "p", "agent_id": "s", "geo": "s",
                    "memo": "?"},
    "PASSWORD_RESET": {"customer": CUSTOMER, "device_id": "s", "method": "s"},
    "REMITTANCE_IN": {"customer": CUSTOMER, "account_id": "s", "amount": "p", "source_country": "s"},
    "RULES_UPDATE": {"rules": "o"},
    "SALARY_CREDIT": {"customer": CUSTOMER, "account_id": "s", "amount": "p", "source": "s"},
    "SESSION_END": {},
    "SESSION_START": {"config": CONFIG},
    "SIM_SWAP": {"customer": CUSTOMER},
    "TRANSFER": {"customer": CUSTOMER, "account_id": "s", "amount": "p",
                 "rail": {"NPSB", "BEFTN", "RTGS", "INTERNAL"}, "device_id": "s", "geo": "s",
                 "counterparty": COUNTERPARTY, "memo": "?"},
}
ENVELOPE = {"session_id": "s", "seq": "p", "type": "s", "ts": "t", "received_at": "t"}


def _isint(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _ok(kind, v):
    """True if v has the right type/value for `kind` (v is present and not None, except kind N)."""
    if isinstance(kind, set):
        return isinstance(v, str) and v in kind
    if kind == "s":
        return isinstance(v, str)
    if kind == "i":
        return _isint(v) and v >= 0
    if kind == "p":
        return _isint(v) and v > 0
    if kind == "b":
        return isinstance(v, bool)
    if kind == "o":
        return isinstance(v, dict)
    if kind == "t":
        if not (isinstance(v, str) and _TS.match(v)):
            return False
        try:
            datetime.fromisoformat(v)
        except ValueError:
            return False
        return True
    return True


def _check(spec, obj, missing, invalid):
    for name, kind in spec.items():
        if kind == "?":                      # optional memo: absent/null fine, else must be a string
            if obj.get(name) is not None and not isinstance(obj[name], str):
                invalid.append(name)
            continue
        if name not in obj or (obj[name] is None and kind != "N"):
            missing.append(name)
            continue
        v = obj[name]
        if kind == "N":
            if v is not None and not (isinstance(v, str) and re.match(r"^\d{4}-\d\d-\d\d$", v)):
                invalid.append(name)
        elif isinstance(kind, dict):         # nested block
            if not isinstance(v, dict):
                invalid.append(name)
            else:
                _check(kind, v, missing, invalid)
        elif isinstance(kind, tuple):        # list of blocks
            if not isinstance(v, list) or not v:
                invalid.append(name)
            else:
                for it in v:
                    if not isinstance(it, dict):
                        invalid.append(name)
                    else:
                        _check(kind[1], it, missing, invalid)
        elif not _ok(kind, v):
            invalid.append(name)


def validate(event, sessions):
    """None if valid, else (400, CODE). Order: MALFORMED, MISSING, UNKNOWN_TYPE, INVALID, SESSION, ACCOUNT."""
    if not isinstance(event, dict):
        return 400, "MALFORMED_JSON"
    missing, invalid = [], []
    _check(ENVELOPE, event, missing, invalid)
    if missing:
        return 400, "MISSING_FIELD"
    if not isinstance(event["type"], str) or event["type"] not in TYPES:
        return 400, "UNKNOWN_TYPE"
    _check(TYPES[event["type"]], event, missing, invalid)
    if missing:
        return 400, "MISSING_FIELD"
    if invalid:
        return 400, "INVALID_FIELD"
    if event["type"] == "SESSION_START":
        return None
    st = sessions.get(event["session_id"])
    if st is None:
        return 400, "UNKNOWN_SESSION"
    if event["type"] in MONEY_EVENTS:
        accts = st["accounts"]
        if event["account_id"] not in accts:
            return 400, "UNKNOWN_ACCOUNT"
        if event["type"] == "TRANSFER" and event["rail"] == "INTERNAL" \
                and event["counterparty"]["account_id"] not in accts:
            return 400, "UNKNOWN_ACCOUNT"
    return None


def _payload(ev):
    """Graded payload: envelope (minus received_at) + the type's §7 fields; extras ignored; memo absent==null."""
    keys = ["session_id", "seq", "type", "ts"] + list(TYPES.get(ev["type"], {}))
    return {k: ev.get(k) for k in keys}


class Sequencer:
    def __init__(self, bank):
        self.bank, self.sessions, self.results = bank, {}, {}
        self.pending = {}   # sid -> {seq: (event, [delivery idx])}
        self.wait = {}      # sid -> ms since which the session is blocked (or None)

    # ---- public ----
    def submit(self, idx, event, t):
        self.advance(t, strict=True)
        err = validate(event, self.sessions)
        if err:
            self.results[idx] = (err[0], {"error": err[1]})
            return
        sid, seq = event["session_id"], event["seq"]
        if event["type"] == "SESSION_START" and sid not in self.sessions:
            cfg = event["config"]
            self.sessions[sid] = {"session_id": sid, "config": cfg,
                                  "accounts": {a["account_id"]: a["customer_id"] for a in cfg["accounts"]},
                                  "gap_timeout_ms": cfg["gap_timeout_ms"] or DEFAULT_GAP_MS,
                                  "next_seq": 1, "responses": {}, "history": [], "given_up": set()}
            self.pending[sid], self.wait[sid] = {}, None
        st, pend = self.sessions[sid], self.pending[sid]
        if seq < st["next_seq"]:
            if seq in st["responses"]:
                prev, resp = st["responses"][seq]
                self.results[idx] = resp if _payload(prev) == _payload(event) else (409, {"error": "PAYLOAD_MISMATCH"})
            else:
                self.results[idx] = (409, {"error": "STALE_SEQ"})
            return
        if seq in pend:
            if _payload(pend[seq][0]) == _payload(event):
                pend[seq][1].append(idx)
            else:
                self.results[idx] = (409, {"error": "PAYLOAD_MISMATCH"})
            return
        pend[seq] = (event, [idx])
        self._drain(sid, t)

    def advance(self, t, strict=False):
        """Fire gap timers due by t (strict: deadline < t; else deadline <= t), earliest first."""
        while True:
            due = [(self.wait[s] + self.sessions[s]["gap_timeout_ms"], s) for s in self.sessions
                   if self.wait[s] is not None]
            due = [d for d in due if d[0] < t or (not strict and d[0] <= t)]
            if not due:
                return
            dl, sid = min(due)
            st, pend = self.sessions[sid], self.pending[sid]
            lo = min(pend)
            st["given_up"].update(range(st["next_seq"], lo))
            st["next_seq"] = lo
            self._drain(sid, dl)

    def finish(self):
        self.advance(float("inf"))

    # ---- internal ----
    def _drain(self, sid, t):
        st, pend = self.sessions[sid], self.pending[sid]
        while st["next_seq"] in pend:
            seq = st["next_seq"]
            ev, idxs = pend.pop(seq)
            try:
                resp = self.bank.process(st, ev)
            except Exception:  # oracle must never crash a replay
                resp = (500, {"error": "ORACLE_BANK_EXCEPTION"})
            st["responses"][seq] = (ev, resp)
            st["history"].append(ev)
            st["next_seq"] = seq + 1
            for i in idxs:
                self.results[i] = resp
        self.wait[sid] = t if pend else None


def run_night(deliveries, bank):
    sq = Sequencer(bank)
    order = sorted(range(len(deliveries)), key=lambda i: (deliveries[i]["t_ms"], i))
    for i in order:
        sq.submit(i, deliveries[i]["event"], deliveries[i]["t_ms"])
    sq.finish()
    return [sq.results[i] for i in range(len(deliveries))]


# AMBIGUITIES
#  1. Gap timer start/restart: modelled as "since the session became blocked", not restarted by new arrivals.
#     A grader that restarts it per arrival would differ only with staggered waves >1500 ms apart (spec: <=100 ms).
#  2. Tie at exactly the deadline: arrival wins (deadline < t fires first).
#  3. Duplicate of a still-held (not yet processed) seq is held and answered with the first copy's response.
#  4. UNKNOWN_SESSION / UNKNOWN_ACCOUNT checked after field validity; check order irrelevant ("exactly one problem").
#  5. "Money event" account check applies to BILL_PAY/CARD_TXN/MFS_CASHOUT/TRANSFER/credits alike; amounts must be
#     positive ints (floats like 5.0 -> INVALID_FIELD); non-negative ints for ages / avg_monthly_out / balance.
#  6. A duplicate SESSION_START of an existing session never re-creates state; seq != 1 SESSION_START not special-cased.
#  7. ANALYST_VERDICT ref_seq validity (future/unknown) is NOT a 400 (spec: no money effect) - left to the bank.
#  8. gap_timeout_ms of 0 falls back to 1500.
#  9. Responses to a 409 duplicate-mismatch are never stored; a stored 422 is replayed for duplicates (RL §1.8).
