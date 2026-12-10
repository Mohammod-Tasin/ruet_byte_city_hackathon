# Task A — Request validation + Night 0 replay tester

Status: done (`app/validate.py`, `tests/replay_night.py` implemented).

Files you own: `app/validate.py`, `tests/replay_night.py`, `tests/test_validate.py`. Branch: `a`.
Read first: problem §5.1, §7 (all), §8.4. Then AGENTS.md and PLAN.md.

## Part 1 — `validate(event: dict, sessions: dict) -> tuple[int, str] | None`
`main.py` already handles non-JSON / non-object (MALFORMED_JSON). You get a dict. Return the FIRST problem found as
`(400, CODE)`, or `None`. Each invalid test event has exactly one problem (§8.4).

| Code | When |
|---|---|
| MISSING_FIELD | a required field is absent OR null (envelope, type fields, nested blocks) |
| INVALID_FIELD | wrong type / impossible value: non-integer or ≤0 amount, unknown enum (rail, entry_mode, verdict, segment, age_band), bad timestamp format, bool where int expected, etc. |
| UNKNOWN_TYPE | `type` is a string but not one of the 16 event types (§7.3) |
| UNKNOWN_SESSION | type ≠ SESSION_START and `session_id` not in `sessions` |
| UNKNOWN_ACCOUNT | money event whose `account_id` ∉ session's `config.accounts`; or INTERNAL transfer whose `counterparty.account_id` ∉ them |

Details you must get right:
- Envelope: `session_id` str, `seq` int ≥ 1 (not bool), `type` str, `ts` and `received_at` timestamps.
- Timestamp format is exactly `YYYY-MM-DDTHH:MM:SS+06:00` and must be a real date/time → else INVALID_FIELD.
- Required fields per type: §7.3 table. `memo` is optional and may be null. `counterparty.first_seen` key is REQUIRED
  but its value MAY be null; when not null it must be a real `YYYY-MM-DD` date.
- Customer block (§7.5): id str, segment enum, age_band enum, account_age_days int, last_active_days int,
  avg_monthly_out int ≥ 0, home_geo str.
- Blocks: counterparty {account_id, bank, name, first_seen}, merchant {id, category, country}, beneficiary {account_id, bank, name}.
- SESSION_START `config` (§7.7): night_start, night_end timestamps; hold_capacity_per_hour int; gap_timeout_ms int;
  accounts = list of {account_id str, customer_id str, balance int}; rules = object. Do NOT validate rule contents (RL §1.1).
- RULES_UPDATE: `rules` must be an object (don't validate inside).
- ANALYST_VERDICT: ref_seq int, verdict FRAUD|LEGIT. LOGIN success must be bool.
- Unknown extra fields: ignore. A field of the wrong type inside a block → INVALID_FIELD.
- Session lookup: `sessions.get(event["session_id"])`; accounts are in `session.config["accounts"]`.
- Check order: MISSING_FIELD/INVALID_FIELD on envelope → UNKNOWN_TYPE → type fields → UNKNOWN_SESSION → UNKNOWN_ACCOUNT.

## Part 2 — `tests/replay_night.py` (the whole team will use this)
`python tests/replay_night.py docs/Night_Watch_Night_0.json https://api.bitecity.shikhor.net`
- Replace the session_id in every event with a fresh random one per run (the server keeps sessions forever).
- Send deliveries in file order. `wave == "seq"`: one at a time, wait for the answer.
  Consecutive deliveries with `wave == "ooo"` and the same `block`: send them CONCURRENTLY (asyncio + httpx),
  ~50 ms apart, in the file's order.
- For each delivery compare status and, field by field: decision, reason_codes, matched_rules, actions,
  balance_after (only if expected has it), every key in expected `facts`, error code.
- Print one line per delivery: PASS / FAIL with the differing fields. Exit code 1 on any FAIL.

## Prompt for your AI agent
```
Read AGENTS.md, PLAN.md, tasks/A_validation.md, docs/Night_Watch_Problem_Statement.pdf sections 5, 7, 8.4,
and docs/Night_Watch_Night_0.json. Implement app/validate.py exactly as tasks/A_validation.md Part 1 says,
then tests/test_validate.py with at least one test per error code per event type (missing, null, wrong type,
bad enum, bad timestamp, non-positive amount, bool as int, first_seen null OK, memo absent OK, unknown type,
unknown session, unknown account, INTERNAL unknown counterparty). Then write tests/replay_night.py (Part 2).
Edit only the files A owns. Run pytest, fix every failure, then show me the diff and commit on branch a.
```

## Progress (Task A)

### a-1-validation — DONE (2026-12-10)
Branch `a-1-validation`. Files: `app/validate.py`, `tests/test_validate.py`.
- [x] `validate(event, sessions)` returns the first problem as `(400, CODE)`, else `None`. Never raises.
- [x] Envelope: `session_id` str, `seq` int >= 1 (bool rejected), `type` str, `ts`/`received_at` timestamps.
- [x] Timestamps must be exactly `YYYY-MM-DDTHH:MM:SS+06:00` and a real date/time (`datetime.fromisoformat`
      alone is not enough — `"2026-12-10 22:58:00"` is rejected).
- [x] `MISSING_FIELD`: field absent OR value null.
- [x] `INVALID_FIELD`: wrong type / impossible value — non-int or <= 0 `amount`, unknown enum
      (`rail`, `entry_mode`, `verdict`, `segment`, `age_band`), bad timestamp, bool where int expected.
- [x] `UNKNOWN_TYPE`: `type` not one of the 15 event types.
- [x] `UNKNOWN_SESSION` / `UNKNOWN_ACCOUNT` (incl. INTERNAL `counterparty.account_id`) — implemented here
      because the a-1 contract needs the session lookup; a-2 will cover them exhaustively.
- [x] `counterparty.first_seen` key required, value may be null; `memo` optional and nullable.
- [x] SESSION_START `config` validated (night_start/night_end, hold_capacity_per_hour, gap_timeout_ms,
      accounts list, rules object). Rule contents are NOT validated (RL §1.1).
- [x] Every rejected delivery of `tests/nights/night_8_validation_isolation.json` is a literal
      regression case (deliveries 4, 8, 9, 12, 13, 14, 17, 18, 19, 20 + both raw-body cases).
- [x] A 400 event does not take its seq turn: verified against the real sequencer — after a 400,
      `next_seq` is unchanged, nothing is stored in `responses`, `history` is untouched, the balance
      does not change, and a later valid event with the same seq is answered 200 (not 409 STALE_SEQ).
- Evidence: `pytest tests/test_validate.py` -> **143 passed** (2026-12-10). Full suite on this
  branch: **505 passed, 15 skipped, 8 failed** — all 8 failures are in `tests/test_sequencer.py`
  (Tasin's file), see the note below.

### a-2-validation — covered by a-1 (2026-12-10)
There is no separate a-2 branch. `tests/test_validate.py` (written in a-1) already covers every error
code on every event type — the missing/null/wrong-type/bad-enum/bad-timestamp/≤0-amount/bool-as-int
cases, `first_seen` null OK, `memo` absent OK, unknown type, unknown session, unknown account and
INTERNAL unknown counterparty — and additionally replays the rejected deliveries of
`tests/nights/night_8_validation_isolation.json` as literal regression cases (a-1 evidence: 143 passed).

### a-3-replay — DONE (2026-12-10)
Branch `a-3-replay`. Files: `tests/replay_night.py`, `tests/test_replay.py`.
- [x] `tests/replay_night.py` replays every night fixture against the **real app in-process**
      (`app.sequencer.submit`), no server needed; raw-string bodies go through FastAPI's
      `TestClient` so `main.py` still produces `MALFORMED_JSON`.
- [x] Optional `--url BASE` replays against a live base URL (e.g. `https://api.bitecity.shikhor.net`)
      with a fresh random session-id suffix per run; optional positional argument selects one night file.
- [x] Wave handling: `seq` (one at a time), `rej`, `raw`; `ooo` blocks are sent concurrently in the
      wave's `order`; `gap` blocks are followed by the late copy of the seq they lost; `dup` copies are
      sent after the event they repeat.
- [x] One PASS/FAIL line per delivery (session, seq, type, wave, status, decision/reason or error code)
      + a per-night summary + an overall TOTAL. Exit code 1 on any FAIL.
- [x] Comparison follows §11: status/error code, decision, reason_codes, matched_rules, actions,
      balance_after and every value inside `facts`.
- [x] 14 deliveries note (not FAIL) that the response omits `facts`: pipeline steps 1–3 never reach the
      rule engine, and §8.2 says such responses "may omit facts or send {}" while §11 grades only
      fact VALUES. A missing `facts` key when the fixture expects real fact values is still a FAIL.
- [x] Offline replay: the rule texts are pre-compiled in `tests/nights/rule_cache.json`; the runner
      seeds `compiler._mem` from it (0 rule texts missing), so no LLM key and no network are needed.
- [x] Evidence — in-process: `python tests/replay_night.py` ->
      **151 passed, 0 failed, 151 deliveries (14 with notes)** across all 8 nights + `docs/Night_Watch_Night_0.json`.
      Live: `python tests/replay_night.py --url https://api.bitecity.shikhor.net` -> **151 passed, 0 failed
      (14 notes)**, identical to the in-process run.
- [x] `pytest tests/test_replay.py` -> **13 passed** (comparison rules + wave scheduling + one
      end-to-end in-process night). Deliberately non-overlapping with Tasin's `tests/test_replay_night.py`,
      which drives its own httpx MockTransport and never exercises the real app.
- [x] The runner was mutation-tested: breaking `bank.py` (step 3) and the sequencer's STALE_SEQ check
      was both detected with precise diffs and exit code 1. Both files were restored — `app/` is
      byte-identical to `main` (`git diff main --stat -- app/` is empty).
- [x] No FAIL remains, so there is nothing to assign to B/C/Tasin from this task.

### Note for Tasin (a-1) — `tests/test_sequencer.py` needs updating
Tasin's `tests/test_sequencer.py` uses placeholder values that the Problem Statement forbids, so a
spec-compliant `validate()` now rejects them. **I did not edit that file (not mine).**
Proof that the sequencer itself is unaffected: with `validate()` bypassed, all 8 of those tests pass
(`pytest tests/test_sequencer.py -p novalidate_plugin` -> 8 passed).

1. `start()` / `ev()` use `"ts": "t"`, `"received_at": "r"` / `"r0"`. Problem §7.2: timestamps are
   always `YYYY-MM-DDTHH:MM:SS+06:00`. Please use real ones, e.g. `"2026-12-10T22:30:00+06:00"`.
2. `start()`'s `config` has only `gap_timeout_ms`, `accounts`, `rules`. Problem §7.7 also requires
   `night_start`, `night_end` and `hold_capacity_per_hour`. Please add them.
3. `ev()` sends `type: "LOGIN"` with no `customer`/`device_id`/`geo`/`success`; Problem §7.3 requires
   those for LOGIN. Either add them or use a type with no extra fields (`SESSION_END` needs nothing).
Verified: with real timestamps + a complete `config` + a valid LOGIN body, `validate()` returns
`None` for both events.
Everything else in `tests/test_sequencer.py` is fine — the sequencer logic itself is unaffected.
