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

## Status (updated 10 Dec 2026, evening BST)

### DONE
- Pipeline complete: `validate` → `sequencer` → `compiler` / `bank.process` → `rules.evaluate` / `features.get_fact`
  (`4980553`, `1b1d8c7`, `98e532`..`ca284e1`). Never returns HTTP 500 (junk / deeply nested JSON → 400 MALFORMED_JSON).
- Replay evidence: Night 0 7/7 + 8 hand-computed nights 144/144 = **151/151**, via both `tests/replay_night.py`
  (httpx against a local server) and `tests/replay_inprocess.py` (A's runner, in-process). Compile cache only, no live LLM calls.
- `python -m pytest -q` (live LLM tests off): **1855 passed, 34 skipped**. Red-team suites: features (741), rules (386 + 28), pipeline (29+).
- LLM compiler: **Cerebras `qwen-3.8-27b` 30/30** on the live compile cases (Night 0 + 12 + 15 new; 1.3–3.8 s each) — `5a3ba31`.
  Live tests run only with `RUN_LIVE_LLM=1`.
- Resilient compile: a rule that cannot be compiled because of LLM quota / network failure becomes a pending rule and is
  resolved at the next money-out event; 422 only on invalid output twice (`97df2e9`).
- Failover order: Gemini pairs → Cerebras (generic OpenAI-compatible `oai|<base_url>|<model>|<KEY_ENV>`) (`dcb14da`);
  Mistral / Meta are not in the default order (still usable via `LLM_FALLBACKS`).
- Deploy: **manual** via `/opt/bytecity/deploy.sh` on the VPS, (not on merge; `.github/workflows/deploy.yml` removed).
- Sequencer: a huge parked seq no longer builds a giant `given_up` set (DoS fix, `5e2ac04`).
- Audit / oracle: `audit/` reports; `tests/oracle/` independent differential oracle + 42 generated nights: 827/831, all remaining mismatches were harness artifacts (final count may be updated).

### REMAINS until 22:05 (no commits after 22:00)
- [ ] README (architecture, how to run, AI tools used).
- [ ] Final deploy (`/opt/bytecity/deploy.sh`) + final replay against the live URL.
- [ ] Record the DEPLOYED commit hash.
- [ ] Explanation video.
- [ ] Submission form.
- [ ] Repo public between 22:00 and 22:05.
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
