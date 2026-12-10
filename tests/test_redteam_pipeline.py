"""Second red-team pass over /decide: concurrency, gap chains, type edge cases (reuses helpers of test_pipeline_redteam)."""
import json
import pytest
from test_pipeline_redteam import ACK, T, env, login, run, start, transfer  # noqa: F401  (env = autouse fixture)


def test_concurrent_same_seq_all_get_first_answer_and_mismatch_409():
    async def go(post, raw):
        import asyncio
        await post(start(gap=300))
        return await asyncio.gather(*[post(transfer(3, 10)) for _ in range(5)], post(transfer(3, 11)), post(transfer(2, 10)))
    r = run(go)
    assert [x[1]["balance_after"] for x in r[:5]] == [99980] * 5
    assert r[5] == (409, {"error": "PAYLOAD_MISMATCH"}) and r[6][1]["balance_after"] == 99990


def test_consecutive_gaps_then_late_copies_stale_and_dup_ignores_received_at():
    async def go(post, raw):
        await post(start(gap=100))
        a = await post(transfer(5, 10))           # 2,3,4 never arrive
        late = await post(transfer(3, 10))
        dup = await post({**transfer(5, 10), "received_at": T(23, 59)})
        mism = await post(transfer(5, 10, memo="x"))
        return a, late, dup, mism
    a, late, dup, mism = run(go)
    assert a[0] == 200 and late == (409, {"error": "STALE_SEQ"}) and dup == a
    assert mism == (409, {"error": "PAYLOAD_MISMATCH"})


@pytest.mark.parametrize("patch", [
    {"ts": "2026-12-10T23:00:00Z"}, {"seq": 4.0}, {"seq": True}, {"session_id": ["a"]}, {"type": ["a"]},
    {"type": None}, {"amount": 10.0}, {"amount": True}, {"account_id": ["a"]}, {"amount": float("nan")},
])
def test_bad_scalars_are_400_never_500(patch):
    async def go(post, raw):
        await post(start())
        return await raw(json.dumps({**transfer(2, 10), **patch}).encode())
    st, text = run(go)
    assert st == 400 and json.loads(text)["error"] in ("INVALID_FIELD", "MISSING_FIELD")


def test_event_after_session_end_does_not_crash():
    async def go(post, raw):
        await post(start())
        end = {"session_id": "S", "seq": 2, "type": "SESSION_END", "ts": T(23), "received_at": T(23)}
        return await post(end), await post(transfer(3, 10))
    e, after = run(go)
    assert e == (200, ACK) and after[0] == 200
