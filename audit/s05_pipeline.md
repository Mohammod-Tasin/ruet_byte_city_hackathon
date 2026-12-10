# s05 pipeline audit (Problem Statement section 10, DECISIONS.md)

Spec text read via pdftotext (lines 604-670). Code: app/bank.py (132 lines). Tests: tests/test_bank.py (T1), tests/test_bank_c.py (T2).

| # | Requirement | Code | Test | Status |
|---|---|---|---|---|
| 10.1 | Money in = SALARY_CREDIT, REMITTANCE_IN; all other amount events = money-out | app/models.py:11-12 | T2 test_all_money_out_types_debit:470 | DONE |
| 10.1 | Initial balances from config.accounts | app/sequencer.py (session create), bank.py:47 default 0 | T1 fixtures, replay Night 0 | DONE |
| 10.1 | APPROVE debits; HOLD reserves (lowers available); DECLINE no change | bank.py:102-109 | T2 approve_debits:421, hold_reserves:430, decline_keeps_balance:309 | DONE |
| 10.1 | Money in always credited, even into frozen account | bank.py:49-52 (before frozen check) | T1:38, T2:124,185 | DONE |
| 10.1 | Approved INTERNAL credits receiver immediately; held only on LEGIT | bank.py:100-105, 31-33 | T2:440,450,458,512,521 | DONE |
| 10.2.1 | Money in: APPROVE ["NONE"], no rules, no facts | bank.py:51 | T2:111,134,145 | DONE |
| 10.2.2 | Frozen: DECLINE ["ACCOUNT_FROZEN"], matched [] actions [] | bank.py:53-55 | T2:156,177 | DONE |
| 10.2.3 | bal < amt: DECLINE ["INSUFFICIENT_FUNDS"]; exact balance OK; frozen beats funds | bank.py:56-58 | T2:196,208,169,216 | DONE |
| 10.2 | Steps 2/3 stored like others, no facts echoed | sequencer stores response | T2:177,216 | DONE |
| 10.2.4 | Rule engine on live ruleset; ruleset None -> default (DECISIONS 5) | bank.py:61-81 | T2:226,238, T1:62 | DONE |
| 10.2.4 | facts = enabled-rule facts, event.* not echoed, MISSING -> null | bank.py:76-81 | T2:263,272,284,295 | DONE |
| 10.2.5 | HOLD at capacity -> APPROVE + ["HOLD_CAPACITY_EXCEEDED"], matched unchanged | bank.py:85-89 | T2:338, T1:97 | DONE |
| 10.2.6 | Freeze only on final DECLINE with matched DECLINE freeze rule; actions FREEZE; account frozen | bank.py:95-97; rules.py freeze logic (DECISIONS 3) | T2:376,386,395,407, T1:117-131 | DONE |
| 10.2.7 | Apply money effect, balance_after, store under seq | bank.py:102-114; sequencer stores | T2:633, replay | DONE |
| 10.2 | Non-money events skip pipeline (ACK) | bank.py:129 | T2:77,88,96 | DONE |
| 10.3 | Capacity per Dhaka hour of the held event's ts (DECISIONS 7) | bank.py:11-12,86-91 | T2:352,362 | DONE |
| 10.3 | Only final HOLDs consume capacity | bank.py:91 (increment only in else) | T2:325,338 | DONE |
| 10.3 | Capacity never returns after verdict | no decrement anywhere | T1:110 | DONE |
| 10.4 | FRAUD on open HOLD releases amount to sender | bank.py:29-30 | T2:491 | DONE |
| 10.4 | LEGIT captures; INTERNAL credits receiver | bank.py:31-33 | T2:502,512 | DONE |
| 10.4 | No effect: not a HOLD / already resolved / never processed / given up / future / non-money | bank.py:26-27 (holds only has processed open HOLDs) | T2:531,540,551,597,609, T1:171 | DONE (given-up has no dedicated bank test; covered structurally since given-up seqs never enter holds) |
| 10.4 | FRAUD on TRANSFER marks counterparty.account_id even if not HOLD / whatever decision | bank.py:35-42 | T2:560,569,588, T1:144,181 | DONE |
| 10.4 | Repeated verdict changes nothing more | bank.py:34 open=False; set add idempotent | T2:540 | DONE |
| 10.4 | confirmed_fraud consumed by counterparty.confirmed_fraud | features.py:293-301 | test_features | DONE |
| 10.5 | Later money-out from frozen declined at step 2; money in unaffected; permanent | bank.py:53, 97 (never removed) | T2:407,185 | DONE |
| D1/D2 | Most severe decision wins; reason merge | rules.py | test_rules | DONE (outside section scope, not re-audited) |
| D6 | balance_after on DECLINE = unchanged available | bank.py:113 | T2:309 | DONE |
| D8 | FRAUD verdict on unprocessed TRANSFER marks nothing | bank.py:36-41 history lookup | T2:597 | DONE |
| gen | Never raises / never 500 | bank.py:130-132 | T1:188 | DONE |

## Counts
DONE 28, PARTIAL 0, MISSING 0.

## Minor risks (not spec violations)
- bank.py:101 credits INTERNAL counterparty without checking an "A-" prefix; unknown accounts get balance 0 + amt. Spec says "receiving A- account"; only matters if hidden nights use INTERNAL to a non-A- id.
- bank.py:127-129 an ANALYST_VERDICT or non-money event always returns plain ACK; a money-out event with an unknown type is impossible after validation.
- Repo-wide: no dedicated test that a verdict targeting a given-up seq is a no-op.
