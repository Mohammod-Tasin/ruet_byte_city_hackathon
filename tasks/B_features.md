# Task B — Facts & features (18 marks — the largest dimension)

Status: done (`app/features.py` implemented).

Files you own: `app/features.py`, `tests/test_features.py`. Branch: `b`.
Read first: Rule Language §1.4 (box "missing facts"), §1.5, §1.6, §2 (the whole keyword table). AGENTS.md, PLAN.md.

## `get_fact(name: str, event: dict, session: Session) -> value | MISSING`
Never raise. Anything unknown → `MISSING`. `session.history` = earlier processed events (current NOT included).

### 1. `event.<dotted.path>`
Walk the dicts. Absent key or `None` → MISSING. `""` is present. A list on the way → MISSING (arrays can't be addressed).

### 2. Built-in facts (RL §1.5)
| name | value |
|---|---|
| account.balance | `session.balances[event["account_id"]]` (available, just before this event). Money-out only. |
| txn.hour | Dhaka hour of `ts`, 0–23. Money-out only. |
| txn.geo_is_home | `event.geo == customer.home_geo` exactly. Only money-out events that HAVE geo (TRANSFER, MFS_CASHOUT); else MISSING |
| txn.amount_pct_of_monthly_avg | `amount * 100 // max(1, avg_monthly_out)` (integer floor). Money-out only. |
| counterparty.is_new | `first_seen is None`. TRANSFER only. |
| counterparty.first_seen_days | Dhaka calendar days from first_seen date to the event's Dhaka date. MISSING if first_seen null. TRANSFER only. |
| counterparty.confirmed_fraud | `counterparty.account_id in session.confirmed_fraud`. TRANSFER only. |
| counterparty.mins_since_beneficiary_add | whole minutes (floor) since the LATEST earlier BENEFICIARY_ADD of the same customer whose `beneficiary.account_id == counterparty.account_id`. MISSING if never. TRANSFER only. |

"Money-out" = `models.MONEY_OUT`. On other events these are MISSING.

### 3. Features `f.*` (RL §1.6 + §2)
General rules (RL §1.6 — read them twice):
- Window "in the W minutes before" = past event ts in `[t − W, t]`, both ends included (W in minutes, exact seconds).
- Key = same account / customer / card / device / payee as the CURRENT event. If the current event has no value
  at that key → the feature is MISSING (e.g. a card feature on a TRANSFER). A past event without that key never counts.
- "The current event also counts if it qualifies" only for: f.agents_90m, f.card_max_120m, f.cp_senders_30m,
  f.out_sum_30m_inc, f.senders_15m, f.senders_to_cp_60m. All others: current does NOT count.
- "0 if none" vs "Missing if none" — follow the table exactly per feature.
- "Different values (values of different types differ)" → count distinct `(type(v), v)`; `True` and `1` differ.
- "events without event.amount are skipped" in sums (e.g. LOGIN in f.cust_amt_60m).
- "Minutes since" = floor of (t − past_ts) in whole minutes, from the LATEST matching earlier event.
- Templates: f.out_count_{10,15,20,25,30}m · f.out_sum_{15,30,60,90}m · f.failed_logins_{20,30,45,60}m.
  Any other N → MISSING.
- Outgoing payments = TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY.
Implement EVERY row of the table (≈40 keywords). A table-driven implementation is best:
`(event_types, key_path, window, include_current, aggregate, filter)`.

Night 0 check (seq 6): f.mins_since_sim_swap=15, counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2.

## Prompt for your AI agent
```
Read AGENTS.md, PLAN.md, tasks/B_features.md and docs/Night_Watch_Rule_Language.pdf sections 1.4, 1.5, 1.6 and 2
(every row of the keyword table). Implement app/features.py get_fact() covering event.* paths, all built-in facts,
and EVERY feature keyword in the table, table-driven. Then tests/test_features.py: for EACH keyword at least
(a) the boundary of its window (exactly W minutes ago counts, W min + 1 s does not), (b) wrong key does not count,
(c) current event counts or not as the table says, (d) empty history → 0 or MISSING as the table says,
(e) current event lacking the key → MISSING. Include the Night 0 seq 6 values. Build sessions/events by hand
in the tests. Edit only files B owns. Run pytest until green, show me the diff, commit on branch b.
```
