import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
import replay_night as rn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NIGHTS = ROOT / "tests" / "nights"
DOC0 = ROOT / "docs" / "Night_Watch_Night_0.json"


def fake(target, mutate=None, sent=None):
    """MockTransport replaying expected responses keyed by event content minus session_id."""
    table = {}
    for _, n in rn.find_nights(target):
        for d in n["deliveries"]:
            ev = d["event"]
            if isinstance(ev, dict):
                ev = {k: v for k, v in ev.items() if k != "session_id"}
            table.setdefault(json.dumps(ev, sort_keys=True), []).append((d["status"], d["body"]))
    started = set()

    def handler(req):
        raw = req.content.decode()
        ev = None
        try:
            ev = json.loads(raw)
            key = json.dumps({k: v for k, v in ev.items() if k != "session_id"}, sort_keys=True) \
                if isinstance(ev, dict) else json.dumps(raw)
            seq = ev.get("seq") if isinstance(ev, dict) else None
        except Exception:
            key, seq = json.dumps(raw), None
        if sent is not None:
            sent.append(seq)
        cands = table[key]
        if isinstance(ev, dict) and ev.get("type") == "SESSION_START":
            started.add(ev["session_id"])
        unknown = isinstance(ev, dict) and ev.get("session_id") not in started
        status, body = next((c for c in cands if (c[1].get("error") == "UNKNOWN_SESSION") == unknown), cands[0])
        if mutate:
            body = mutate(body)
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler)


def go(target, **kw):
    lines = []
    sleeps = []

    async def no_sleep(s):
        sleeps.append(s)

    rn._sleep, old = no_sleep, rn._sleep
    try:
        res = asyncio.run(rn.run(str(target), "http://127.0.0.1:8000", transport=fake(target, **kw), out=lines.append))
    finally:
        rn._sleep = old
    return res, lines, sleeps


def test_all_nights_pass_and_detection():
    names = [n for n, _ in rn.find_nights(NIGHTS)]
    assert len(names) == 8 and "rule_cache.json" not in names and "rule_texts.json" not in names
    (p, f), lines, _ = go(NIGHTS)
    assert f == 0 and p > 100, [x for x in lines if x.startswith("FAIL")]


def test_night0_pass():
    (p, f), _, _ = go(DOC0)
    assert (p, f) == (7, 0)


def test_send_orders():
    sent = []
    go(NIGHTS / "night_6_gap_stale.json", sent=sent)
    assert sent == [1, 2, 3, 5, 6, 4, 7, 8, 10, 11, 9, 12, 13]
    sent.clear()
    go(NIGHTS / "night_5_out_of_order.json", sent=sent)
    assert sent[:3] == [1, 2, 3] and sent[3:5] == [5, 4] and sent[7:9] == [9, 8] and sent[9:12] == [12, 10, 11]
    sent.clear()
    go(NIGHTS / "night_8_validation_isolation.json", sent=sent)
    assert sent[2:4] == [None, None]  # raw bodies sent verbatim


def test_delays_honoured():
    _, _, sleeps = go(NIGHTS / "night_7_duplicates.json")
    assert any(s > 0 for s in sleeps)


def test_mutation_fails():
    def mut(b):
        return dict(b, decision="DECLINE") if b.get("decision") == "HOLD" else b

    (p, f), lines, _ = go(NIGHTS / "night_2_hold_capacity.json", mutate=mut)
    assert f > 0 and any(l.startswith("FAIL") and "decision" in l for l in lines)


def test_connection_error_is_fail():
    def boom(req):
        raise httpx.ConnectError("down")

    lines = []
    p, f = asyncio.run(rn.run(str(DOC0), "http://127.0.0.1:8000", transport=httpx.MockTransport(boom), out=lines.append))
    assert (p, f) == (0, 7) and "ConnectError" in lines[0]
