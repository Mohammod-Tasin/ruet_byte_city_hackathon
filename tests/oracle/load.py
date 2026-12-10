"""Load test: python tests/oracle/load.py [base_url]  (default https://api.bitecity.shikhor.net)
20 parallel sessions replay Night 0 (cached rule text only), then bursts of 30 concurrent
requests (half /health, half valid in-order LOGIN events on distinct sessions)."""
import asyncio, json, sys, time, uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "https://api.bitecity.shikhor.net"
NIGHT = json.loads((Path(__file__).parents[2] / "docs/Night_Watch_Night_0.json").read_text(encoding="utf-8"))
N_SESS, BURSTS = 20, 3
lat, codes = [], {}


async def call(c, method, path, **kw):
    t = time.perf_counter()
    try:
        r = await c.request(method, path, **kw)
        code, body = r.status_code, r
    except Exception as e:
        code, body = type(e).__name__, None
    lat.append(time.perf_counter() - t)
    codes[code] = codes.get(code, 0) + 1
    return code, body


def night_events():
    seen, evs = set(), []
    for d in NIGHT["deliveries"]:
        e = d["event"]
        if isinstance(e, dict) and e.get("seq") not in seen:
            seen.add(e["seq"]); evs.append(e)
    return sorted(evs, key=lambda e: e["seq"])


async def replay(c, sid, evs):
    for e in evs:
        e = {**e, "session_id": sid}
        await call(c, "POST", "/decide", json=e)


def next_event(sid, last, k):
    ts = (datetime.fromisoformat(last["ts"]) + timedelta(minutes=k)).isoformat()
    return {"session_id": sid, "seq": last["seq"] + k, "received_at": ts, "ts": ts, "type": "LOGIN",
            "customer": last.get("customer") or {}, "device_id": "D-load", "geo": "Dhaka", "success": True}


async def main():
    evs = night_events()
    run = uuid.uuid4().hex[:6]
    sids = [f"load-{run}-{i}" for i in range(N_SESS)]
    last = max((e for e in evs if "customer" in e), key=lambda e: e["seq"])
    last = {**last, "seq": evs[-1]["seq"], "ts": max(e["ts"] for e in evs)}
    cust = next((e["customer"] for e in evs if "customer" in e), {})
    last["customer"] = cust
    async with httpx.AsyncClient(base_url=BASE, timeout=30, limits=httpx.Limits(max_connections=100)) as c:
        t0 = time.perf_counter()
        await asyncio.gather(*[replay(c, s, evs) for s in sids])
        for b in range(BURSTS):
            jobs = [call(c, "GET", "/health") for _ in range(15)]
            jobs += [call(c, "POST", "/decide", json=next_event(s, last, b + 1)) for s in sids[:15]]
            await asyncio.gather(*jobs)
        el = time.perf_counter() - t0
    lat.sort()
    p = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))] * 1000
    n = len(lat)
    s5 = sum(v for k, v in codes.items() if isinstance(k, int) and k >= 500)
    ok = sum(v for k, v in codes.items() if isinstance(k, int) and 200 <= k < 300)
    print(f"base={BASE} requests={n} elapsed={el:.1f}s 2xx={ok} 5xx={s5} other={n - ok - s5} codes={codes}")
    print(f"latency ms p50={p(.5):.0f} p95={p(.95):.0f} p99={p(.99):.0f} max={lat[-1]*1000:.0f}")
    return 1 if s5 else 0


sys.exit(asyncio.run(main()))
