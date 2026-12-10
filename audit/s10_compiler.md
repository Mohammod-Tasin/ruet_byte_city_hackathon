# S10 compiler audit (RL 1.7-1.8) - read-only, no live LLM

| # | Requirement | Code | Test | Status |
|---|---|---|---|---|
| 1 | Prompt: names by meaning, no code names, outgoing = 4 kinds -> f.out_* | compiler_prompt.md:33,210 | test_night0/test_case (live, skipped) | DONE |
| 2 | Prompt: numbers digits, quoted open text (Bangla kept), enum plain words ("60+","RTGS") | prompt:34-36,194-196 | test_case (live) | DONE |
| 3 | Prompt: types ("the number 1", string "7000") kept even on mismatch | prompt:37,197 | test_case (live) | DONE |
| 4 | Prompt: boundaries gte/lte/gt/lt, neq, not over whole group, is_missing | prompt:38-39,198-201 | live | DONE |
| 5 | Prompt: lists in/not_in (also 1 element), contains_any, empty list/group | prompt:40,202-203 | live | DONE |
| 6 | Prompt: grouping all/any, nesting | prompt:41,204 | live | DONE |
| 7 | Prompt: outcome words, reasons, freeze only DECLINE, stop always said | prompt:44-52,206-209 | live | DONE |
| 8 | Prompt: undefined concept -> undefined.<name> (missing -> false) | prompt:193 | live | DONE |
| 9 | Prompt keyword table (events, fields, built-ins, 49 features, valid {N}) matches RL section 2 | prompt:54-155 | none offline | DONE (manual compare to RL 1.7 text only; section 2 not re-diffed) |
| 10 | Output validation: keys exactly when/then/stop; decision/reason enums; bool freeze/stop; ops; depth<=5; int for gt..lte; list for in; strings for contains_any; eq scalar | compiler.py:53-116 | test_validate_ok / test_validate_rejects (165) / test_freeze_coerced_on_non_decline (280) | DONE |
| 11 | Strips ``` fences, JSON-parses | compiler.py:119-122 | via stubs | DONE |
| 12 | Cache: sha256(text) memory + atomic file, reloaded values re-validated, deep-copied | compiler.py:125-163,287-290 | test_compiler:47,204 (cache fixtures); no direct hit/miss assertion found | PARTIAL (works, thin direct test) |
| 13 | Fully cached ruleset needs no key / no network | compiler.py:366-368 | test_empty_ruleset_no_network (182) | DONE |
| 14 | Failover order: Gemini models x keys, then Cerebras / LLM_FALLBACKS in listed order | compiler.py:191-221 | test_fallback_used_only_after_primary_exhausted, test_fallbacks_list_order_and_env_keys, test_cerebras_is_default_fallback (245-298) | DONE |
| 15 | Failover on 401/402/403/404/429/5xx: pair cooled 60 s, immediate next pair | compiler.py:280-322 | test_failover_skips_exhausted_pairs (218), test_402_cools_pair_down (320), test_all_pairs_exhausted_raises_fast (232) | DONE |
| 16 | Timeout / network error: pair fails max 2x then skipped | compiler.py:314-326 | none found for timeout path | PARTIAL (untested) |
| 17 | 422 only on invalid output twice (not on quota/network) | compiler.py:327-332 | test_pending_rules:91 | DONE |
| 18 | 422 for structurally bad ruleset (no rules list, bad default, bad rule meta) | compiler.py:352-364 | test_validate/ rejects; sequencer test_422 | DONE |
| 19 | 422 body {"error":"COMPILATION_FAILED"}; takes its seq turn; duplicate replays same 422 | sequencer.py:72-76,130 test | test_sequencer.py:130 test_422_takes_its_turn | DONE |
| 20 | Failed SESSION_START: ruleset None, default from raw JSON | sequencer.py:84-88 | test_sequencer (422 path) + DECISIONS #5 | DONE |
| 21 | Failed RULES_UPDATE keeps previous ruleset | sequencer.py:90 (s.ruleset only set on success) | test_sequencer:130 | DONE |
| 22 | Pending rule: LLM quota/network -> ACK, rule kept pending | compiler.py:373-374,384-386 | test_pending_rules:63 | DONE |
| 23 | Pending retry at next money-out event (cache first, then LLM, 3 s), never raises | compiler.py:392-409; sequencer.py:91-92 | test_pending_rules:71,84 | DONE |
| 24 | Pending retry also runs on non-money events? (no; only MONEY_OUT) | sequencer.py:91 | n/a | DONE (by design, rules only evaluated on money-out) |
| 25 | 8 s budget: per-attempt 5.5 s, total 6.0 s (compile_text/compile_ruleset), sequencer wait_for 6.5 s, pending 3 s | compiler.py:33-35,369; sequencer.py:10,73 | none asserts the deadline | PARTIAL (no timing test) |
| 26 | Rules compiled concurrently under one shared deadline | compiler.py:369-370 | test_pending_rules (llm stub) | DONE |
| 27 | Disabled rules not compiled; rules sorted (priority,id); version/default kept | compiler.py:363,382,386 | test_pending_rules / replay | DONE |
| 28 | No live LLM in tests unless RUN_LIVE_LLM=1 | tests/test_compiler.py:119-130 | skip markers | DONE |

## Counts
DONE 25 | PARTIAL 3 | MISSING 0 (28 rows)

## PARTIAL
- #12 cache: no explicit test asserting a second compile_text hits cache with zero HTTP calls (behaviour reads correct).
- #16 timeout/network-error path (fails<2 per pair then skip): no test.
- #25 8 s budget (6.0/6.5/3.0 s constants): no test proves total answer < 8 s. Note worst case at a money-out: resolve_pending 3 s + bank.process, fine; at RULES_UPDATE 6.5 s cap, fine.

## Observations (not defects)
- One invalid output plus later network failures yields pending (ACK), not 422; only 2 invalid outputs give 422. Matches "invalid twice".
- Rule that stays pending is silently ignored at evaluation (default used if nothing else matches): accepted tradeoff.
- Duplicate rule ids in a ruleset are not rejected (spec silent).
