# Task C — Rule evaluator + bank mechanics

Status: done (`app/rules.py`, `app/bank.py` implemented).

Files you own: `app/rules.py`, `app/bank.py`, `tests/test_rules.py`, `tests/test_bank.py`. Branch: `c`.
Read first: Rule Language §1.1–1.4; Problem §8 (all), §10 (all). AGENTS.md, PLAN.md, DECISIONS.md (1–3, 5–8).

## Part 1 — `rules.py`
### `evaluate(rs, lookup) -> {"decision", "reason_codes", "matched_rules", "freeze"}`
- `rs.rules` is already sorted. Skip `enabled == False`. For each rule: if `when` true → append id to matched_rules;
  if `stop` → stop evaluating.
- Decision / reasons when several match: DECISIONS.md 1–2. No match → default.
- `freeze` = any matched rule with decision DECLINE and freeze true (bank applies it only if the final decision is DECLINE).
- Cache `lookup` results per name within one evaluation.
### Conditions (RL §1.3–1.4) — every leaf is exactly true/false, never raises
- all [] = true; any [] = false; not = negation.
- `is_missing`: fact is MISSING or None. ALL other ops: if fact is MISSING/None or of a type the op/value doesn't
  accept → leaf is FALSE (also for neq and not_in!). A surrounding `not` then flips it — intended.
- eq/neq: same JSON type required (bool ≠ int, int vs str differ); strings exact.
- gt/gte/lt/lte: fact must be int (not bool) and value int.
- in/not_in: value is a list; elements of another type never equal; empty list: in=false, not_in=true.
- contains_any: fact must be str; NFC-normalize + lower() both sides; substring; empty list false; "" element matches any string.
### `fact_names(rs)` — leaf fact names of ENABLED rules, first-appearance order, no duplicates.

## Part 2 — `bank.process(session, event) -> (200, body)`
Non-money events → effects below, then the plain ACK (§8.2):
- ANALYST_VERDICT (§10.4): find `session.holds[ref_seq]`; if it exists and is open → FRAUD: `balances[acc] += amount`
  (release); LEGIT: capture (balance stays reduced) and if `to_account` → `balances[to_account] += amount`. Close it.
  Otherwise no money effect. If verdict FRAUD and the ref event (find it in `session.history` by seq) is a TRANSFER →
  `session.confirmed_fraud.add(counterparty.account_id)`.
- Everything else (LOGIN, SIM_SWAP, …): no state change here (history is kept by the sequencer).

Money events — pipeline §10.2, in order:
1. MONEY_IN: `balances[acc] += amount` (even if frozen) → APPROVE, ["NONE"], [], [], balance_after.
2. `acc in session.frozen` → DECLINE, ["ACCOUNT_FROZEN"].
3. `balances[acc] < amount` → DECLINE, ["INSUFFICIENT_FUNDS"].
4. If `session.ruleset` is None → default from `session.default`, matched [], facts {}. Else
   `res = rules.evaluate(rs, lambda n: features.get_fact(n, event, session))`;
   `facts = {n: (None if v is MISSING else v) for n in rules.fact_names(rs)}` (same lookup).
5. HOLD and `hold_used[hour_key] >= config.hold_capacity_per_hour` → APPROVE, ["HOLD_CAPACITY_EXCEEDED"],
   matched_rules unchanged. A final HOLD does `hold_used[hour_key] += 1` (hour_key = Dhaka hour of ts).
6. Final DECLINE and res.freeze → actions `[{"type":"FREEZE","account_id":acc}]`, `frozen.add(acc)`.
7. Apply money: APPROVE → `balances[acc] -= amount` (INTERNAL TRANSFER: also `balances[counterparty] += amount`);
   HOLD → `balances[acc] -= amount` and `holds[seq] = {account_id, amount, to_account (INTERNAL) or None, open: True}`;
   DECLINE → nothing.
Body: decision, reason_codes, matched_rules, actions, `balance_after = balances[acc]` (after step 7),
`facts` (only if step 4 ran), `explanation` (non-empty string naming rule ids + facts; not scored).
Steps 2–3 responses: matched_rules [], actions [], facts omitted.

Night 0 seq 6 expected: HOLD, ["ACCOUNT_TAKEOVER"], ["R-ATO-03"], [], balance_after 65000.

## Prompt for your AI agent
```
Read AGENTS.md, PLAN.md, DECISIONS.md, tasks/C_rules_bank.md, docs/Night_Watch_Rule_Language.pdf sections 1.1-1.4
and docs/Night_Watch_Problem_Statement.pdf sections 8 and 10. Implement app/rules.py (Part 1) and app/bank.py (Part 2)
exactly as the task file says. Use features.get_fact only through the lookup function. Then write tests/test_rules.py
(every operator x missing / null / wrong type / bool-vs-int / empty list, not over a false leaf, stop, disabled rules,
priority+id order) and tests/test_bank.py (every pipeline step, hold capacity per hour, freeze, INTERNAL credit,
verdict FRAUD/LEGIT on open/closed/non-hold, confirmed_fraud). Build Session objects by hand; stub get_fact where
needed. Edit only files C owns. Run pytest until green, show me the diff, commit on branch c.
```
