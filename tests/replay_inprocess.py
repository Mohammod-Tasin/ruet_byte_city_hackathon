#!/usr/bin/env python3
"""Replay a Night Watch night fixture against the real app and report PASS/FAIL.

Usage:
    python tests/replay_inprocess.py                          # replay every night in tests/nights/
    python tests/replay_inprocess.py night_5_out_of_order.json  # replay one night
    python tests/replay_inprocess.py docs/Night_Watch_Night_0.json
    python tests/replay_inprocess.py night_1_ledger.json --url https://api.bitecity.shikhor.net

Two modes:
  * in-process (default) - calls app.sequencer.submit directly, so no server has
    to be running. A raw (non-JSON) body is posted through the FastAPI
    TestClient instead, because main.py is what turns it into MALFORMED_JSON.
  * live (--url) - POSTs to <url>/decide with httpx, against a running server.

Every delivery is compared field by field: status, error code, decision,
reason_codes, matched_rules, actions, balance_after and every value inside
facts. Problem §8.2 allows a response that never reached the rule engine to
omit `facts`, so a missing `facts` key is reported as a NOTE, not a FAIL
(§11 grades "every value inside facts", not the presence of the key).

Exit code 1 if any delivery FAILs. The runner never patches app code: it only
drives it, so a FAIL is a real defect in the app (or in the fixture).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NIGHTS_DIR = ROOT / "tests" / "nights"
RULE_CACHE = NIGHTS_DIR / "rule_cache.json"

# --------------------------------------------------------------- transports


class Transport:
    """Sends one delivery and returns (status, body)."""

    async def send(self, payload):
        """payload is a dict (JSON event) or a str (verbatim raw body)."""
        raise NotImplementedError

    def close(self):
        pass


class InProcessTransport(Transport):
    """Drives app.sequencer.submit in this process."""

    def __init__(self):
        from app import sequencer  # noqa: F401  (import after sys.path fix)
        from app.session import SESSIONS

        self._sequencer = sequencer
        # Fresh state: the server keeps sessions forever, so we must too.
        SESSIONS.clear()
        sequencer._RT.clear()

    async def send(self, payload):
        if isinstance(payload, str):
            # Raw body: main.py parses the bytes, then hands a dict to the sequencer.
            # Go through the real HTTP layer so MALFORMED_JSON is produced by the app.
            return await _send_via_testclient(payload)
        status, body = await self._sequencer.submit(payload)
        return status, body


_client = None


async def _send_via_testclient(raw_text: str):
    """POST a verbatim (non-JSON) body through the real FastAPI app."""
    global _client
    if _client is None:
        from fastapi.testclient import TestClient

        from app.main import app

        _client = TestClient(app)
    r = await asyncio.to_thread(_client.post, "/decide", content=raw_text.encode("utf-8"))
    try:
        body = r.json()
    except Exception:
        body = {"_raw": r.text}
    return r.status_code, body


class LiveTransport(Transport):
    """POSTs to <base>/decide.

    Each night runs in its own event loop (asyncio.run), and an httpx client
    is bound to the loop it was created in, so the client is created per loop
    and closed when that loop ends.
    """

    def __init__(self, base_url: str):
        import httpx

        self._httpx = httpx
        self._base = base_url.rstrip("/")
        self._client = None
        self._loop = None

    def _ensure_client(self):
        loop = asyncio.get_running_loop()
        if self._client is None or self._loop is not loop:
            self._client = self._httpx.AsyncClient(timeout=30.0)
            self._loop = loop
        return self._client

    async def send(self, payload):
        client = self._ensure_client()
        if isinstance(payload, str):
            r = await client.post(
                f"{self._base}/decide",
                content=payload.encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
        else:
            r = await client.post(f"{self._base}/decide", json=payload)
        try:
            body = r.json()
        except Exception:
            body = {"_raw": r.text}
        return r.status_code, body

    async def aclose(self):
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None
        self._loop = None

    def close(self):
        pass


# --------------------------------------------------------------- compare


def _norm(v):
    """Normalise a value for comparison: MISSING/None both become None."""
    return None if v is None else v


def compare(expected: dict, actual_status, actual_body: dict) -> tuple[list[str], list[str]]:
    """Return (diffs, notes).

    `diffs` are real failures: the app answered something the fixture says is
    wrong. `notes` are differences the Problem Statement explicitly allows
    (e.g. §8.2: a response that did not reach the rule engine may omit facts
    or send {}). Only `diffs` make a delivery FAIL.
    """
    diffs: list[str] = []
    notes: list[str] = []
    exp_status = expected.get("status")
    if exp_status is not None and exp_status != actual_status:
        diffs.append(f"status: expected {exp_status}, got {actual_status}")
    exp_body = expected.get("body")
    if not isinstance(exp_body, dict):
        return diffs, notes
    if not isinstance(actual_body, dict):
        return diffs + [f"body: expected an object, got {actual_body!r}"], notes

    # Error responses: compare the error code only.
    if "error" in exp_body:
        got = actual_body.get("error")
        if got != exp_body["error"]:
            diffs.append(f"error: expected {exp_body['error']!r}, got {got!r}")
        return diffs, notes

    for key in ("decision",):
        if key in exp_body:
            got = actual_body.get(key)
            if got != exp_body[key]:
                diffs.append(f"{key}: expected {exp_body[key]!r}, got {got!r}")

    for key in ("reason_codes", "matched_rules", "actions"):
        if key in exp_body:
            got = actual_body.get(key)
            if got != exp_body[key]:
                diffs.append(f"{key}: expected {exp_body[key]!r}, got {got!r}")

    if "balance_after" in exp_body:
        got = actual_body.get("balance_after")
        if got != exp_body["balance_after"]:
            diffs.append(f"balance_after: expected {exp_body['balance_after']!r}, got {got!r}")

    exp_facts = exp_body.get("facts")
    if isinstance(exp_facts, dict):
        got_facts = actual_body.get("facts")
        if got_facts is None:
            # Problem §8.2: "Responses that did not reach the rule engine may
            # omit facts or send {}." A missing `facts` key carries no value,
            # and §11 grades "every value inside facts" - so an absent key is
            # only a real difference when the fixture expects fact values.
            if exp_facts:
                diffs.append(f"facts: expected {exp_facts!r}, got no facts at all")
            else:
                notes.append("facts: expected {} but the response omits the key "
                             "(spec §8.2 allows this; only fact VALUES are graded)")
        elif not isinstance(got_facts, dict):
            diffs.append(f"facts: expected an object, got {got_facts!r}")
        else:
            for name, want in exp_facts.items():
                got = _norm(got_facts.get(name))
                if got != _norm(want):
                    diffs.append(f"facts.{name}: expected {want!r}, got {got!r}")
            # Facts the app returned that the fixture does not mention: reported
            # separately so a missing-fact contract is visible.
            extra = sorted(set(got_facts) - set(exp_facts))
            if extra:
                diffs.append(f"facts: unexpected extra keys {extra}")

    return diffs, notes


# --------------------------------------------------------------- scheduling


def _seq_of(delivery: dict):
    ev = delivery.get("event")
    if isinstance(ev, dict):
        return ev.get("seq")
    return None


def _sid_of(delivery: dict):
    ev = delivery.get("event")
    if isinstance(ev, dict) and isinstance(ev.get("session_id"), str):
        return ev["session_id"]
    return None


def _dsid(d: dict):
    """Session of a delivery: its event's session_id, else the `session` tag."""
    return _sid_of(d) or d.get("session")


def _ws_ok(w_session, sid) -> bool:
    """A wave's `session` (None/absent = any) matches delivery session `sid`."""
    return w_session is None or w_session == sid


def build_schedule(night: dict) -> list[list[dict]]:
    """Group the deliveries into the batches they must be sent in.

    Returns a list of batches. Each batch is a list of deliveries sent
    CONCURRENTLY (a wave); batches are sent one after the other.

    The schedule is driven by the per-delivery `wave`/`block` fields, and the
    top-level `waves` list supplies the send order inside an out-of-order
    block and the stagger. Multi-session nights: everything is keyed by
    (session_id, ...); a wave without a `session` key applies to any session.
    """
    deliveries = list(night.get("deliveries") or [])
    waves = [w for w in (night.get("waves") or []) if isinstance(w, dict)]

    # (session|None, ooo block) -> send order of its seqs.
    send_order: dict[tuple, list[int]] = {}
    for w in waves:
        if w.get("kind") == "ooo" and w.get("block") is not None:
            send_order[(w.get("session"), w["block"])] = list(w.get("order") or [])

    # gap wave -> (session, lost seq, seqs sent while it is missing).
    gap_waves = [(w.get("session"), w.get("lost"), list(w.get("order") or []))
                 for w in waves if w.get("kind") == "gap"]
    # (session|None, seq) of a late copy (it belongs to the gap that lost it).
    late_seqs = {(w.get("session"), w.get("seq")) for w in waves
                 if w.get("kind") == "late" and w.get("seq") is not None}

    by_seq: dict[tuple, dict] = {}
    for d in deliveries:
        s = _seq_of(d)
        if s is not None:
            by_seq.setdefault((_dsid(d), s), d)

    batches: list[list[dict]] = []
    emitted: set[int] = set()          # ids of deliveries already scheduled
    placed_late: set[int] = set()      # ids of late copies already scheduled
    deferred_late: list[dict] = []     # late copies waiting for their gap block
    i = 0
    while i < len(deliveries):
        d = deliveries[i]
        wave = d.get("wave")
        block = d.get("block")

        if wave == "ooo" and block is not None:
            # One concurrent batch per block id, across adjacent sessions.
            group = []
            while i < len(deliveries) and deliveries[i].get("wave") == "ooo" \
                    and deliveries[i].get("block") == block:
                group.append(deliveries[i])
                emitted.add(id(deliveries[i]))
                i += 1
            sids = list(dict.fromkeys(_dsid(x) for x in group))
            ordered = []
            for sid in sids:
                part = [x for x in group if _dsid(x) == sid]
                order = send_order.get((sid, block)) or send_order.get((None, block))
                if order:
                    g = {_seq_of(x): x for x in part}
                    part = [g[s] for s in order if s in g]
                ordered += part
            batches.append(ordered)
            continue

        if wave == "gap":
            group = []
            while i < len(deliveries) and deliveries[i].get("wave") == "gap":
                group.append(deliveries[i])
                emitted.add(id(deliveries[i]))
                i += 1
            batches.append(group)
            # The late copy of the seq this block lost follows the block.
            gsids = {_dsid(x) for x in group}
            gseqs = {(_dsid(x), _seq_of(x)) for x in group}
            for wsid, lost, order in gap_waves:
                if lost is None or not order:
                    continue
                for sid in gsids:
                    if not _ws_ok(wsid, sid):
                        continue
                    if not any((sid, s) in gseqs for s in order):
                        continue
                    if (wsid, lost) not in late_seqs and (None, lost) not in late_seqs \
                            and (sid, lost) not in late_seqs:
                        continue
                    ld = by_seq.get((sid, lost))
                    if ld is not None and id(ld) not in placed_late:
                        placed_late.add(id(ld))
                        batches.append([ld])
            continue

        if wave == "late":
            # Held back: a late copy is only stale once the gap that lost its
            # seq has timed out, so it must be sent after that gap block.
            deferred_late.append(d)
            i += 1
            continue

        emitted.add(id(d))
        batches.append([d])
        i += 1

    # Any late copy whose gap block never appeared still has to be sent.
    scheduled = {id(x) for b in batches for x in b}
    for d in deferred_late:
        if id(d) not in scheduled:
            batches.append([d])

    return _interleave_dups(batches)


def _interleave_dups(batches: list[list[dict]]) -> list[list[dict]]:
    """Move each `dup` batch to just after the batch that sent its original."""
    out: list[list[dict]] = []
    pending_dups: list[list[dict]] = []
    for b in batches:
        if b and b[0].get("wave") == "dup":
            pending_dups.append(b)
            continue
        out.append(b)
        still: list[list[dict]] = []
        for d in pending_dups:
            orig = d[0].get("of_seq")
            dsid = _dsid(d[0])
            if orig is not None and any(_seq_of(x) == orig and _dsid(x) == dsid for x in b):
                out.append(d)
            else:
                still.append(d)
        pending_dups = still
    out.extend(pending_dups)
    return out


# --------------------------------------------------------------- replay


class Result:
    __slots__ = ("night", "delivery", "passed", "diffs", "notes", "session", "seq", "etype", "wave")

    def __init__(self, night, delivery, passed, diffs, notes, session, seq, etype, wave):
        self.night = night
        self.delivery = delivery
        self.passed = passed
        self.diffs = diffs
        self.notes = notes
        self.session = session
        self.seq = seq
        self.etype = etype
        self.wave = wave


def _fresh_session_id(base: str, suffix: str) -> str:
    """A fresh session id per run: the server keeps sessions forever."""
    return f"{base}-{suffix}"


def _rewrite_session(payload, mapping: dict) -> None:
    """Rewrite session_id in place (dict payloads only)."""
    if not isinstance(payload, dict):
        return
    sid = payload.get("session_id")
    if isinstance(sid, str) and sid in mapping:
        payload["session_id"] = mapping[sid]


async def _run_batch(transport: Transport, batch: list[dict], stagger_ms: int):
    """Send a batch concurrently; returns [(delivery, status, body)] in file order."""
    if len(batch) == 1:
        d = batch[0]
        status, body = await transport.send(d["_payload"])
        return [(d, status, body)]

    stagger = (stagger_ms or 40) / 1000.0

    async def one(i, d):
        if i:
            await asyncio.sleep(stagger * i)
        status, body = await transport.send(d["_payload"])
        return (d, status, body)

    return list(await asyncio.gather(*(one(i, d) for i, d in enumerate(batch))))


async def replay_night(path: Path, transport: Transport, suffix: str, verbose: bool = True) -> list[Result]:
    night = json.loads(path.read_text(encoding="utf-8"))
    deliveries = night.get("deliveries") or []

    # Fresh session ids per run.
    mapping: dict[str, str] = {}
    for d in deliveries:
        ev = d.get("event")
        if isinstance(ev, dict) and isinstance(ev.get("session_id"), str):
            base = ev["session_id"]
            if base not in mapping:
                mapping[base] = _fresh_session_id(base, suffix)
    for d in deliveries:
        _rewrite_session(d.get("event"), mapping)

    batches = build_schedule(night)

    # The stagger inside an ooo block comes from its wave description.
    stagger_of_block: dict[int, int] = {}
    for w in (night.get("waves") or []):
        if isinstance(w, dict) and w.get("kind") == "ooo" and w.get("block") is not None:
            stagger_of_block[w["block"]] = int(w.get("stagger_ms") or 40)

    results: list[Result] = []
    for batch in batches:
        stagger = 40
        for d in batch:
            if d.get("wave") == "ooo" and d.get("block") in stagger_of_block:
                stagger = stagger_of_block[d["block"]]
                break

        # A `late` copy must arrive after the gap timeout has expired.
        for d in batch:
            if d.get("wave") == "late":
                delay_ms = d.get("send_after_ms")
                await asyncio.sleep((delay_ms if delay_ms is not None else 2000) / 1000.0)

        for d in batch:
            ev = d.get("event")
            payload = ev if isinstance(ev, str) or isinstance(ev, dict) else ev
            d["_payload"] = payload

        # A dup copy is sent after the previous send (send_after_ms).
        for d in batch:
            if d.get("wave") == "dup":
                delay_ms = d.get("send_after_ms")
                if delay_ms:
                    await asyncio.sleep(delay_ms / 1000.0)

        try:
            outcomes = await _run_batch(transport, batch, stagger)
        except Exception as e:  # a transport error is a FAIL, not a crash
            outcomes = [(d, None, {"_error": f"{type(e).__name__}: {e}"}) for d in batch]

        for d, status, body in outcomes:
            diffs, notes = compare(d, status, body)
            ev = d.get("event")
            sid = ev.get("session_id") if isinstance(ev, dict) else None
            seq = _seq_of(d)
            etype = ev.get("type") if isinstance(ev, dict) else "RAW"
            results.append(Result(path.name, d, not diffs, diffs, notes, sid, seq, etype, d.get("wave")))

        if verbose:
            for r in results[-len(batch):]:
                _print_result(r)

    return results


def _print_result(r: Result):
    tag = "PASS" if r.passed else "FAIL"
    expected = r.delivery.get("body") or {}
    exp_dec = expected.get("decision") if isinstance(expected, dict) else None
    exp_rc = expected.get("reason_codes") if isinstance(expected, dict) else None
    exp_err = expected.get("error") if isinstance(expected, dict) else None
    exp_status = r.delivery.get("status")

    if r.passed:
        got = ""
        if exp_err:
            got = f"err={exp_err}"
        else:
            got = f"{exp_dec}/{','.join(exp_rc or [])}"
        print(f"  {tag}  {r.session or '-':<10} seq={str(r.seq):<4} {str(r.etype):<16} "
              f"wave={str(r.wave):<6} status={exp_status} {got}")
        for n in r.notes:
            print(f"          ~ {n}")
    else:
        print(f"  {tag}  {r.session or '-':<10} seq={str(r.seq):<4} {str(r.etype):<16} "
              f"wave={str(r.wave):<6} expected status={exp_status} body={json.dumps(expected)}")
        for d in r.diffs:
            print(f"          -> {d}")
        for n in r.notes:
            print(f"          ~ {n}")


# --------------------------------------------------------------- runner


def _seed_compile_cache() -> tuple[int, list[str]]:
    """Seed the compiler's in-memory cache from the fixture cache.

    The night fixtures ship the compiled form of every rule text they use, so
    a replay needs no LLM and no API key. Nothing in app/ is modified.

    Returns (number of rules seeded, texts that are not in the cache).
    """
    try:
        from app import compiler
    except Exception:
        return 0, []
    if not RULE_CACHE.is_file():
        return 0, []
    try:
        data = json.loads(RULE_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return 0, []
    if not isinstance(data, dict):
        return 0, []
    n = 0
    for k, v in data.items():
        try:
            compiler.validate_compiled(v)
        except Exception:
            continue
        compiler._mem.setdefault(k, v)
        n += 1

    # Any rule text the fixtures use that is NOT cached would need a real LLM
    # call. Report it instead of silently reaching for the network.
    missing: list[str] = []
    for path in _find_nights(None):
        try:
            night = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for d in night.get("deliveries") or []:
            ev = d.get("event")
            if not isinstance(ev, dict):
                continue
            rules = None
            if ev.get("type") == "SESSION_START":
                rules = (ev.get("config") or {}).get("rules")
            elif ev.get("type") == "RULES_UPDATE":
                rules = ev.get("rules")
            if not isinstance(rules, dict):
                continue
            for r in rules.get("rules") or []:
                if not (isinstance(r, dict) and r.get("enabled") and isinstance(r.get("text"), str)):
                    continue
                h = hashlib.sha256(r["text"].encode("utf-8")).hexdigest()
                if h not in compiler._mem:
                    missing.append(r.get("id") or r["text"][:40])
    return n, sorted(set(missing))


def _ensure_compile_env():
    """compiler.compile_ruleset() calls _config() (which needs LLM_PROVIDER and
    a key) BEFORE it consults the cache, so a fully cached replay still needs
    those two variables to be present. Set harmless placeholders when they are
    missing: no network call happens because every rule is served from the
    seeded cache. Returns True if a placeholder was needed.
    """
    if os.environ.get("LLM_PROVIDER") and (os.environ.get("LLM_KEYS") or os.environ.get("LLM_API_KEY")):
        return False
    os.environ.setdefault("LLM_PROVIDER", "anthropic")
    os.environ.setdefault("LLM_KEYS", "replay-placeholder-not-used")
    return True


def _find_nights(arg: str | None) -> list[Path]:
    if arg:
        p = Path(arg)
        if p.is_file():
            return [p]
        cand = NIGHTS_DIR / arg
        if cand.is_file():
            return [cand]
        cand = NIGHTS_DIR / f"night_{arg}.json"
        if cand.is_file():
            return [cand]
        raise SystemExit(f"night file not found: {arg}")
    # Every night fixture, plus the practice night from docs/.
    files = sorted(NIGHTS_DIR.glob("night_*.json"))
    doc = ROOT / "docs" / "Night_Watch_Night_0.json"
    if doc.is_file():
        files.append(doc)
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Replay Night Watch night fixtures.")
    ap.add_argument("night", nargs="?", default=None,
                    help="night file name or path (default: every night in tests/nights/)")
    ap.add_argument("--url", default=None,
                    help="replay against a live base URL, e.g. https://api.bitecity.shikhor.net")
    ap.add_argument("--suffix", default=None,
                    help="session-id suffix (default: random)")
    ap.add_argument("--quiet", action="store_true", help="only print the summaries")
    args = ap.parse_args(argv)

    suffix = args.suffix or f"r{random.randrange(100000, 999999)}"
    nights = _find_nights(args.night)

    seeded = 0
    missing: list[str] = []
    if not args.url:
        seeded, missing = _seed_compile_cache()
        placeholder = _ensure_compile_env()
        if seeded:
            print(f"# seeded {seeded} compiled rules from {RULE_CACHE.name} (no LLM needed)")
        if placeholder:
            print("# LLM_PROVIDER/LLM_KEYS were unset; set placeholders so the "
                  "compiler reaches its cache instead of failing fast")
        if missing:
            print(f"# WARNING: {len(missing)} rule(s) not in {RULE_CACHE.name} and no LLM is "
                  f"configured: {missing} -> these sessions will answer 422 COMPILATION_FAILED")

    all_results: list[Result] = []
    total_fail = 0

    if args.url:
        transport = LiveTransport(args.url)
    else:
        transport = InProcessTransport()

    # One event loop for every night: an httpx client is bound to the loop it
    # was created in, and a fresh loop per night would break the connection
    # pool of the live transport.
    async def driver():
        failures = 0
        for path in nights:
            night_title = ""
            try:
                nd = json.loads(path.read_text(encoding="utf-8"))
                night_title = nd.get("title") or nd.get("night") or ""
            except Exception:
                pass
            print(f"\n=== {path.name}  {night_title}")
            t0 = time.monotonic()
            res = await replay_night(path, transport, suffix, verbose=not args.quiet)
            took = time.monotonic() - t0
            npass = sum(1 for r in res if r.passed)
            nfail = len(res) - npass
            nnote = sum(1 for r in res if r.notes)
            failures += nfail
            all_results.extend(res)
            note_txt = f", {nnote} with notes" if nnote else ""
            print(f"  -- {path.name}: {npass} passed, {nfail} failed, {len(res)} total "
                  f"({took:.1f}s){note_txt}")
        aclose = getattr(transport, "aclose", None)
        if aclose is not None:
            await aclose()
        return failures

    try:
        total_fail = asyncio.run(driver())
    finally:
        transport.close()

    npass = sum(1 for r in all_results if r.passed)
    nnote = sum(1 for r in all_results if r.notes)
    print(f"\n=== TOTAL: {npass} passed, {total_fail} failed, {len(all_results)} deliveries"
          + (f" ({nnote} with notes)" if nnote else ""))
    if total_fail:
        print("\n--- failures ---")
        for r in all_results:
            if not r.passed:
                print(f"  {r.night} seq={r.seq} {r.etype} wave={r.wave}: {'; '.join(r.diffs)}")
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
