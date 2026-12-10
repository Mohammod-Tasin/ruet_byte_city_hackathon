"""Red-team of the whole /decide pipeline through the real ASGI app.

Rule texts are JSON bodies (RL §1.1 compiled form) parsed by a stub compile_text, so no LLM is ever called.
A text of "FAIL" makes the compile fail (422).
"""
import asyncio, json
import httpx
import pytest

from app import compiler, sequencer
from app.main import app
from app.session import SESSIONS

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    SESSIONS.clear(); sequencer._RT.clear()

    async def fake_text(text, _deadline=None):
        if text == "FAIL":
            raise compiler.CompileError("stub")
        return compiler.validate_compiled(json.loads(text))

    monkeypatch.setattr(compiler, "compile_text", fake_text)
    monkeypatch.setattr(compiler, "_config", lambda: [])
    yield
    SESSIONS.clear(); sequencer._RT.clear()


def T(hh, mm=0, day=10):
    return f"2026-12-{day:02d}T{hh:02d}:{mm:02d}:00+06:00"


def cust(cid="C-1"):
    return {"id": cid, "segment": "GENERAL", "age_band": "26-35", "account_age_days": 900,
            "last_active_days": 1, "avg_monthly_out": 30000, "home_geo": "Dhaka"}


def rule(rid, when, decision, reason="NONE", freeze=False, stop=False, prio=10, enabled=True):
    body = {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze}, "stop": stop}
    return {"id": rid, "priority": prio, "enabled": enabled, "text": json.dumps(body)}


def ruleset(*rules, default=("APPROVE", "NONE"), version="R-1"):
    return {"version": version, "default": {"decision": default[0], "reason": default[1]}, "rules": list(rules)}


def start(sid="S", rules=None, cap=5, gap=1500, accounts=None):
    return {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": T(22), "received_at": T(22),
            "config": {"night_start": T(22), "night_end": T(4, day=11), "hold_capacity_per_hour": cap,
                       "gap_timeout_ms": gap,
                       "accounts": accounts or [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
                                                {"account_id": "A-2", "customer_id": "C-2", "balance": 500}],
                       "rules": rules or ruleset()}}


def transfer(seq, amount, sid="S", ts=None, rail="NPSB", to="X-9", acc="A-1", cid="C-1", **kw):
    ts = ts or T(23, seq)
    return {"session_id": sid, "seq": seq, "type": "TRANSFER", "ts": ts, "received_at": ts,
            "customer": cust(cid), "account_id": acc, "amount": amount, "rail": rail, "device_id": "D-1",
            "geo": "Dhaka", "counterparty": {"account_id": to, "bank": "B", "name": "N", "first_seen": None},
            "memo": None, **kw}


def salary(seq, amount, sid="S", acc="A-1", cid="C-1"):
    return {"session_id": sid, "seq": seq, "type": "SALARY_CREDIT", "ts": T(23, seq), "received_at": T(23, seq),
            "customer": cust(cid), "account_id": acc, "amount": amount, "source": "ACME"}


def login(seq, sid="S", ts=None, success=True):
    ts = ts or T(23, seq)
    return {"session_id": sid, "seq": seq, "type": "LOGIN", "ts": ts, "received_at": ts,
            "customer": cust(), "device_id": "D-1", "geo": "Dhaka", "success": success}


def verdict(seq, ref, v, sid="S"):
    return {"session_id": sid, "seq": seq, "type": "ANALYST_VERDICT", "ts": T(23, seq), "received_at": T(23, seq),
            "ref_seq": ref, "verdict": v}


def rules_update(seq, rules, sid="S"):
    return {"session_id": sid, "seq": seq, "type": "RULES_UPDATE", "ts": T(23, seq), "received_at": T(23, seq),
            "rules": rules}


AMT_GTE = lambda n: {"fact": "event.amount", "op": "gte", "value": n}  # noqa: E731
TRUE = {"all": []}


def run(fn):
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            async def post(ev):
                r = await c.post("/decide", json=ev)
                return r.status_code, r.json()

            async def raw(data, ctype="application/json"):
                r = await c.post("/decide", content=data, headers={"content-type": ctype})
                return r.status_code, r.text
            return await fn(post, raw)
    return asyncio.run(go())


# ------------------------------------------------------------------ response shape

def test_ack_bodies_exact():
    async def go(post, raw):
        out = [await post(start()), await post(login(2)),
               await post(rules_update(3, ruleset())), await post(verdict(4, 2, "FRAUD")),
               await post({"session_id": "S", "seq": 5, "type": "SESSION_END", "ts": T(23, 5), "received_at": T(23, 5)})]
        return out
    for st, body in run(go):
        assert (st, body) == (200, ACK)


def test_money_in_shape():
    async def go(post, raw):
        await post(start(rules=ruleset(rule("R", TRUE, "DECLINE", "MULE_ACTIVITY"))))
        return await post(salary(2, 700))
    st, b = run(go)
    assert st == 200 and b["decision"] == "APPROVE" and b["reason_codes"] == ["NONE"]
    assert b["matched_rules"] == [] and b["actions"] == [] and b["balance_after"] == 100700
    assert isinstance(b["explanation"], str) and b["explanation"]
    assert b.get("facts") in (None, {})


def test_facts_never_echo_event_fields():
    # Problem §8.2: "Do not echo event.* fields, disabled rules' facts, or features no rule reads."
    rs = ruleset(rule("R1", {"any": [AMT_GTE(50000), {"fact": "f.out_count_10m", "op": "gte", "value": 1}]},
                      "HOLD", "ACCOUNT_TAKEOVER"),
                 rule("R2", {"fact": "f.failed_logins_45m", "op": "gte", "value": 1}, "DECLINE", enabled=False))
    async def go(post, raw):
        await post(start(rules=rs))
        return await post(transfer(2, 60000))
    st, b = run(go)
    assert b["decision"] == "HOLD" and b["matched_rules"] == ["R1"]
    assert b["facts"] == {"f.out_count_10m": 0}


# ------------------------------------------------------------------ ledger / pipeline steps

def test_freeze_then_frozen_and_money_in_still_credits():
    rs = ruleset(rule("FRZ", AMT_GTE(10000), "DECLINE", "ACCOUNT_TAKEOVER", freeze=True, stop=True))
    async def go(post, raw):
        await post(start(rules=rs))
        a = await post(transfer(2, 20000))
        b = await post(salary(3, 1000))
        c = await post(transfer(4, 10))
        return a, b, c
    (_, a), (_, b), (_, c) = run(go)
    assert a["decision"] == "DECLINE" and a["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert a["balance_after"] == 100000
    assert b["decision"] == "APPROVE" and b["balance_after"] == 101000
    assert c["decision"] == "DECLINE" and c["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert c["matched_rules"] == [] and c["actions"] == [] and c["balance_after"] == 101000


def test_freeze_only_on_final_decline():
    # HOLD wins? no: DECLINE is most severe. A freeze rule that is not DECLINE cannot exist; but a matched
    # DECLINE without freeze + nothing else -> no freeze.
    rs = ruleset(rule("D", AMT_GTE(1), "DECLINE", "MULE_ACTIVITY"))
    async def go(post, raw):
        await post(start(rules=rs))
        return await post(transfer(2, 5))
    _, b = run(go)
    assert b["decision"] == "DECLINE" and b["actions"] == [] and "A-1" not in SESSIONS["S"].frozen


def test_insufficient_funds_before_rules():
    rs = ruleset(rule("FRZ", TRUE, "DECLINE", "ACCOUNT_TAKEOVER", freeze=True))
    async def go(post, raw):
        await post(start(rules=rs))
        return await post(transfer(2, 600, acc="A-2", cid="C-2"))
    _, b = run(go)
    assert b["reason_codes"] == ["INSUFFICIENT_FUNDS"] and b["matched_rules"] == [] and b["actions"] == []
    assert b["balance_after"] == 500 and "A-2" not in SESSIONS["S"].frozen


def test_hold_capacity_hour_keys():
    rs = ruleset(rule("H", TRUE, "HOLD", "MULE_ACTIVITY"))
    async def go(post, raw):
        await post(start(rules=rs, cap=1))
        r = [await post(transfer(2, 100, ts=T(23, 10))),   # HOLD, uses 23h
             await post(transfer(3, 100, ts=T(23, 59))),   # APPROVE capacity exceeded
             await post(verdict(4, 2, "FRAUD")),           # capacity never comes back
             await post(transfer(5, 100, ts="2026-12-10T23:59:59+06:00")),
             await post(transfer(6, 100, ts=T(0, 0, day=11)))]  # new Dhaka hour
        return r
    r = [b for _, b in run(go)]
    assert r[0]["decision"] == "HOLD" and r[0]["balance_after"] == 99900
    assert r[1]["decision"] == "APPROVE" and r[1]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert r[1]["matched_rules"] == ["H"] and r[1]["balance_after"] == 99800
    assert r[3]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"] and r[3]["balance_after"] == 99800  # 99900 after release
    assert r[4]["decision"] == "HOLD"


def test_internal_transfer_credit_paths():
    rs = ruleset(rule("H", AMT_GTE(1000), "HOLD", "MULE_ACTIVITY"))
    async def go(post, raw):
        await post(start(rules=rs))
        out = [await post(transfer(2, 100, rail="INTERNAL", to="A-2")),   # APPROVE -> A-2 = 600
               await post(transfer(3, 2000, rail="INTERNAL", to="A-2")),  # HOLD -> no credit yet
               await post(transfer(4, 3000, rail="INTERNAL", to="A-2")),  # HOLD
               await post(salary(5, 1, acc="A-2", cid="C-2")),            # A-2 = 601
               await post(verdict(6, 3, "LEGIT")),                        # A-2 += 2000
               await post(verdict(7, 4, "FRAUD")),                        # A-1 += 3000
               await post(verdict(8, 3, "LEGIT")),                        # closed: no effect
               await post(verdict(9, 2, "LEGIT")),                        # not a hold
               await post(salary(10, 1, acc="A-2", cid="C-2")),
               await post(salary(11, 1))]
        return out
    r = [b for _, b in run(go)]
    assert r[0]["balance_after"] == 99900 and r[3]["balance_after"] == 601
    assert r[1]["decision"] == "HOLD" and r[1]["balance_after"] == 97900
    assert r[2]["balance_after"] == 94900
    assert all(x == ACK for x in r[4:8])
    assert r[8]["balance_after"] == 2602
    assert r[9]["balance_after"] == 97901


def test_fraud_verdict_marks_payee_even_if_approved():
    rs = ruleset(rule("CF", {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True}, "DECLINE", "MULE_ACTIVITY"))
    async def go(post, raw):
        await post(start(rules=rs))
        a = await post(transfer(2, 100, to="X-7"))
        await post(verdict(3, 2, "FRAUD"))
        b = await post(transfer(4, 100, to="X-7"))
        c = await post(transfer(5, 100, to="X-8"))
        return a, b, c
    (_, a), (_, b), (_, c) = run(go)
    assert a["decision"] == "APPROVE" and a["facts"] == {"counterparty.confirmed_fraud": False}
    assert b["decision"] == "DECLINE" and b["facts"] == {"counterparty.confirmed_fraud": True}
    assert c["decision"] == "APPROVE"


# ------------------------------------------------------------------ rulesets / 422

def test_rules_update_fail_keeps_old_ruleset_and_dup_replays_422():
    old = ruleset(rule("OLD", TRUE, "DECLINE", "MULE_ACTIVITY"))
    async def go(post, raw):
        await post(start(rules=old))
        u = await post(rules_update(2, ruleset(rule("NEW", {"fact": "x", "op": "is_missing"}, "FAIL"))))
        bad = rules_update(3, {"version": "R-2", "default": {"decision": "APPROVE", "reason": "NONE"},
                               "rules": [{"id": "Z", "priority": 1, "enabled": True, "text": "FAIL"}]})
        f1 = await post(bad)
        t = await post(transfer(4, 10))
        f2 = await post(bad)
        return u, f1, t, f2
    u, f1, t, f2 = run(go)
    assert f1 == f2 == (422, {"error": "COMPILATION_FAILED"})
    assert t[1]["matched_rules"] == ["OLD"] and t[1]["decision"] == "DECLINE"


def test_failed_session_start_uses_raw_default():
    rs = {"version": "R-1", "default": {"decision": "HOLD", "reason": "MULE_ACTIVITY"},
          "rules": [{"id": "Z", "priority": 1, "enabled": True, "text": "FAIL"}]}
    async def go(post, raw):
        s = await post(start(rules=rs, cap=0))
        a = await post(transfer(2, 10))
        return s, a
    s, (_, a) = run(go)
    assert s == (422, {"error": "COMPILATION_FAILED"})
    # default HOLD, capacity 0 -> APPROVE HOLD_CAPACITY_EXCEEDED
    assert a["decision"] == "APPROVE" and a["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"] and a["matched_rules"] == []


def test_duplicate_after_rules_update_replays_stored_response():
    async def go(post, raw):
        await post(start(rules=ruleset(rule("D", TRUE, "DECLINE", "MULE_ACTIVITY"))))
        first = await post(transfer(2, 10))
        await post(rules_update(3, ruleset()))
        dup = await post({**transfer(2, 10), "received_at": T(23, 40)})
        mism = await post(transfer(2, 11))
        return first, dup, mism
    first, dup, mism = run(go)
    assert first == dup and first[1]["decision"] == "DECLINE"
    assert mism == (409, {"error": "PAYLOAD_MISMATCH"})


def test_out_of_order_across_rules_update():
    async def go(post, raw):
        await post(start(rules=ruleset()))
        t3 = asyncio.create_task(post(transfer(3, 10)))
        await asyncio.sleep(0.05)
        u = await post(rules_update(2, ruleset(rule("D", TRUE, "DECLINE", "MULE_ACTIVITY"))))
        return u, await t3
    u, (_, b) = run(go)
    assert u == (200, ACK) and b["decision"] == "DECLINE"


# ------------------------------------------------------------------ sequencing / validation

def test_400_does_not_take_turn_then_gap_and_stale():
    async def go(post, raw):
        await post(start(gap=200))
        bad = transfer(2, 10); del bad["amount"]
        e1 = await post(bad)
        ok = await post(transfer(2, 10))
        r4 = await post(transfer(4, 10))  # 3 never comes -> given up after 200 ms
        late = await post(transfer(3, 10))
        dup_late = await post(transfer(3, 99))
        return e1, ok, r4, late, dup_late
    e1, ok, r4, late, dup_late = run(go)
    assert e1 == (400, {"error": "MISSING_FIELD"}) and ok[0] == 200 and r4[0] == 200
    assert r4[1]["balance_after"] == 99980
    assert late == dup_late == (409, {"error": "STALE_SEQ"})


def test_unknown_session_and_account():
    async def go(post, raw):
        a = await post(login(2, sid="NOPE"))
        await post(start())
        b = await post(transfer(2, 10, rail="INTERNAL", to="A-404"))
        c = await post(transfer(2, 10, acc="A-404"))
        return a, b, c
    a, b, c = run(go)
    assert a == (400, {"error": "UNKNOWN_SESSION"})
    assert b == c == (400, {"error": "UNKNOWN_ACCOUNT"})


@pytest.mark.parametrize("data,ctype", [
    (b"not json", "application/json"), (b"[1,2]", "application/json"), (b"", "text/plain"),
    (b'"str"', "application/json"), (b"null", "application/json"), (b"\xff\xfe\x00", "application/json"),
    (b"[" * 100000 + b"]" * 100000, "application/json"), (b'{"a":' * 50000 + b"1" + b"}" * 50000, "application/json"),
    (b'{"seq": 1' + b"0" * 5000 + b"}", "application/json"), (b'{"session_id":"S"}', "text/plain"),
], ids=["text", "list", "empty", "str", "null", "badutf8", "deeplist", "deepobj", "hugeint", "textplain"])
def test_junk_bodies_never_500(data, ctype):
    async def go(post, raw):
        return await raw(data, ctype)
    st, text = run(go)
    assert st == 400, (st, text[:200])
    assert json.loads(text)["error"] in ("MALFORMED_JSON", "MISSING_FIELD", "INVALID_FIELD")


def test_unicode_memo_and_huge_amount():
    rs = ruleset(rule("M", {"fact": "event.memo", "op": "contains_any", "value": ["বিকাশ"]}, "HOLD", "SOCIAL_ENGINEERING_SCAM"))
    async def go(post, raw):
        await post(start(rules=rs, accounts=[{"account_id": "A-1", "customer_id": "C-1", "balance": 2 ** 70}]))
        a = await post(transfer(2, 2 ** 64, memo="টাকা বিকাশ এ পাঠান 😀"))
        return a
    st, b = run(go)
    assert st == 200 and b["decision"] == "HOLD" and b["balance_after"] == 2 ** 70 - 2 ** 64


def test_two_sessions_concurrently_isolated():
    async def go(post, raw):
        await asyncio.gather(post(start("P")), post(start("Q")))
        res = await asyncio.gather(*[post(transfer(s, 30000, sid=sid)) for s in (5, 4, 3, 2) for sid in ("P", "Q")])
        return res
    res = run(go)
    by = {}
    for (st, b), (s, sid) in zip(res, [(s, sid) for s in (5, 4, 3, 2) for sid in ("P", "Q")]):
        by[(sid, s)] = b
    for sid in "PQ":
        assert [by[(sid, s)]["decision"] for s in (2, 3, 4, 5)] == ["APPROVE"] * 3 + ["DECLINE"]
        assert by[(sid, 5)]["reason_codes"] == ["INSUFFICIENT_FUNDS"] and by[(sid, 4)]["balance_after"] == 10000


def test_session_start_twice():
    async def go(post, raw):
        a = await post(start())
        b = await post({**start(), "received_at": T(22, 1)})
        c = await post(start(cap=9))
        return a, b, c
    a, b, c = run(go)
    assert a == b == (200, ACK) and c == (409, {"error": "PAYLOAD_MISMATCH"})


def test_two_consecutive_lost_seqs_given_up():
    async def go(post, raw):
        await post(start(gap=150))
        r = await post(transfer(4, 10))  # 2 and 3 never come; each slot waits its own gap
        return r, await post(transfer(2, 10)), await post(transfer(3, 10))
    r, l2, l3 = run(go)
    assert r[0] == 200 and l2 == l3 == (409, {"error": "STALE_SEQ"})
    assert SESSIONS["S"].given_up == {2, 3}


@pytest.mark.skip(reason="AMBIGUOUS: duplicate whose only difference is an unlisted extra field (§7.2 'Ignore them') "
                         "-> replay or 409 PAYLOAD_MISMATCH? We answer 409.")
def test_ambiguous_extra_field_duplicate():
    pass


@pytest.mark.skip(reason="AMBIGUOUS: several matched rules without stop -> which decision wins (DECISIONS.md #1, pending).")
def test_ambiguous_multi_match_decision():
    pass
