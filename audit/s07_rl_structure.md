# s07 RL §1.1-1.4 audit (rules.py / compiler.py)

| Requirement | Code | Test | Status |
|---|---|---|---|
| Compiled rule shape {id,when,then{decision,reason,freeze},stop} | compiler.py:95-116 | tests/test_compiler.py | DONE |
| Ruleset fields version/default/rules; default decision+reason | compiler.py:352-353 (_check_decision), 385 | test_rules.py:35,42 | DONE |
| priority ascending, ties by id codepoint | compiler.py:382,407 (sort (priority,id), Python str = codepoint); evaluate trusts order rules.py:212 | test_rules.py:81,90 (caller contract only) | DONE (probe: ['B','a'] order) |
| enabled=false skipped completely | compiler.py:363 (never compiled) + rules.py:213 + fact_names:178 | test_rules.py:59,347 | DONE |
| stop: matched stops, non-matched no effect | rules.py:225 | test_rules.py:66,74 | DONE |
| then.freeze only on DECLINE | compiler.py:110, rules.py:223 | test_rules.py:125 | DONE |
| reason enum / decision enum | compiler.py:28-30,103-106 | test_compiler.py bad_reason | DONE |
| all (empty true) / any (empty false) / not | rules.py:133-144 | test_rules.py:271-330 | DONE |
| Every condition exactly true/false, never raises | rules.py:130,146; lookup guarded 35-38, 202 | test_rules.py:147,330 | DONE |
| eq/neq strict type, case-sensitive | rules.py:47-66 | test_rules.py:196 | DONE |
| gt/gte/lt/lte need numeric fact+value, bool not number | rules.py:68-77 | test_rules.py:196,236 | DONE |
| in/not_in, empty array, mixed types | rules.py:79-87,111-125 | test_rules.py:254,261 | DONE |
| contains_any NFC+lower, substring, "" matches any string, empty arr false, non-string fact false | rules.py:89-95 | test_rules.py:202,207 | DONE |
| is_missing true for missing/null; "" and 0 present | rules.py:40-41 | test_rules.py:241,249 | DONE |
| Missing/null/wrong-type -> false incl. neq/not_in; not flips to true | rules.py:44 | test_rules.py:218-236,285-301 | DONE |
| Unknown fact = missing | features.get_fact (out of scope); lookup MISSING -> false | test_rules RT | DONE |
| No match -> default, matched_rules [] | rules.py:228-233 | test_rules.py:35 | DONE |
| Max 5 nesting levels | compiler.py:83,89 (depth6 rejected, 5 ok) | test_redteam_rl.py:32 | DONE |
| Numbers > 32 bit | Python ints (probe 2**40 ok) | none specific | PARTIAL (no test) |
| Compiler accepts leaves whose value type is wrong for the op ("never matches", RL §1.4 + §1.7 "the string \"7000\"") | compiler.py:63-79 rejects gt/gte/lt/lte with str/bool value, eq with list, in/not_in non-list, contains_any non-str elements -> CompileError -> 422 for whole ruleset | test_compiler.py:159-164 asserts rejection | PARTIAL (see below) |
| Duplicate rule ids / non-list rules | compiler.py:358-362 only checks per-rule types; no uniqueness check | none | PARTIAL (spec says always well-formed; low risk) |

Probes run (p.py in scratchpad, no network): 27 leaf/tree probes all matched spec: bool vs 1 eq false both ways, neq/not_in on missing false, not over missing true, not_in with other-type elements true, "" in contains_any matches "" and "abc", NFC e+combining acute matches CAFE-acute, 2**40 gt works, unsorted input evaluated in given order (relies on compiler sort), lookup raising -> no match, unknown op -> false.

Risk (PARTIAL #1): the evaluator handles wrong-type values correctly (returns false), but the compiler pre-validation rejects them, so an LLM output like {gt, "7000"} for a text saying "greater than the string "7000"" makes the whole ruleset 422 instead of a never-matching leaf. RL §1.7 type box only gives eq examples, and the grader says texts follow §1.7, so low probability. Cheap fix (owner Tasin): in compiler._cond, relax gt/gte/lt/lte, in/not_in, contains_any value checks to pass through (keep only op-name and structure checks) since rules.py already returns false.

Counts: DONE 19, PARTIAL 3, MISSING 0.
