"""Partial rule compilation: LLM quota failures leave rules 'pending'; ACK still; compiled at the next money event."""
import asyncio
import copy
import hashlib
import json
from pathlib import Path

import httpx
import pytest

from app import compiler, sequencer
from app.session import SESSIONS

NIGHT = json.loads(Path("tests/nights/night_4_freeze.json").read_text(encoding="utf-8"))["deliveries"]
CACHE = json.loads(Path("tests/nights/rule_cache.json").read_text(encoding="utf-8"))
EVS = [d["event"] for d in NIGHT]
START = EVS[0]
RULE = START["config"]["rules"]["rules"][0]
TRANSFER = next(e for e in EVS if e["type"] == "TRANSFER" and e["session_id"] == "S-401")


class FakeLLM:
    def __init__(self):
        self.down, self.bad, self.calls = True, False, 0

    async def __call__(self, text, prov, key, model):
        self.calls += 1
        if self.down:
            raise httpx.HTTPStatusError("x", request=httpx.Request("POST", "http://x"), response=httpx.Response(429))
        if self.bad:
            return "not json"
        return json.dumps(CACHE[hashlib.sha256(text.encode("utf-8")).hexdigest()])


@pytest.fixture
def llm(monkeypatch, tmp_path):
    f = FakeLLM()
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_KEYS", "k1")
    monkeypatch.setenv("LLM_MODELS", "m1")
    for v in ("LLM_FALLBACK_KEY", "LLM_FALLBACKS", "MISTRAL_KEY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("COMPILE_CACHE_PATH", str(tmp_path / "c.json"))
    monkeypatch.setattr(compiler, "_mem", {})
    monkeypatch.setattr(compiler, "_cache_loaded", False)
    monkeypatch.setattr(compiler, "_exhausted", {})
    monkeypatch.setattr(compiler, "_call_llm", f)
    SESSIONS.clear(); sequencer._RT.clear()
    yield f
    SESSIONS.clear(); sequencer._RT.clear()


def play(events):
    async def go():
        return [await sequencer.submit(copy.deepcopy(e)) for e in events]
    return asyncio.run(go())


def prefix_before(transfer):
    return [e for e in EVS if e["session_id"] == "S-401" and e["seq"] < transfer["seq"]]


def test_partial_compile_acks_and_rule_stays_pending(llm):
    (st,) = play([START])
    assert st == (200, {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []})
    rs = SESSIONS["S-401"].ruleset
    assert rs.rules == [] and rs.pending == [{"id": RULE["id"], "priority": RULE["priority"], "enabled": True,
                                              "text": RULE["text"]}]


def test_pending_rule_compiled_at_next_money_event(llm):
    play(prefix_before(TRANSFER))  # LLM down: events run without the pending rule
    s = SESSIONS["S-401"]
    assert s.ruleset.pending and not s.ruleset.rules
    llm.down = False
    compiler._exhausted.clear()  # the 60 s cooldown after the 429 has passed
    status, body = play([TRANSFER])[0]
    assert status == 200
    assert not s.ruleset.pending and [r.id for r in s.ruleset.rules] == [RULE["id"]]
    want = next(d["body"] for d in NIGHT if d["event"]["session_id"] == "S-401" and d["event"]["seq"] == TRANSFER["seq"])
    assert body["decision"] == want["decision"] and body["matched_rules"] == want["matched_rules"]


def test_still_down_evaluates_without_rule(llm):
    play(prefix_before(TRANSFER))
    status, body = play([TRANSFER])[0]
    assert status == 200 and body["matched_rules"] == []
    assert SESSIONS["S-401"].ruleset.pending


def test_invalid_output_twice_is_422(llm):
    llm.down, llm.bad = False, True
    (st,) = play([START])
    assert st == (422, {"error": "COMPILATION_FAILED"})


def test_rules_update_duplicate_replays_ack(llm):
    play([START])
    upd = {"session_id": "S-401", "seq": 2, "type": "RULES_UPDATE", "ts": START["ts"], "received_at": START["ts"],
           "rules": START["config"]["rules"]}

    async def go():
        a = await sequencer.submit(copy.deepcopy(upd))
        n = llm.calls
        b = await sequencer.submit(copy.deepcopy(upd))
        return a, b, n
    a, b, n = asyncio.run(go())
    assert a[0] == 200 and a == b and llm.calls == n  # replayed, not recompiled
