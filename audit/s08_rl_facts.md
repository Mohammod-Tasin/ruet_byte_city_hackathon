# s08 RL §1.5-§1.6 facts audit

| # | Requirement | Code | Test | Status |
|---|---|---|---|---|
| 1 | event.<path>: any field by dotted path | features.py:18-28 (_walk), 438-451 | test_features.py:184 TestEventDottedPaths | DONE |
| 2 | absent or null -> missing; "" present | _walk 22-27 (None not scalar -> MISSING) | :201 falsy_scalars, :218 missing_keys_and_none | DONE |
| 3 | array elements cannot be addressed | _walk 22 (non-dict -> MISSING) | :218 region (list traversal) | DONE |
| 4 | non-scalar (object) path value | _walk 26 -> MISSING (spec silent) | - | DONE (assumption) |
| 5 | anything else (unknown keyword) = missing | get_fact 453 / 455 fallthrough | :249-264 unknown names | DONE |
| 6 | account.balance, money-out only, available just before event | features.py:229-236 reads session.balances | :287-300 | DONE (MISSING if account not in balances; spec silent) |
| 7 | txn.hour = Dhaka hour 0-23, money-out only | :238-244 | :303-315 | DONE |
| 8 | txn.geo_is_home = geo == customer.home_geo, money-out carrying geo (TRANSFER, MFS_CASHOUT per PS §events), else missing | :246-253, _GEO_MONEY_OUT:10 | :320-333 | DONE |
| 9 | txn.amount_pct_of_monthly_avg = amount*100 / max(1,avg), money-out | :255-262 integer floor division | :335-357 (bool guard 350) | DONE (floor assumed; avg missing -> MISSING) |
| 10 | counterparty.is_new = first_seen null, TRANSFER only | :264-274 | :359 | PARTIAL: key absent from counterparty -> MISSING (spec: "first_seen is null"; absent vs null differ; PS lists first_seen as required so low risk) |
| 11 | counterparty.first_seen_days, Dhaka calendar days, missing if null, TRANSFER | :276-290 | :373 | DONE |
| 12 | counterparty.confirmed_fraud (analyst verdicts), TRANSFER | :292-299 | :388 | DONE (depends on bank writing session.confirmed_fraud) |
| 13 | counterparty.mins_since_beneficiary_add, full minutes, same customer + payee, missing if never, TRANSFER | :301-322 (+ session.beneficiary_adds) | :395 | DONE |
| 14 | f.<name>: only table keywords, no others | _FEATURES dict :93-223, lookup :455 | :816 matrix covers all 49 keywords | DONE |
| 15 | Rule 1: history = processed valid events in seq order, any decision | session.history, _eval_feature:333-345 | :823 empty/current inclusion | DONE |
| 16 | Rule 2: sees events before RULES_UPDATE | history is session-wide, not ruleset-bound | indirect (Night 0 :1040) | DONE |
| 17 | Rule 3: same key value as current; current no key -> MISSING; past without key never counts | _eval_feature:334-336, 354 (_same_val rejects MISSING, type-strict) | :857, :863, :919 | DONE |
| 18 | Rule 4: window [t-W, t] inclusive both ends, on ts | :338-339, 357-361 | :882 window_exact_boundaries | DONE |
| 19 | Rule 4: minutes-since whole, rounded down | _mins_floor :56 | :1017, :399 | DONE |
| 20 | Rule 5: undefined thing reads missing, never compute | get_fact 455 | :249-264 | DONE |
| 21 | Rule 6: features only for events reaching rule engine | bank.py:67-77 calls get_fact only inside engine path (facts dict from rules.fact_names) | not asserted in test_features (pipeline tests only; not verified here) | PARTIAL: no dedicated test |
| 22 | Never raises | get_fact try/except :438-455 | :269 corrupted event/session | DONE |

Counts: DONE 20, PARTIAL 2, MISSING 0.
Table (§2, 49 f.* rows) per-row semantics not re-audited here (covered by s0x feature audit; matrix test at test_features.py:816).
Note: line numbers in app/features.py approximate to +-2 (read from sed ranges).
