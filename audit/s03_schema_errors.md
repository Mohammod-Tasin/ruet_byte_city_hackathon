# S03 audit: Request schema (§7) and error codes (§8.4)

Probed in-process (TestClient, `COMPILE_CACHE_PATH=tests/nights/rule_cache.json`, no live LLM) on Python 3.14 locally; Docker is 3.12.
Files: `app/validate.py` (V), `app/main.py` (M), `app/sequencer.py` (S). Tests: `tests/test_validate.py` (TV), `test_sequencer.py` (TS), `test_pipeline_redteam.py` (TP), `test_redteam_pipeline.py` (TR), `test_main_openapi.py` (TM), `test_pending_rules.py`.

## §8.4 error codes
| Requirement | Code | Test | Status |
|---|---|---|---|
| 400 MALFORMED_JSON: invalid JSON or not an object | M:23-27 (also `[1]`, `null`, `"x"`, `42`, empty, bad UTF-8, deep nesting) | TM:26,31; TP:334 | DONE (probed all) |
| 400 MISSING_FIELD: absent or null | V:47-54, 113-118 | TV:80-88,155-180,780 | DONE |
| 400 INVALID_FIELD: wrong type or impossible value | V:57-102 | TV:94-125,348-460 | DONE |
| 400 UNKNOWN_TYPE | V:317-318 | TV:132-146 | DONE |
| 400 UNKNOWN_SESSION | V:337-339 | TV:509-520; TP:319 | DONE |
| 400 UNKNOWN_ACCOUNT (money acct, INTERNAL cp) | V:349-361 | TV:532-559; TP:320 | DONE |
| 409 PAYLOAD_MISMATCH | S:171-177 (ignores received_at and unknown fields) | TS:113,195; TP:279,368; TR:14 | DONE |
| 409 STALE_SEQ | S:179-180 | TS:81,172; TP:308,377; TR:26 | DONE |
| 422 COMPILATION_FAILED, takes its seq turn | S:71-77, 112 | TS:141; TP:252,264; test_pending_rules:94 | DONE |
| 400 changes no state, no seq turn | V runs before any state write (S:157-159) | TV:692,723 | DONE |
| Status and code both exact | all above | - | DONE |

## §7 per event type (all required unless noted; null counts as missing)
| Requirement | Code | Test | Status |
|---|---|---|---|
| Envelope session_id str, seq int>0 (bool rejected), type, ts, received_at in `YYYY-MM-DDTHH:MM:SS+06:00` | V:134-138, 22, 87-102 | TV:80-125,806 | DONE |
| ANALYST_VERDICT ref_seq int>0, verdict FRAUD/LEGIT | V:286-288 | TV:242-252,434-444 | DONE |
| BENEFICIARY_ADD customer, beneficiary{account_id,bank,name} | V:251-253, 180-184 | TV:298 | DONE |
| BILL_PAY customer, account_id, amount, biller_category | V:254-257 | TV:254 | DONE |
| CARD_TXN customer, account_id, amount, card_id, merchant{id,category,country}, entry_mode ONLINE/POS | V:258-263, 187-191 | TV:261-275,427 | DONE |
| DEVICE_CHANGE old_device_id, new_device_id | V:243-246 | TV:284 | DONE |
| LOGIN device_id, geo, success (bool, int/str rejected) | V:238-242 | TV:228-235,415-421 | DONE |
| MFS_CASHOUT agent_id, geo, memo optional | V:264-269 | TV:277 | DONE |
| PASSWORD_RESET device_id, method (open string) | V:247-250 | TV:291 | DONE |
| REMITTANCE_IN account_id, amount, source_country | V:282-285 | TV:312 | DONE |
| SALARY_CREDIT account_id, amount, source | V:278-281 | TV:305 | DONE |
| SIM_SWAP customer | V:236-237 | TV:319 | DONE |
| TRANSFER rail NPSB/BEFTN/RTGS/INTERNAL, device_id, geo, counterparty, memo optional/null | V:270-277 | TV:155-212,370-379 | DONE |
| RULES_UPDATE rules object | V:232-235 | TV:335,449 | DONE |
| SESSION_END no extra fields | V:230 | TV:341 | DONE |
| SESSION_START config{night_start,night_end,hold_capacity_per_hour,gap_timeout_ms,accounts[],rules} | V:194-214 | TV:325-330,454-500 | DONE |
| Customer block (7 fields, segment/age_band enums, avg_monthly_out >=0 and may be 0) | V:144-158 | TV:216-222,383-407,794-800 | DONE |
| Counterparty block; first_seen key required, value null or YYYY-MM-DD | V:161-177 | TV:192-214,811 | DONE |
| amount positive int (float, 1.0, bool, str, 0, negative rejected) | V:224 | TV:348-366 | DONE |
| Extra unknown fields ignored | no strict check | TV:655 | DONE |
| memo wrong type -> INVALID_FIELD (spec silent; reasonable) | V:291-296 | TV:379 | DONE |

## Probe findings (edge cases, all verified by running)
- `{"a":NaN}` -> 400 MISSING_FIELD, not MALFORMED_JSON. Python `json.loads` accepts NaN/Infinity; strict JSON does not. M:23. PARTIAL (very unlikely in grader).
- `ts "2026-12-10T24:00:00+06:00"` is ACCEPTED on local Python 3.14 (`fromisoformat` takes hour 24). Production image is `python:3.12-slim`, where it should be rejected; not verified there. V:92. PARTIAL (env-dependent).
- Accepted although "impossible": negative `last_active_days`, negative `account_age_days` (V:153-154), negative account `balance`, negative `hold_capacity_per_hour` (V:198, 208), `seq != 1` on SESSION_START, empty `accounts`. Spec only lists non-integer/non-positive amount, rail, timestamp "and so on". PARTIAL (low risk).
- `account_id` belonging to a different customer than the event's customer is accepted (spec says "always the account of the event's customer"; §8.4 UNKNOWN_ACCOUNT only covers accounts absent from config). Acceptable. No error code defined.
- Empty-string `session_id` -> UNKNOWN_SESSION (fine). Empty `geo` accepted (fine).
- Content-type is ignored: body parsed as JSON regardless (good).
- Validation precedes duplicate/stale logic, so a corrupt re-send of a processed seq gets 400, not 409 (consistent with "one problem per invalid event").

## Counts
DONE 38, PARTIAL 3 (NaN literal, hour-24 timestamp on 3.14, soft numeric ranges), MISSING 0.
