# S02 audit: Problem Statement §5 (API contract), §5.1 (HTTP table), §6 (night run, 6.2 timing), plus §8.4 error table

Legend: DONE / PARTIAL / MISSING. Code = app/ file:line.

| # | Requirement | Code | Test | Status |
|---|---|---|---|---|
| 1 | GET /health returns `{"status":"ok"}` HTTP 200 | app/main.py:11-13 | none direct (only exercised by replay scripts, if at all) | PARTIAL (code fine, no test) |
| 2 | POST /decide is the single route for every event type | app/main.py:20-33 | tests/test_main_openapi.py:34, test_replay_night.py | DONE |
| 3 | Public HTTPS base URL, own hosting | Docker + https://api.bitecity.shikhor.net (infra, not in app/) | n/a | DONE (infra, not verifiable in code) |
| 4 | Body not valid JSON / not an object -> 400 MALFORMED_JSON | app/main.py:22-27 (incl. RecursionError) | tests/test_main_openapi.py:24; test_pipeline_redteam.py:329 | DONE |
| 5 | HTTP 200 with valid body for valid events | app/main.py:29-30 | tests/test_sequencer.py, test_replay_night.py, replay_night.py | DONE |
| 6 | 400/409 error body `{"error":CODE}`, status+code graded | app/sequencer.py:157-159,173,177,180 | test_validate.py, test_sequencer.py:102, test_pipeline_redteam.py:295 | DONE |
| 7 | 422 COMPILATION_FAILED `{"error":...}` on bad SESSION_START/RULES_UPDATE | app/sequencer.py:71-77 | test_sequencer.py:130, test_pending_rules.py:91, test_pipeline_redteam.py:240 | DONE |
| 8 | 422 takes its seq's turn (RL §1.8); old ruleset kept on RULES_UPDATE failure | app/sequencer.py:89-90,112-113 | test_sequencer.py:130; test_pipeline_redteam.py:240 | DONE |
| 9 | Never any other status / non-JSON body (no 500) | app/main.py:31-33, app/sequencer.py:196-198 (fallback returns 200 ACK) | test_pipeline_redteam.py:329 | DONE (fallback 200 ACK on internal crash is a design choice) |
| 10 | Each /decide answered within 8 s | app/sequencer.py:10 COMPILE_BUDGET_S=6.5; :92 resolve_pending (<=3 s per its comment); gap timer :143 | test_sequencer.py:145 (rush 30), tests/test_perf.py:12 (features only) | PARTIAL (no test of worst case: parked event + gap 1.5 s + previous 6.5 s compile + 3 s pending resolve could exceed 8 s; no end-to-end latency assertion) |
| 11 | Invalid (400) event changes no state, not stored, does not take its seq turn | app/sequencer.py:157-159 (validate before any mutation). Exception: SESSION_START creates Session only after validate passes (:160-168) | test_validate.py:692; test_pipeline_redteam.py:295 | DONE |
| 12 | UNKNOWN_SESSION for non-start event with no session | app/sequencer.py:161-164 + validate | test_pipeline_redteam.py:319; test_validate.py:506 | DONE |
| 13 | Every night has own session_id, nights fully isolated | app/session.py SESSIONS dict, app/sequencer.py:21,167-169 (per-session _Runtime) | test_sequencer.py:116; test_pipeline_redteam.py:347 | DONE |
| 14 | seq=1 SESSION_START, seq=N SESSION_END; SESSION_START sent alone and ACKed first | app/sequencer.py:107-114 strict seq order; :83 | test_sequencer.py; test_redteam_pipeline.py:42 (event after SESSION_END) | DONE |
| 15 | Several nights concurrently (burst up to ~30 requests) | single asyncio loop, per-session pump app/sequencer.py:105-121 | test_sequencer.py:145 rush_hour_30_concurrent; test_pipeline_redteam.py:347 | DONE |
| 16 | Events may arrive out of order: hold and process in seq order | app/sequencer.py:182-188 (park in rt.pending, pump) | test_sequencer.py:56; test_pipeline_redteam.py:282; test_replay_inprocess.py:90,108 | DONE |
| 17 | Gap timeout 1500 ms (config.gap_timeout_ms): give up missing seq(s), continue | app/sequencer.py:124-153 (default 1500 at :143; one timer covers all missing seqs below lowest parked) | test_sequencer.py:71,162; test_redteam_pipeline.py:17; test_replay_inprocess.py:101 | DONE |
| 18 | Late copy of a dropped event (>=4 s later) -> 409 STALE_SEQ | app/sequencer.py:179-180 (given_up or seq < next_seq) | test_sequencer.py:71; test_redteam_pipeline.py:17; test_pipeline_redteam.py:295 | DONE |
| 19 | Duplicate (same seq, same payload) -> exact stored first response, even after rules change | app/sequencer.py:171-173 (responses incl. stored 422), in-flight dup :174-178 shield | test_sequencer.py:86; test_pipeline_redteam.py:269; test_redteam_pipeline.py:7; test_pending_rules.py:97 | DONE |
| 20 | Same seq, different payload -> 409 PAYLOAD_MISMATCH | app/sequencer.py:60-68,173,177 (compare ignores received_at and unknown extras; see DECISIONS #4) | test_sequencer.py:102,176,187; test_pipeline_redteam.py:383 | DONE |
| 21 | Stagger inside a wave <= 100 ms (handled by parking, no special code needed) | app/sequencer.py:182-188 | test_replay_inprocess.py:90 | DONE |
| 22 | 6.1 Attacker may come back later (confirmed-fraud / frozen state persists in session) | app/bank.py (frozen, confirmed_fraud), app/session.py | test_bank_c.py:407 | DONE (belongs to bank audit; spot check only) |
| 23 | Health ready within 90 s of first call (cold start) | Uvicorn single worker, no heavy startup in app/main.py | none | PARTIAL (no test; not verifiable in-repo) |
| 24 | Service up for whole 48 h window; state in memory (one worker) | Dockerfile/compose (infra), AGENTS.md ONE worker | none | PARTIAL (operational, not in code; no memory bound/eviction of SESSIONS) |
| 25 | §8.4 MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE / UNKNOWN_ACCOUNT validation | app/validate.py (361 lines) | tests/test_validate.py (extensive) | DONE (detail belongs to validation audit) |

## Counts
DONE 21 / PARTIAL 4 (#1, #10, #23, #24) / MISSING 0 (25 lines; #3 and #22 counted DONE with caveats).

## PARTIAL items
1. #1 /health: implemented, but no pytest asserts 200 + `{"status":"ok"}`. Suggest a 3-line TestClient test (owner: Tasin; no commits after 22:00).
2. #10 8 s per request: worst-case stacking is unbounded by test. A seq parked behind a missing seq waits up to gap 1.5 s, then must wait for earlier events including a RULES_UPDATE compile (budget 6.5 s) and resolve_pending (about 3 s) before its own processing; sum can exceed 8 s. Only the compile budget is capped, not the whole chain. No latency test.
3. #23 90 s readiness: no test; not verifiable from repo.
4. #24 48 h uptime: infra-only; deploy is manual (PLAN.md), SESSIONS never evicted (memory growth bounded only by number of nights).
