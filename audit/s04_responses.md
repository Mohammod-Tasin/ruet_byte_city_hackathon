# S04 Response schema audit (Problem Statement 8.1-8.3)

Code: app/bank.py (`_body` 15-21, `_money` 45-114, `process` 121-132), app/rules.py (`fact_names` 173-186, `evaluate` 192-241), app/models.py:19 (`ACK`), app/sequencer.py (77, 96, 198), app/compiler.py (REASONS 29, 105).

| # | Requirement | Code | Test | Status |
|---|---|---|---|---|
| 1 | Valid event -> HTTP 200 + one JSON object | sequencer.py:77,96; bank.py:129 | tests/test_pipeline_redteam.py:115; test_sequencer.py | DONE |
| 2 | Non-money events: exactly `{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}` (no balance_after) | models.py:19; bank.py:129; sequencer.py:77 | test_bank.py:32 (non_money_is_ack); test_bank_c.py:71; test_pipeline_redteam.py:14,115 | DONE |
| 3 | Money-in: decision APPROVE, reason NONE, balance_after=credited balance, explanation, facts omitted | bank.py:49-52 | test_bank.py:38; test_bank_c.py (~110-130) | DONE |
| 4 | Money-out decision in APPROVE/HOLD/DECLINE | bank.py:53-58, 73-91 | test_bank.py:46-97; test_bank_c.py | DONE |
| 5 | reason_codes from matched rules or one system code; order kept; `["NONE"]` if nothing | rules.py:239 (dedupe, NONE dropped), 228-233 default; bank.py:54,57,89 | test_rules.py; test_rules_rt_*.py; test_bank.py:46,55 | DONE |
| 6 | System codes ACCOUNT_FROZEN / INSUFFICIENT_FUNDS / HOLD_CAPACITY_EXCEEDED | bank.py:54,57,89 | test_bank.py:46,55,97; test_pipeline_redteam.py:177,193 | DONE |
| 7 | Rules use only fraud-family reason codes (system codes never by rules) | compiler.py:29,105 (REASONS excludes system codes) | test_compiler.py (bad reason) | DONE |
| 8 | matched_rules = ids in evaluation order; [] if no match or rules not evaluated | rules.py:212-217; bank.py:54,57,65 | test_rules.py; test_bank.py:46-62 | DONE |
| 9 | actions = [] or one FREEZE `{type, account_id}` (10.2 step 6) | bank.py:94-97 | test_bank.py:117-131; test_bank_c.py:382-415 | DONE |
| 10 | balance_after integer = available balance of account_id after the event (money events only) | bank.py:113 (DECLINE -> unchanged bal, DECISIONS 6) | test_bank_c.py:120-445; test_pipeline_redteam.py:124-220 | DONE |
| 11 | facts: every feature + built-in fact read by an ENABLED rule, computed for this event, null for missing | rules.py:173-186; bank.py:67-81 | test_bank_c.py:234-291; test_pipeline_redteam.py:139,233 | DONE |
| 12 | facts: do not echo event.* | bank.py:78-79 | test_bank_c.py:269 (event.* skipped) | DONE |
| 13 | facts: no disabled rules' facts, no unread features | rules.py:178-179 | test_bank_c.py:269; test_rules.py | DONE |
| 14 | facts may be omitted / {} when rules not reached (frozen, insufficient, money-in) | bank.py:18-19,51-58 (omitted) | test_bank_c.py:150,182,220 (`"facts" not in body`) | DONE |
| 15 | explanation string required on every money event, non-empty | bank.py:20,52,55,58,110-112 | test_bank_c.py:638-659; test_pipeline_redteam.py:125 | DONE |
| 16 | Enum values exact (upper-case) | bank.py literals; compiler.py:29 | test_compiler.py | DONE |
| 17 | HOLD over capacity -> APPROVE + HOLD_CAPACITY_EXCEEDED; matched_rules retained; debit applied | bank.py:85-89,102-103 | test_bank.py:97; test_bank_c.py:345-347; test_pipeline_redteam.py:193-195 | DONE |
| 18 | Money event must never degrade to ACK on an internal failure | bank.py:130-132 and sequencer.py:96,198 return plain ACK even for money events | none | PARTIAL |
| 19 | Rule fact value types JSON-safe (facts values go straight to JSON) | bank.py:80-81 passes get_fact value as is (relies on features.py returning JSON types) | test_features*.py (types) | PARTIAL (not asserted at response level) |

Counts: DONE 17, PARTIAL 2, MISSING 0.

Notes on PARTIAL:
- #18: the `except Exception` fallbacks in `bank.process` (bank.py:130-132), `sequencer._process` (sequencer.py:96) and `submit` (sequencer.py:198) return a bare ACK. For a money event this violates 8.2 (money event must be APPROVE/HOLD/DECLINE with balance_after and explanation). Only reachable on an unexpected bug; no test pins the behaviour. Not an owner-fix by me (read-only audit).
- #19: if a feature ever returned a non-JSON value (datetime, set), `JSONResponse` could raise. No response-level test; unit tests in features cover types.
