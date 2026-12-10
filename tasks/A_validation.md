# Task A — Request validation + Night 0 replay tester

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
