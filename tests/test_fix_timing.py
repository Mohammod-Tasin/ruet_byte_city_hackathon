import asyncio, time, pytest
from app import compiler, sequencer
from app.compiler import CompileError, CompileUnavailable
from app.session import SESSIONS

RULES = {"version": "v", "default": {"decision": "APPROVE", "reason": "NONE"},
         "rules": [{"id": "R1", "priority": 1, "enabled": True, "text": "uncached rule text zz1"}]}


def _start(sid, rules=RULES, **cfg):
    return {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": "2026-12-10T22:30:00+06:00",
            "received_at": "2026-12-10T22:30:00+06:00",
            "config": {"night_start": "2026-12-10T22:30:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
                       "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500, "accounts": [{"account_id": "A", "customer_id": "C", "balance": 100}], "rules": rules, **cfg}}


def _txn(sid, seq):
    return {"session_id": sid, "seq": seq, "type": "TRANSFER", "ts": "2026-12-10T23:20:00+06:00", "received_at": "2026-12-10T23:20:03+06:00", "account_id": "A",
            "amount": 1, "rail": "NPSB", "device_id": "D-1", "geo": "Dhaka", "memo": "m",
            "customer": {"id": "C", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 1460, "last_active_days": 1,
                         "avg_monthly_out": 30000, "home_geo": "Rajshahi"},
            "counterparty": {"account_id": "Z", "bank": "Eastern Bank", "name": "Rakib", "first_seen": None}}


def test_unset_provider_acks_and_pends(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    st, body = asyncio.run(sequencer.submit(_start("ft1")))
    assert st == 200 and SESSIONS["ft1"].ruleset.pending


def test_bad_structure_still_422(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    st, _ = asyncio.run(sequencer.submit(_start("ft2", rules={"default": {"decision": "X"}, "rules": []})))
    assert st == 422


def test_timeout_acks_pending(monkeypatch):
    async def hang(_):
        await asyncio.sleep(10)
    monkeypatch.setattr(sequencer, "compile_ruleset", hang)
    monkeypatch.setattr(sequencer, "COMPILE_BUDGET_S", 0.1)
    st, _ = asyncio.run(sequencer.submit(_start("ft3")))
    assert st == 200 and SESSIONS["ft3"].ruleset.pending


def test_plain_compile_error_422(monkeypatch):
    async def bad(_):
        raise CompileError("x")
    monkeypatch.setattr(sequencer, "compile_ruleset", bad)
    assert asyncio.run(sequencer.submit(_start("ft4")))[0] == 422


def test_llm_down_events_fast(monkeypatch):
    async def hang(text, _d=None):
        await asyncio.sleep(30)
    monkeypatch.setattr(compiler, "compile_text", hang)
    monkeypatch.setattr(sequencer, "COMPILE_BUDGET_S", 0.2)

    async def run():
        await sequencer.submit(_start("ft5"))
        out = []
        for i in range(2, 32):
            t = time.monotonic()
            st, _ = await sequencer.submit(_txn("ft5", i))
            out.append((st, time.monotonic() - t))
        return out
    t0 = time.monotonic()
    out = asyncio.run(run())
    assert all(st == 200 and d < 2 for st, d in out) and time.monotonic() - t0 < 5


def test_gap_clamp():
    class S: config = {"gap_timeout_ms": 10**9}
    called = []
    async def fake(d): called.append(d); raise asyncio.CancelledError
    orig = asyncio.sleep
    asyncio.sleep = fake
    try:
        asyncio.run(sequencer._gap(S(), sequencer._Runtime(), 1))
    finally:
        asyncio.sleep = orig
    assert called == [60.0]
