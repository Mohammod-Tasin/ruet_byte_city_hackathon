import asyncio, random, time
import pytest
from app import sequencer
from app.models import CompiledRuleset
from app.session import SESSIONS


@pytest.fixture(autouse=True)
def stubs(monkeypatch):
    SESSIONS.clear(); sequencer._RT.clear()
    calls = []

    def process(session, event):
        calls.append((session.session_id, event["seq"]))
        return 200, {"decision": "ACK", "n": len(calls), "seq": event["seq"]}

    async def compile_ok(rules):
        return CompiledRuleset("R", {"decision": "APPROVE", "reason": "NONE"}, [])

    monkeypatch.setattr(sequencer.bank, "process", process)
    monkeypatch.setattr(sequencer, "compile_ruleset", compile_ok)
    yield calls
    SESSIONS.clear(); sequencer._RT.clear()


TS = "2026-12-10T22:30:00+06:00"
CUST = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 100,
        "last_active_days": 1, "avg_monthly_out": 0, "home_geo": "Dhaka"}


def start(sid="S", gap=1500):
    return {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": TS, "received_at": TS,
            "config": {"night_start": TS, "night_end": "2026-12-11T04:00:00+06:00",
                       "hold_capacity_per_hour": 5, "gap_timeout_ms": gap, "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 10}],
                       "rules": {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []}}}


def ev(seq, sid="S", **kw):
    return {"session_id": sid, "seq": seq, "type": "LOGIN", "ts": TS, "received_at": TS,
            "customer": CUST, "device_id": "D-1", "geo": "Dhaka", "success": True, **kw}


def run(coro):
    return asyncio.run(coro)


def test_in_order(stubs):
    async def go():
        assert (await sequencer.submit(start()))[0] == 200
        return [await sequencer.submit(ev(i)) for i in (2, 3, 4)]
    res = run(go())
    assert [r[0] for r in res] == [200] * 3
    assert [c[1] for c in stubs] == [2, 3, 4]


def test_out_of_order(stubs):
    async def go():
        await sequencer.submit(start())
        t4 = asyncio.create_task(sequencer.submit(ev(4)))
        await asyncio.sleep(0.05)
        assert not t4.done() and stubs == []  # 4 waits for 3 (and 2)
        t3 = asyncio.create_task(sequencer.submit(ev(3)))
        await asyncio.sleep(0.05)
        assert not t3.done()
        r2 = await sequencer.submit(ev(2))
        return r2, await t3, await t4
    run(go())
    assert [c[1] for c in stubs] == [2, 3, 4]


def test_lost_seq_given_up_then_stale(stubs):
    async def go():
        await sequencer.submit(start(gap=200))
        t0 = time.monotonic()
        r3 = await sequencer.submit(ev(3))  # seq 2 never comes
        waited = time.monotonic() - t0
        late = await sequencer.submit(ev(2))
        return r3, waited, late
    r3, waited, late = run(go())
    assert r3[0] == 200 and 0.15 <= waited < 1.0
    assert late == (409, {"error": "STALE_SEQ"})
    assert [c[1] for c in stubs] == [3]
    assert SESSIONS["S"].given_up == {2}


def test_duplicates_identical_response(stubs):
    async def go():
        await sequencer.submit(start())
        first = asyncio.create_task(sequencer.submit(ev(3)))
        await asyncio.sleep(0.02)
        dup_before = asyncio.create_task(sequencer.submit({**ev(3), "received_at": "2026-12-10T22:31:00+06:00"}))
        await asyncio.sleep(0.02)
        await sequencer.submit(ev(2))
        r1, rd = await first, await dup_before
        dup_after = await sequencer.submit({**ev(3), "received_at": "2026-12-10T22:32:00+06:00"})
        return r1, rd, dup_after
    r1, rd, da = run(go())
    assert r1 == rd == da
    assert [c[1] for c in stubs] == [2, 3]  # processed once


def test_duplicate_different_payload(stubs):
    async def go():
        await sequencer.submit(start())
        waiting = asyncio.create_task(sequencer.submit(ev(3, device_id="D1")))
        await asyncio.sleep(0.02)
        m_pending = await sequencer.submit(ev(3, device_id="D2"))
        await sequencer.submit(ev(2))
        await waiting
        m_done = await sequencer.submit(ev(3, device_id="D2"))
        return m_pending, m_done
    mp, md = run(go())
    assert mp == md == (409, {"error": "PAYLOAD_MISMATCH"})


def test_two_sessions_isolated(stubs):
    async def go():
        await asyncio.gather(sequencer.submit(start("A")), sequencer.submit(start("B")))
        a3 = asyncio.create_task(sequencer.submit(ev(3, "A")))
        b2 = await sequencer.submit(ev(2, "B"))  # B progresses while A waits on its seq 2
        await asyncio.sleep(0.02)
        assert not a3.done()
        await sequencer.submit(ev(2, "A"))
        return b2, await a3
    run(go())
    assert stubs == [("B", 2), ("A", 2), ("A", 3)]
    assert SESSIONS["A"].next_seq == 4 and SESSIONS["B"].next_seq == 3


def test_422_takes_its_turn(stubs, monkeypatch):
    async def bad(rules):
        raise sequencer.CompileError("x")
    monkeypatch.setattr(sequencer, "compile_ruleset", bad)

    async def go():
        r1 = await sequencer.submit(start())
        r1b = await sequencer.submit(start())
        r2 = await sequencer.submit(ev(2))
        return r1, r1b, r2
    r1, r1b, r2 = run(go())
    assert r1 == r1b == (422, {"error": "COMPILATION_FAILED"}) and r2[0] == 200
    assert SESSIONS["S"].ruleset is None and SESSIONS["S"].next_seq == 3


def test_rush_hour_30_concurrent(stubs, monkeypatch):
    def slow(session, event):
        stubs.append(event["seq"]); return 200, {"decision": "ACK", "seq": event["seq"]}
    monkeypatch.setattr(sequencer.bank, "process", slow)

    async def go():
        await sequencer.submit(start())
        seqs = list(range(2, 32)); random.Random(1).shuffle(seqs)
        t0 = time.monotonic()
        res = await asyncio.gather(*(sequencer.submit(ev(s)) for s in seqs))
        return seqs, res, time.monotonic() - t0
    seqs, res, took = run(go())
    assert took < 8 and all(r[0] == 200 for r in res)
    assert [r[1]["seq"] for r in res] == seqs  # each caller got its own response
    assert stubs == list(range(2, 32))         # processed strictly in order


def test_gap_gives_up_all_missing_at_once(stubs):
    async def go():
        await sequencer.submit(start(gap=300))
        t0 = time.monotonic()
        r = await sequencer.submit(ev(8))  # 2..7 lost
        waited = time.monotonic() - t0
        late = [await sequencer.submit(ev(i)) for i in range(2, 8)]
        return r, waited, late
    r, waited, late = run(go())
    assert r[0] == 200 and 0.25 <= waited < 1.0
    assert late == [(409, {"error": "STALE_SEQ"})] * 6
    assert SESSIONS["S"].given_up == set(range(2, 8)) and [c[1] for c in stubs] == [8]


def test_duplicate_ignores_unknown_fields_and_received_at(stubs):
    async def go():
        await sequencer.submit(start())
        r1 = await sequencer.submit(ev(2))
        d = ev(2, mystery="x", received_at="2026-12-10T23:00:00+06:00")
        d["customer"] = {**CUST, "extra": 1}
        return r1, await sequencer.submit(d)
    r1, r2 = run(go())
    assert r1 == r2 and [c[1] for c in stubs] == [2]


def test_duplicate_defined_field_mismatch(stubs):
    async def go():
        await sequencer.submit(start())
        await sequencer.submit(ev(2))
        a = await sequencer.submit(ev(2, geo="Khulna"))
        b = await sequencer.submit({**ev(2), "customer": {**CUST, "home_geo": "Sylhet"}})
        c = await sequencer.submit({**ev(2), "ts": "2026-12-10T22:30:01+06:00"})
        return a, b, c
    assert run(go()) == ((409, {"error": "PAYLOAD_MISMATCH"}),) * 3
