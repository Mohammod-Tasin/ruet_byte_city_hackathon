"""Replay Night Watch night files against a running server.

    python tests/replay_night.py <file-or-dir> http://127.0.0.1:8000

A night file = JSON object with a "deliveries" list (see format_notes in each file).
Exit code 1 on any FAIL (connection errors count as FAIL), else 0.
"""
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path

import httpx

SKIP_KEYS = {"explanation"}  # free text, not comparable
TIMEOUT = 30.0


async def _sleep(s):  # module-level so tests can patch it
    await asyncio.sleep(s)


def is_night(obj):
    return isinstance(obj, dict) and isinstance(obj.get("deliveries"), list)


def find_nights(target):
    p = Path(target)
    files = sorted(p.glob("*.json")) if p.is_dir() else [p]
    nights = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if is_night(data):
            nights.append((f.name, data))
    return nights


def plan(night):
    """Return a list of groups; each group = (stagger_ms, [delivery, ...]) sent concurrently."""
    ds = list(night["deliveries"])
    waves = night.get("waves") or []
    ooo = [w for w in waves if w.get("kind") == "ooo"]
    gaps = [w for w in waves if w.get("kind") == "gap"]

    # late copy of a lost seq goes right after the gap group that skips that seq
    for d in [d for d in ds if d.get("wave") == "late"]:
        g = next((g for g in gaps if g.get("lost") == d["event"].get("seq")), None)
        if not g:
            continue
        ds.remove(d)
        last = max((i for i, x in enumerate(ds) if x.get("wave") == "gap" and x["event"].get("seq") in g["order"]),
                   default=None)
        ds.insert(len(ds) if last is None else last + 1, d)

    groups, i = [], 0
    while i < len(ds):
        d = ds[i]
        kind = d.get("wave")
        if kind in ("ooo", "gap"):
            same = (lambda x: x.get("wave") == "ooo" and x.get("block") == d.get("block")) if kind == "ooo" else \
                   (lambda x: x.get("wave") == "gap" and _gap_of(gaps, x) is _gap_of(gaps, d))
            j = i
            while j < len(ds) and same(ds[j]):
                j += 1
            blk = ds[i:j]
            seqs = {x["event"].get("seq") for x in blk}
            w = next((w for w in (ooo if kind == "ooo" else gaps)
                      if set(w.get("order", [])) == seqs and (kind == "gap" or w.get("block") in (None, d.get("block")))), None)
            if w:  # send order from waves[]; same seq twice is not expected in a block
                blk = sorted(blk, key=lambda x: w["order"].index(x["event"]["seq"]))
            groups.append((w.get("stagger_ms", 50) if (w and kind == "ooo") else (50 if kind == "ooo" else 10), blk))
            i = j
        else:
            groups.append((0, [d]))
            i += 1
    return groups


def _gap_of(gaps, d):
    return next((g for g in gaps if d["event"].get("seq") in g.get("order", [])), None)


def diff(exp_status, exp_body, status, body):
    out = []
    if status != exp_status:
        out.append(f"status exp={exp_status} got={status}")
    if not isinstance(exp_body, dict):
        if exp_body != body:
            out.append(f"body exp={exp_body!r} got={body!r}")
        return out
    if not isinstance(body, dict):
        return out + [f"body exp={exp_body!r} got={body!r}"]
    if exp_body.get("decision") == "ACK":  # ACK: exact body
        if exp_body != body:
            out.append(f"ack-body exp={exp_body} got={body}")
        return out
    for k, ev in exp_body.items():
        if k in SKIP_KEYS:
            continue
        av = body.get(k, "<absent>")
        if k == "facts" and isinstance(ev, dict):
            af = av if isinstance(av, dict) else {}
            for fk, fv in ev.items():
                if af.get(fk, "<absent>") != fv:
                    out.append(f"facts[{fk}] exp={fv!r} got={af.get(fk, '<absent>')!r}")
        elif av != ev:
            out.append(f"{k} exp={ev!r} got={av!r}")
    return out


def _rewrite(obj, ids):
    """Replace session ids in an event dict (copy)."""
    e = json.loads(json.dumps(obj))
    if isinstance(e, dict) and e.get("session_id") in ids:
        e["session_id"] = ids[e["session_id"]]
    return e


async def _send(client, d, ids):
    ev = d["event"]
    try:
        if d.get("wave") == "raw" or isinstance(ev, str):
            raw = ev if isinstance(ev, str) else json.dumps(ev)
            for old, new in ids.items():
                raw = raw.replace(old, new)
            r = await client.post("/decide", content=raw.encode(), headers={"content-type": "application/json"})
        else:
            r = await client.post("/decide", json=_rewrite(ev, ids))
        try:
            body = r.json()
        except Exception:
            body = r.text
        return r.status_code, body, None
    except Exception as exc:  # connection errors = FAIL, not crash
        return None, None, f"{type(exc).__name__}: {exc}"


async def run_night(name, night, base_url, transport=None, out=print):
    ids = {}
    for d in night["deliveries"]:
        if isinstance(d["event"], dict) and isinstance(d["event"].get("session_id"), str):
            ids.setdefault(d["event"]["session_id"], "R-" + uuid.uuid4().hex[:12])
    npass = nfail = 0
    last_send = None
    async with httpx.AsyncClient(base_url=base_url, transport=transport, timeout=TIMEOUT) as client:
        for stagger, grp in plan(night):
            wait = max(d.get("send_after_ms", 0) for d in grp) / 1000
            if wait and last_send is not None:
                await _sleep(max(0.0, wait - (time.monotonic() - last_send)))

            async def one(k, d):
                if k:
                    await _sleep(k * stagger / 1000)
                return await _send(client, d, ids)

            results = await asyncio.gather(*[one(k, d) for k, d in enumerate(grp)])
            last_send = time.monotonic()
            for d, (status, body, err) in zip(sorted(grp, key=lambda x: night["deliveries"].index(x)),
                                              [results[grp.index(x)] for x in sorted(grp, key=lambda x: night["deliveries"].index(x))]):
                ev = d["event"]
                label = f"{ev.get('seq')} {ev.get('type')}" if isinstance(ev, dict) else "raw"
                label = f"{name} #{label} [{d.get('wave')}]"
                problems = [f"request error {err}"] if err else diff(d.get("status", 200), d.get("body"), status, body)
                if problems:
                    nfail += 1
                    out(f"FAIL {label}: " + "; ".join(problems))
                else:
                    npass += 1
                    out(f"PASS {label}")
    out(f"== {name}: {npass} pass / {nfail} fail")
    return npass, nfail


async def run(target, base_url, transport=None, out=print):
    nights = find_nights(target)
    if not nights:
        out(f"no night files found in {target}")
        return 0, 1
    tp = tf = 0
    for name, night in nights:
        p, f = await run_night(name, night, base_url, transport, out)
        tp, tf = tp + p, tf + f
    out(f"== TOTAL: {tp} pass / {tf} fail")
    return tp, tf


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    _, f = asyncio.run(run(argv[1], argv[2]))
    return 1 if f else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
