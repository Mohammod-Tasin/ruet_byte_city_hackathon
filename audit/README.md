# Audit index and summary

Purpose: a read-only check of the Night Watch service against the Problem Statement (PS), the Rule Language (RL) and
DECISIONS.md. Each report lists requirements with code location, test and status (DONE / PARTIAL / MISSING). The
differential oracle (`tests/oracle`) then replayed 42 generated nights against the app as a second, independent check.

## Reports

| File | What it covers |
|---|---|
| `s1_security.md` | Secret scan of all commits, working tree and rule cache |
| `s02_api_contract.md` | PS §5, §5.1, §6, §8.4: routes, HTTP codes, ordering, gap timeout, duplicates, timing |
| `s03_schema_errors.md` | PS §7 request schema and §8.4 error codes |
| `s04_responses.md` | PS §8.1-8.3 response schema |
| `s05_pipeline.md` | PS §10 decision pipeline and DECISIONS.md |
| `s06_submission.md` | Submission checklist (deploy, repo, video, form) |
| `s07_rl_structure.md` | RL §1.1-1.4 rule structure and operators |
| `s08_rl_facts.md` | RL §1.5-1.6 built-in facts |
| `s09_rl_features.md` | RL §2 history features (`f.*`) |
| `s10_compiler.md` | RL §1.7-1.8 compiler, LLM failover, cache, budgets |
| `s11_risks.md` | Ranked risks for the 48 h evaluation (10 risks, no status table) |
| `adj1_capacity.md` | Adjudication: HOLD_CAPACITY_EXCEEDED oracle disagreements (g16, g25, g27, g28) |
| `adj2_dups.md` | Adjudication: duplicate-related 409 disagreement |
| `adj3_late.md` | Adjudication: g18 late/gap-wave 409 vs 200 disagreement |

## Headline results (status counts taken from the report tables)

| Report | DONE | PARTIAL | MISSING |
|---|---|---|---|
| s02 | 21 | 4 | 0 |
| s03 | 32 | 0 | 0 |
| s04 | 17 | 2 | 0 |
| s05 | 29 | 0 | 0 |
| s06 | 13 | 4 | 3 |
| s07 | 18 | 3 | 0 |
| s08 | 20 | 2 | 0 |
| s09 | 39 | 0 | 0 |
| s10 | 25 | 3 | 0 |
| Total | 214 | 18 | 3 |

- Spec behaviour (s03, s05, s09) has no PARTIAL or MISSING items.
- The 3 MISSING items are all submission tasks (explanation video, submission form, video link in README), not code.
- s11 ranked 10 risks: 3 HIGH, 3 MEDIUM, 1 LOW-MEDIUM, 3 LOW. No path to HTTP 500 was found.
- S1 security: CRITICAL none. No key patterns in any of 45 commits or tracked files. `.env` is untracked and
  gitignored (never in history). Low notes: `.gitignore` lacks `.env.*`, `*.pem`, `*.key`, `.venv`; check that `.env`
  is not copied into the Docker image.

## Fixed after the audit

- Huge-seq DoS (s11 risk 3): the gap give-up no longer builds a giant `given_up` set for a huge parked seq. Commit `5e2ac04`.
- Timing and pending rules (s11 risks 1, 2, 6), commit `3b5ca4a`: a timeout or unset provider now gives a pending rule
  and a 200 ACK, never a 422. Pending retry budget is 1.0 s with a 20 s cooldown plus a cache-only fast path. Compile
  budgets are 5.0 / 4.5 s. The gap timeout is clamped.
- Wrong-type leaf values (s07 PARTIAL) now compile (RL §1.4: a type mismatch is just false). Same commit.
- README and test command fixes (`python -m pytest`, manual deploy), PLAN status, `.gitignore`. Commit `2f94924`.
- Replay scheduler made session-aware (cause of the oracle disagreements below). Commit `c20693b`.

## Still open (remaining PARTIAL / MISSING from the reports)

- s02: no direct `/health` test; no end-to-end 8 s worst-case latency test; cold start under 90 s not tested;
  sessions are never evicted (memory not bounded).
- s04: a money event still degrades to a plain ACK if an internal exception happens; fact values are JSON-safe only by
  contract, not asserted at response level.
- s06: final deploy and live replay with recorded hash, repo public 22:00-22:05, GitHub workflow still present,
  keep service up until 12 Dec 22:00 (all pending actions); MISSING: video, form, README video link.
- s07: numbers above 32 bit untested; duplicate rule ids not checked (spec says rulesets are well-formed).
- s08: `counterparty.is_new` gives MISSING when the key is absent (vs null); no dedicated test that features are read
  only for events reaching the rule engine.
- s10: cache hit/miss, timeout path and deadlines have thin or no tests.
- s11: restart loses all state (operational: no redeploys during a night); concurrent nights share LLM quota.

## Differential oracle result

42 generated nights: 831/831 deliveries agree between the app and the independent oracle (commit `c20693b`).
The 19 early disagreements were all harness or generator artifacts, not app or oracle bugs. `adj1` (capacity, g16/g25/g27/g28), `adj2` (duplicates) and `adj3` (g18) all trace to the same cause:
`build_schedule` in `tests/replay_inprocess.py` keyed blocks and seqs without the session, so multi-session nights
dropped or double-sent deliveries. Keying by (session, block) and (session, seq) removed every disagreement.
