"""Generate oracle nights g15..g28 (events + waves only, no expected bodies).
Run: python tests/oracle/gen_g15_28.py   -> tests/oracle/nights/g15..g28.json + rule_sidecar_g15_28.json
Format = tests/nights/*.json (night/title/mechanic/path/rules_used/format_notes/waves/deliveries) minus bodies."""
import copy, json, hashlib
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "nights"
TEXTS = json.loads((ROOT.parent / "nights" / "rule_texts.json").read_text(encoding="utf-8"))
CACHE = json.loads((ROOT.parent / "nights" / "rule_cache.json").read_text(encoding="utf-8"))
T0 = datetime.fromisoformat("2026-12-10T22:30:00+06:00")
iso = lambda d: d.isoformat()
CUST = {"segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 40000, "home_geo": "Dhaka",
        "account_age_days": 900, "last_active_days": 1}
DEF = {"decision": "APPROVE", "reason": "NONE"}
SIDECAR = {}


def rules_list(names, base_prio=10):
    out = []
    for i, n in enumerate(names):
        t = TEXTS[n]
        assert CACHE[t["sha256"]] == t["compiled"]
        SIDECAR[t["text"]] = t["compiled"]
        out.append({"id": "R-" + n.upper()[:12].replace("_", "-"), "priority": base_prio * (i + 1), "enabled": True, "text": t["text"]})
    return out


class Sess:
    def __init__(self, no, rules, cap=2, ver="R-1", bal=100000):
        self.sid = f"S-{no}"; self.n = no
        self.a1, self.a2 = f"A-{no}1", f"A-{no}2"
        self.c1, self.c2 = f"C-{no}1", f"C-{no}2"
        self.ev = {}  # seq -> event
        self.cap, self.rules, self.ver, self.bal = cap, rules, ver, bal
        self.m = 0

    def _e(self, seq, mins, typ, cid=None, **kw):
        ts = T0 + timedelta(minutes=mins)
        e = {"session_id": self.sid, "seq": seq, "received_at": iso(ts + timedelta(seconds=2 + seq % 3)), "ts": iso(ts), "type": typ}
        if cid:
            e["customer"] = {"id": cid, **CUST}
        e.update(kw); self.ev[seq] = e; return e

    def start(self):
        cfg = {"night_start": iso(T0), "night_end": "2026-12-11T04:00:00+06:00", "hold_capacity_per_hour": self.cap,
               "gap_timeout_ms": 1500,
               "accounts": [{"account_id": self.a1, "customer_id": self.c1, "balance": self.bal},
                            {"account_id": self.a2, "customer_id": self.c2, "balance": self.bal // 2}],
               "rules": {"version": self.ver, "default": DEF, "rules": self.rules}}
        e = self._e(1, 0, "SESSION_START", config=cfg); e["received_at"] = e["ts"]; return self

    def login(self, seq, m, ok=True):
        return self._e(seq, m, "LOGIN", self.c1, device_id=f"D-{self.n}", geo="Dhaka", success=ok)

    def sim(self, seq, m): return self._e(seq, m, "SIM_SWAP", self.c1)

    def tr(self, seq, m, amt, rail="NPSB", cp=None, memo="rent"):
        cp = cp or f"X-{self.n}{seq}"
        return self._e(seq, m, "TRANSFER", self.c1, account_id=self.a1, rail=rail, device_id=f"D-{self.n}", geo="Dhaka",
                       counterparty={"account_id": cp, "bank": "Eastern Bank", "name": f"Payee {cp}", "first_seen": None},
                       amount=amt, memo=memo)

    def sal(self, seq, m, amt): return self._e(seq, m, "SALARY_CREDIT", self.c1, account_id=self.a1, amount=amt, source="Employer Ltd")
    def verdict(self, seq, m, ref, v): return self._e(seq, m, "ANALYST_VERDICT", ref_seq=ref, verdict=v)
    def upd(self, seq, m, rules, ver): return self._e(seq, m, "RULES_UPDATE", rules={"version": ver, "default": DEF, "rules": rules})
    def end(self, seq, m): return self._e(seq, m, "SESSION_END")


def mutate(e):
    """Change one payload field (not received_at) -> PAYLOAD_MISMATCH duplicate."""
    e = copy.deepcopy(e); t = e["type"]
    if t == "TRANSFER": e["amount"] += 1000
    elif t == "SALARY_CREDIT": e["amount"] += 500
    elif t == "LOGIN": e["success"] = not e["success"]
    elif t == "ANALYST_VERDICT": e["verdict"] = "LEGIT" if e["verdict"] == "FRAUD" else "FRAUD"
    elif t == "RULES_UPDATE": e["rules"]["version"] += "x"
    elif t == "SESSION_START": e["config"]["hold_capacity_per_hour"] += 1
    else: e["ts"] = iso(datetime.fromisoformat(e["ts"]) + timedelta(seconds=30))
    return e


def invalid(tpl, kind):
    e = copy.deepcopy(tpl)
    if kind == "MISSING_FIELD": del e["ts"]
    elif kind == "INVALID_FIELD": e["ts"] = e["ts"].replace("T", " ")[:19]
    elif kind == "UNKNOWN_TYPE": e["type"] = "REFUND"
    elif kind == "UNKNOWN_SESSION": e["session_id"] = "S-9999"
    elif kind == "UNKNOWN_ACCOUNT": e["account_id"] = "A-99"
    return e


def run_session(s, steps):
    """steps (send order) -> list of (delivery dict) for one session."""
    out, blk = [], 0
    ev = s.ev
    for st in steps:
        k = st[0]
        if k == "s":
            for q in st[1]: out.append({"event": ev[q], "wave": "seq", "status": 200})
        elif k == "ooo":
            stag = st[2] if len(st) > 2 else 40
            for i, q in enumerate(st[1]):
                out.append({"event": ev[q], "wave": "ooo", "block": blk, "send_after_ms": 0 if i == 0 else stag, "stagger_ms": stag, "status": 200})
            blk += 1
        elif k == "gap":  # ('gap', lost, [followers], late_ms or None)
            for q in st[2]: out.append({"event": ev[q], "wave": "gap", "lost": st[1], "status": 200})
            if len(st) > 3 and st[3]:
                out.append({"event": ev[st[1]], "wave": "late", "of_seq": st[1], "send_after_ms": st[3], "status": 409})
        elif k == "late":
            out.append({"event": ev[st[1]], "wave": "late", "of_seq": st[1], "send_after_ms": st[2], "status": 409})
        elif k == "dup":  # ('dup', seq, mode, delay)
            q, mode, d = st[1], st[2], st[3]
            e = copy.deepcopy(ev[q]); st_ = 200
            if mode == "recv":
                e["received_at"] = iso(datetime.fromisoformat(e["received_at"]) + timedelta(seconds=40))
            elif mode == "mismatch":
                e = mutate(e); st_ = 409
            out.append({"event": e, "wave": "dup", "of_seq": q, "dup_kind": {"same": "identical", "recv": "received_at_only", "mismatch": "payload_changed"}[mode], "send_after_ms": d, "status": st_})
        elif k == "rej":  # ('rej', seq_template, code)
            out.append({"event": invalid(ev[st[1]], st[2]), "wave": "rej", "reuses_seq": st[1], "expect_code": st[2], "status": 400})
        elif k == "raw":
            out.append({"event": st[1], "wave": "raw", "expect_code": "MALFORMED_JSON", "status": 400})
    return out


def interleave(lists):
    """round-robin by delivery groups: keep ooo/gap groups contiguous."""
    def groups(lst):
        g = []
        for d in lst:
            if g and ((d["wave"] == "ooo" and g[-1][-1]["wave"] == "ooo" and g[-1][-1]["block"] == d["block"]) or
                      (d["wave"] == "gap" and g[-1][-1]["wave"] == "gap" and g[-1][-1]["lost"] == d["lost"]) or
                      (d["wave"] == "late" and g[-1][-1]["wave"] == "gap" and g[-1][-1]["lost"] == d["of_seq"])):
                g[-1].append(d)
            else: g.append([d])
        return g
    gs = [groups(l) for l in lists]; out = []
    while any(gs):
        for g in gs:
            if g: out += g.pop(0)
    return out


def waves_of(dels):
    w = []
    for d in dels:
        sid = d["event"]["session_id"] if isinstance(d["event"], dict) else None
        kind = d["wave"]
        if kind == "seq" and w and w[-1]["kind"] == "seq" and w[-1].get("session") == sid:
            w[-1]["seqs"].append(d["event"]["seq"]); continue
        if kind == "seq": w.append({"kind": "seq", "session": sid, "seqs": [d["event"]["seq"]]})
        elif kind == "ooo":
            if w and w[-1]["kind"] == "ooo" and w[-1]["session"] == sid and w[-1]["block"] == d["block"]: w[-1]["order"].append(d["event"]["seq"])
            else: w.append({"kind": "ooo", "session": sid, "block": d["block"], "order": [d["event"]["seq"]], "stagger_ms": d["stagger_ms"]})
        elif kind == "gap":
            if w and w[-1]["kind"] == "gap" and w[-1]["session"] == sid and w[-1]["lost"] == d["lost"]: w[-1]["order"].append(d["event"]["seq"])
            else: w.append({"kind": "gap", "session": sid, "lost": d["lost"], "order": [d["event"]["seq"]]})
        elif kind == "late": w.append({"kind": "late", "session": sid, "seq": d["of_seq"], "send_after_ms": d["send_after_ms"]})
        elif kind == "dup": w.append({"kind": "dup", "session": sid, "of_seq": d["of_seq"], "dup_kind": d["dup_kind"], "send_after_ms": d["send_after_ms"]})
        elif kind in ("rej", "raw"): w.append({"kind": kind, "session": sid, "expect_code": d["expect_code"]})
    return w


NOTES = ("Deliveries are listed in SEND order (sessions may be interleaved). NO expected bodies: events + waves only; status = expected HTTP status. "
         "wave 'seq' = in-order send. wave 'ooo' = part of out-of-order block k of a session: top-level waves[] order = seqs in SEND order, 'send_after_ms'/'stagger_ms' <= 100 between sends of a block; "
         "every response must equal the in-order-processing response. wave 'gap' = events sent while seq 'lost' is missing (not sent); then gap_timeout_ms (1500) lets the slot be given up. "
         "wave 'late' = the late copy of a lost seq, sent send_after_ms (>= 5500 = 1500 gap + 4000 margin) after the previous send -> 409 STALE_SEQ. "
         "wave 'dup' = repeated delivery of 'of_seq' sent send_after_ms after the previous send: dup_kind identical / received_at_only (replay stored response, no side effects, also after RULES_UPDATE) / payload_changed (409 PAYLOAD_MISMATCH). "
         "wave 'rej' = typed invalid event (400 expect_code) that REUSES seq 'reuses_seq' (a valid event with that seq follows later; the rejected one takes no turn, changes no state). "
         "wave 'raw' = 'event' is a STRING sent verbatim as the HTTP body (400 MALFORMED_JSON).")

R_ATO, R_MULE, R_ENUM, R_FRZ = "R2_ATO03", "01_not_over_group", "03_in_enum_approve", "04_not_in_freeze"


def base(no, rn, cap=2, bal=100000, ver="R-1"):
    return Sess(no, rules_list(rn), cap, ver, bal).start()


def night(code, title, mech, scripts, rule_names):
    """scripts: list of (Sess, steps)."""
    dels = interleave([run_session(s, st) for s, st in scripts])
    n = {"night": code, "title": title, "mechanic": mech, "path": "main", "rules_used": rule_names, "format_notes": NOTES,
         "open_questions": [], "waves": waves_of(dels), "saved_reference": None, "saved_if_answered": None, "night_taka": None,
         "deliveries": dels}
    (OUT / f"{code}.json").write_text(json.dumps(n, indent=1, ensure_ascii=False), encoding="utf-8")


def fill(s, n_events, upto_end=True, transfers=(3000, 6000, 9000, 12000, 7000, 4000, 15000, 2500)):
    """simple filler: seq 2.. mixing LOGIN/SIM_SWAP/TRANSFER; last = SESSION_END."""
    pat = ["login", "sim", "tr", "tr", "login", "tr", "tr", "login", "sim", "tr"]
    ti = 0
    for q in range(2, n_events):
        p, m = pat[(q - 2) % len(pat)], 8 * q
        if p == "login": s.login(q, m, ok=(q % 4 != 0))
        elif p == "sim": s.sim(q, m)
        else:
            s.tr(q, m, transfers[ti % len(transfers)], rail=["NPSB", "BEFTN", "RTGS"][ti % 3], memo=["rent", "gift", None][ti % 3] or "bills"); ti += 1
    if upto_end: s.end(n_events, 8 * n_events + 5)
    return s


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # g15 out-of-order, 1 session
    s = fill(base(1501, [R_ATO, R_MULE]), 16)
    night("g15", "Night g15: out-of-order blocks", "Several ooo blocks (<=100 ms stagger), highest seq first; one block of 4.",
          [(s, [("s", [1, 2]), ("ooo", [5, 3, 4], 40), ("s", [6]), ("ooo", [9, 7, 8], 100), ("ooo", [11, 10], 60), ("s", [12]), ("ooo", [15, 13, 14], 25), ("s", [16])])], [R_ATO, R_MULE])
    # g16 ooo, 2 sessions, RULES_UPDATE + verdict inside ooo blocks
    a = fill(base(1601, [R_ATO, R_MULE], cap=1), 14); a.upd(8, 64, rules_list([R_ENUM, R_MULE], 10), "R-2"); a.tr(9, 72, 8000, "BEFTN"); a.verdict(11, 88, 4, "FRAUD")
    a.tr(4, 32, 9000, "BEFTN"); a.tr(6, 48, 6000, "RTGS")
    b = fill(base(1602, [R_MULE], cap=2), 12); b.tr(5, 40, 5000, "BEFTN"); b.verdict(8, 64, 5, "LEGIT")
    night("g16", "Night g16: out-of-order, 2 sessions, RULES_UPDATE/verdict inside ooo", "ooo blocks containing RULES_UPDATE and ANALYST_VERDICT, two sessions interleaved.",
          [(a, [("s", [1, 2, 3]), ("ooo", [5, 4], 50), ("s", [6]), ("ooo", [9, 8, 7], 80), ("ooo", [11, 10], 100), ("s", [12, 13, 14])]),
           (b, [("s", [1, 2, 3]), ("ooo", [5, 4], 30), ("s", [6]), ("ooo", [9, 8, 7], 70), ("s", [10, 11, 12])])], [R_ATO, R_MULE, R_ENUM])
    # g17 lost seqs + late copies, 1 session
    s = fill(base(1701, [R_ATO, R_MULE, R_FRZ], cap=2), 15)
    night("g17", "Night g17: lost seqs + late copies", "Lost 4, lost 9+10 (consecutive), lost 13; late copies >= 5.5 s later -> 409 STALE_SEQ.",
          [(s, [("s", [1, 2, 3]), ("gap", 4, [5, 6], 5600), ("s", [7, 8]), ("gap", 9, [11], None), ("late", 9, 5600), ("late", 10, 5800), ("s", [12]), ("gap", 13, [14], 6000), ("s", [15])])], [R_ATO, R_MULE, R_FRZ])
    # g18 lost, 2 sessions; lost RULES_UPDATE; lost seq 2
    a = fill(base(1801, [R_ATO, R_MULE], cap=1), 12); a.upd(6, 48, rules_list([R_MULE, R_ENUM], 10), "R-2")
    b = fill(base(1802, [R_MULE], cap=3), 10)
    night("g18", "Night g18: lost seqs + late copies, 2 sessions", "Session A loses RULES_UPDATE (6) and seq 9; session B loses seq 2 and seq 5; late copies >= 5.5 s.",
          [(a, [("s", [1, 2, 3, 4, 5]), ("gap", 6, [7, 8], 5500), ("gap", 9, [10, 11], 5700), ("s", [12])]),
           (b, [("s", [1]), ("gap", 2, [3, 4], 6200), ("gap", 5, [6, 7], 5500), ("s", [8, 9, 10])])], [R_ATO, R_MULE, R_ENUM])
    # g19 duplicates (after RULES_UPDATE), 1 session
    s = fill(base(1901, [R_ATO, R_MULE], cap=2), 13); s.upd(7, 56, rules_list([R_ENUM, R_FRZ], 10), "R-2"); s.tr(5, 40, 8000, "BEFTN"); s.tr(6, 48, 6000, "NPSB")
    night("g19", "Night g19: duplicates incl. after RULES_UPDATE", "Identical dups, dup differing only in received_at, dup of SESSION_START / RULES_UPDATE, dups of pre-update money events after the update.",
          [(s, [("s", [1, 2]), ("dup", 2, "same", 200), ("s", [3, 4, 5]), ("dup", 5, "same", 150), ("s", [6]), ("dup", 6, "recv", 300), ("s", [7]), ("dup", 6, "same", 250), ("dup", 5, "recv", 200),
                ("dup", 7, "same", 200), ("dup", 1, "same", 200), ("s", [8, 9, 10]), ("dup", 10, "recv", 120), ("s", [11, 12, 13]), ("dup", 7, "recv", 300), ("dup", 13, "same", 100)])], [R_ATO, R_MULE, R_ENUM, R_FRZ])
    # g20 duplicates, 2 sessions, verdict/salary dups
    a = fill(base(2001, [R_MULE], cap=1), 12); a.tr(4, 32, 7000, "BEFTN"); a.verdict(7, 56, 4, "FRAUD"); a.sal(8, 64, 5000); a.upd(9, 72, rules_list([R_ATO, R_MULE], 10), "R-2")
    b = fill(base(2002, [R_ATO, R_MULE], cap=2), 11); b.tr(3, 24, 9000, "BEFTN"); b.verdict(6, 48, 3, "LEGIT")
    night("g20", "Night g20: duplicates, 2 sessions", "Dups of ANALYST_VERDICT, SALARY_CREDIT, SESSION_START and held transfers after state change, in two interleaved sessions.",
          [(a, [("s", [1, 2, 3, 4, 5, 6, 7]), ("dup", 7, "same", 180), ("dup", 4, "recv", 220), ("s", [8]), ("dup", 8, "same", 100), ("s", [9]), ("dup", 4, "same", 200), ("dup", 8, "recv", 90), ("s", [10, 11, 12]), ("dup", 1, "recv", 200)]),
           (b, [("s", [1, 2, 3]), ("dup", 3, "same", 150), ("s", [4, 5, 6]), ("dup", 6, "recv", 200), ("s", [7, 8, 9, 10, 11]), ("dup", 3, "recv", 140)])], [R_ATO, R_MULE])
    # g21 PAYLOAD_MISMATCH 1 session
    s = fill(base(2101, [R_ATO, R_MULE], cap=2), 12); s.upd(6, 48, rules_list([R_MULE, R_ENUM], 10), "R-2"); s.tr(4, 32, 9000, "BEFTN"); s.verdict(8, 64, 4, "FRAUD"); s.sal(9, 72, 4000)
    night("g21", "Night g21: PAYLOAD_MISMATCH", "Same seq re-sent with a changed field: TRANSFER amount, LOGIN success, RULES_UPDATE version, SESSION_START capacity, VERDICT, SALARY amount, SIM_SWAP ts; originals unaffected.",
          [(s, [("s", [1, 2, 3, 4, 5]), ("dup", 4, "mismatch", 150), ("dup", 2, "mismatch", 100), ("dup", 3, "mismatch", 120), ("s", [6]), ("dup", 6, "mismatch", 200), ("dup", 4, "same", 200), ("s", [7, 8, 9]),
                ("dup", 8, "mismatch", 100), ("dup", 9, "mismatch", 100), ("dup", 1, "mismatch", 100), ("dup", 3, "same", 100), ("s", [10, 11, 12])])], [R_ATO, R_MULE, R_ENUM])
    # g22 mismatch + dup, 3 sessions
    ss = []
    for no, rn, cap in ((2201, [R_ATO, R_MULE], 1), (2202, [R_MULE], 2), (2203, [R_FRZ, R_MULE], 2)):
        x = fill(base(no, rn, cap), 9); x.tr(3, 24, 6000, "BEFTN"); ss.append(x)
    ss[0].verdict(5, 40, 3, "FRAUD")
    night("g22", "Night g22: PAYLOAD_MISMATCH + dups, 3 sessions", "Three interleaved sessions; mismatch/identical/recv-only dups; the same seq number in different sessions is independent.",
          [(ss[0], [("s", [1, 2, 3]), ("dup", 3, "mismatch", 150), ("s", [4, 5]), ("dup", 5, "mismatch", 100), ("dup", 3, "same", 200), ("s", [6, 7, 8, 9])]),
           (ss[1], [("s", [1, 2, 3]), ("dup", 3, "recv", 200), ("dup", 3, "mismatch", 100), ("s", [4, 5, 6]), ("dup", 6, "mismatch", 100), ("s", [7, 8, 9])]),
           (ss[2], [("s", [1, 2]), ("dup", 2, "mismatch", 100), ("s", [3, 4, 5, 6, 7]), ("dup", 3, "same", 150), ("s", [8, 9]), ("dup", 9, "mismatch", 90)])], [R_ATO, R_MULE, R_FRZ])
    # g23 one invalid per 400 code, 1 session
    s = fill(base(2301, [R_ATO, R_MULE], cap=2), 12); s.tr(3, 24, 6000, "BEFTN"); s.tr(5, 40, 3000, "NPSB")
    night("g23", "Night g23: one invalid event per 400 code", "MALFORMED_JSON (raw), MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE, UNKNOWN_SESSION, UNKNOWN_ACCOUNT; each rejected event reuses a seq that a valid event takes later.",
          [(s, [("s", [1, 2]), ("raw", '{"session_id": "S-2301", "seq": '), ("rej", 3, "MISSING_FIELD"), ("rej", 3, "UNKNOWN_TYPE"), ("s", [3]), ("rej", 4, "INVALID_FIELD"), ("rej", 4, "UNKNOWN_SESSION"), ("s", [4]),
                ("rej", 5, "UNKNOWN_ACCOUNT"), ("s", [5, 6, 7, 8, 9, 10, 11, 12])])], [R_ATO, R_MULE])
    # g24 same, 2 sessions: invalid interleaved with other session's valid traffic
    a = fill(base(2401, [R_MULE], cap=1), 10); a.tr(3, 24, 6000, "BEFTN"); a.tr(6, 48, 4500, "NPSB")
    b = fill(base(2402, [R_ATO, R_MULE], cap=2), 10); b.tr(4, 32, 5200, "RTGS")
    night("g24", "Night g24: invalid events interleaved with a second session", "One invalid event per code (MALFORMED_JSON as a JSON string literal), no state leak into the other session.",
          [(a, [("s", [1, 2]), ("rej", 3, "UNKNOWN_ACCOUNT"), ("s", [3]), ("rej", 4, "MISSING_FIELD"), ("s", [4, 5]), ("rej", 6, "UNKNOWN_TYPE"), ("s", [6, 7, 8, 9, 10])]),
           (b, [("s", [1, 2, 3]), ("raw", '"hello"'), ("rej", 4, "INVALID_FIELD"), ("s", [4]), ("rej", 5, "UNKNOWN_SESSION"), ("s", [5, 6, 7, 8, 9, 10])])], [R_ATO, R_MULE])
    # g25 ooo + dup + invalid, 3 sessions
    ss = [fill(base(2501 + i, rn, cap), 11) for i, (rn, cap) in enumerate([([R_ATO, R_MULE], 1), ([R_MULE], 2), ([R_FRZ, R_MULE, R_ENUM], 2)])]
    ss[0].tr(4, 32, 9000, "BEFTN"); ss[1].tr(4, 32, 8000, "BEFTN"); ss[2].tr(5, 40, 5500, "RTGS")
    night("g25", "Night g25: ooo + dup + invalid, 3 sessions", "Three interleaved sessions mixing ooo blocks, dups and invalid events.",
          [(ss[0], [("s", [1, 2, 3]), ("ooo", [5, 4], 50), ("dup", 4, "same", 150), ("rej", 6, "MISSING_FIELD"), ("s", [6, 7, 8]), ("ooo", [11, 9, 10], 80)]),
           (ss[1], [("s", [1, 2]), ("ooo", [4, 3], 100), ("dup", 3, "recv", 200), ("s", [5, 6]), ("rej", 7, "UNKNOWN_TYPE"), ("s", [7, 8, 9, 10, 11])]),
           (ss[2], [("s", [1, 2, 3, 4]), ("rej", 5, "UNKNOWN_ACCOUNT"), ("ooo", [7, 5, 6], 60), ("dup", 7, "mismatch", 100), ("s", [8, 9, 10, 11])])], [R_ATO, R_MULE, R_FRZ, R_ENUM])
    # g26 lost + mismatch, 3 sessions
    ss = [fill(base(2601 + i, rn, cap), 12) for i, (rn, cap) in enumerate([([R_ATO, R_MULE], 2), ([R_MULE, R_FRZ], 1), ([R_ATO], 2)])]
    ss[0].tr(5, 40, 9000, "BEFTN"); ss[1].tr(4, 32, 7500, "BEFTN"); ss[2].sim(2, 8); ss[2].tr(4, 32, 60000, "NPSB", cp="X-new")
    night("g26", "Night g26: lost seqs + payload mismatch, 3 sessions", "Lost seqs with late copies in two sessions, mismatch/identical dups in the third, all interleaved.",
          [(ss[0], [("s", [1, 2, 3, 4]), ("gap", 5, [6, 7], 5600), ("s", [8, 9, 10, 11, 12])]),
           (ss[1], [("s", [1, 2, 3]), ("gap", 4, [5], 5500), ("dup", 3, "mismatch", 100), ("s", [6, 7, 8, 9]), ("gap", 10, [11, 12], 6000)]),
           (ss[2], [("s", [1, 2, 3, 4]), ("dup", 4, "mismatch", 150), ("dup", 4, "same", 200), ("s", [5, 6, 7, 8, 9, 10, 11, 12])])], [R_ATO, R_MULE, R_FRZ])
    # g27 ooo + lost + dup after RULES_UPDATE, 2 sessions
    a = fill(base(2701, [R_ATO, R_MULE], cap=1), 14); a.upd(6, 48, rules_list([R_ENUM, R_MULE], 10), "R-2"); a.tr(4, 32, 9000, "BEFTN"); a.tr(5, 40, 8000, "BEFTN"); a.upd(11, 88, rules_list([R_FRZ, R_MULE], 10), "R-3")
    b = fill(base(2702, [R_MULE], cap=2), 12); b.tr(4, 32, 6000, "BEFTN"); b.verdict(7, 56, 4, "FRAUD")
    night("g27", "Night g27: ooo + lost + dups after RULES_UPDATE", "RULES_UPDATE both inside an ooo block and lost+late; dups of pre-update transfers replay OLD responses.",
          [(a, [("s", [1, 2, 3]), ("ooo", [5, 4], 60), ("ooo", [7, 6], 40), ("dup", 4, "same", 200), ("dup", 5, "recv", 150), ("s", [8, 9]), ("gap", 10, [11, 12], 5800), ("dup", 11, "same", 120), ("s", [13, 14])]),
           (b, [("s", [1, 2, 3]), ("gap", 4, [5, 6], 5600), ("ooo", [8, 7], 100), ("dup", 7, "recv", 200), ("s", [9, 10, 11, 12])])], [R_ATO, R_MULE, R_ENUM, R_FRZ])
    # g28 everything, 3 sessions
    ss = [fill(base(2801 + i, rn, cap), 14) for i, (rn, cap) in enumerate([([R_ATO, R_MULE, R_FRZ], 1), ([R_MULE, R_ENUM], 2), ([R_ATO, R_MULE], 2)])]
    ss[0].tr(5, 40, 9000, "BEFTN"); ss[0].verdict(7, 56, 5, "FRAUD"); ss[0].upd(9, 72, rules_list([R_MULE, R_ATO], 10), "R-2")
    ss[1].tr(4, 32, 6000, "BEFTN"); ss[1].verdict(6, 48, 4, "LEGIT"); ss[1].sal(8, 64, 5000)
    ss[2].sim(2, 8); ss[2].tr(5, 40, 70000, "NPSB", cp="X-new")
    night("g28", "Night g28: everything, 3 sessions", "ooo, lost+late, dup after RULES_UPDATE, PAYLOAD_MISMATCH and invalid events across three interleaved sessions.",
          [(ss[0], [("s", [1, 2, 3, 4]), ("ooo", [6, 5], 50), ("ooo", [8, 7], 100), ("s", [9]), ("dup", 5, "same", 150), ("dup", 9, "mismatch", 100), ("gap", 10, [11, 12], 5600), ("s", [13, 14])]),
           (ss[1], [("s", [1, 2, 3]), ("rej", 4, "INVALID_FIELD"), ("s", [4, 5]), ("ooo", [7, 6], 30), ("dup", 6, "recv", 200), ("raw", "not json at all"), ("s", [8, 9, 10, 11, 12, 13, 14])]),
           (ss[2], [("s", [1, 2, 3, 4]), ("rej", 5, "UNKNOWN_SESSION"), ("s", [5, 6]), ("gap", 7, [8, 9], 5500), ("dup", 5, "mismatch", 150), ("s", [10, 11, 12, 13, 14])])], [R_ATO, R_MULE, R_FRZ, R_ENUM])
    (OUT / "rule_sidecar_g15_28.json").write_text(json.dumps(SIDECAR, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
