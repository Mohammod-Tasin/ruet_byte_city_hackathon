# PLAN.md — Night Watch architecture

## One request, end to end
```
POST /decide ─► main.py: parse JSON (else 400 MALFORMED_JSON)
             ─► sequencer.submit(event)                                   [Tasin]
                  1. validate.validate(event, SESSIONS) → (400, CODE) or None   [A]
                  2. duplicate / PAYLOAD_MISMATCH / STALE_SEQ checks
                  3. wait for its turn (out-of-order, gap timeout)
                  4. its turn:
                       SESSION_START  → create Session, compiler.compile_ruleset → ACK or 422   [Tasin]
                       RULES_UPDATE   → compiler.compile_ruleset → ACK or 422 (old ruleset stays)
                       anything else  → bank.process(session, event)                             [C]
                                            money-out: steps 2–3, then rules.evaluate(ruleset, lookup) [C]
                                                       lookup(name) = features.get_fact(name, event, session) [B]
                  5. store response under seq; append event to session.history; next turn
```

## Shared contracts (already in the skeleton — do not change signatures)
- `models.MISSING` sentinel · `models.parse_ts(s) -> aware datetime` · `MONEY_IN`, `MONEY_OUT`, `EVENT_TYPES` · `ACK`.
- `CompiledRuleset(version, default{decision,reason}, rules[CompiledRule])`, rules already sorted by (priority, id).
- `CompiledRule(id, priority, enabled, when, then{decision,reason,freeze}, stop)`; `when` is RL §1.1 JSON:
  `{"fact","op","value"} | {"all":[...]} | {"any":[...]} | {"not":{...}}`.
- `Session`: see `app/session.py`. Who writes which field:
  | field | written by |
  |---|---|
  | `history`, `responses`, `next_seq`, `given_up`, `ruleset`, `default` | sequencer |
  | `balances`, `frozen`, `holds`, `hold_used`, `confirmed_fraud` | bank |
  | everything | readable by everyone |
- `session.history` = valid processed events in seq order, **current event NOT yet included** while it is processed.
- `session.balances[acc]` = AVAILABLE balance (after debits, open holds, credits).

## Function contracts
| Function | Owner | Returns |
|---|---|---|
| `validate(event, sessions)` | A | `None` if valid, else `(400, "MISSING_FIELD" …)` |
| `get_fact(name, event, session)` | B | value or `MISSING` — never raises |
| `fact_names(rs)` | C | facts read by ENABLED rules, first-appearance order, no duplicates |
| `evaluate(rs, lookup)` | C | `{"decision","reason_codes","matched_rules","freeze"}` |
| `process(session, event)` | C | `(200, body)` for every type except SESSION_START / RULES_UPDATE |
| `compile_ruleset(ruleset)` | Tasin | `CompiledRuleset` or raises `CompileError` |
| `submit(event)` | Tasin | `(status, body)` |

## Status (updated 10 Dec 2026)

### Done
- Pipeline complete: `validate` → `sequencer` → `compiler` / `bank.process` → `rules.evaluate` / `features.get_fact`.
- Tests: `pytest` gives 1873 passed, 34 skipped.
- Replay: Night 0 7/7. `tests/nights` 151/151.
- Independent oracle: 831/831 over 42 nights.
- Live check on commit `c20693b`: 10 oracle nights passed on the live URL. Load test: 230 requests, 0 5xx.
- Deploy is manual, with `/opt/bytecity/deploy.sh` on the VPS.
- The GitHub workflow is removed.

### Remaining
- [ ] Final README.
- [ ] Repo public between 22:00 and 22:05.
- [ ] Explanation video.
- [ ] Submission form.
- [ ] No commits after 22:00.
- [ ] No VPS reboot and no Shikhor caddy recreate until 12 Dec 22:00.

## Task B checklist
- [x] `get_fact(name, event, session)` base dispatch & never-raise contract (`MISSING` sentinel)
- [x] `event.<dotted.path>` lookup (`None`/absent/list traversal → `MISSING`; `""`, `0`, `False` preserved)
- [x] Built-in facts (RL §1.5): `account.balance`, `txn.hour`, `txn.geo_is_home`, `txn.amount_pct_of_monthly_avg`
- [x] Counterparty built-in facts (RL §1.5): `counterparty.is_new`, `counterparty.first_seen_days`, `counterparty.confirmed_fraud`, `counterparty.mins_since_beneficiary_add`
- [x] Unit tests for `event.<dotted.path>` and all 8 built-in facts (`tests/test_features.py`)
- [x] Table-driven history features `f.*` (all 49 RL §2 keywords, inclusive `[t - W, t]` windows, parameterized `{N}` templates)
- [x] Unit tests for all `f.*` features (window boundaries, key matching, `include_current`, empty defaults, missing keys)
- [x] Night 0 (`seq 6`) reference verification and feature edge-case tests (`tests/test_features.py`)
