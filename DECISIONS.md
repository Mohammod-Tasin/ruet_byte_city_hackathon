# DECISIONS.md — spec points the docs do not settle

Each line: question → what we do → status. Change only via Tasin.

1. **Several matched rules, no stop: which decision wins?** → the most severe among matched rules:
   DECLINE > HOLD > APPROVE. If no rule matched → `default.decision`. — *Confirmed by organizers on Discord 20:05: left to participant design.*
2. **reason_codes with several matches** → reasons of matched rules in evaluation order, duplicates removed;
   `NONE` dropped when any other reason is present; no match → `[default.reason]`. — *Confirmed by organizers on Discord 20:05: left to participant design.*
3. **Freeze** (problem §10.2 step 6): only if the FINAL decision is DECLINE and any matched rule with decision DECLINE has freeze.
4. **Duplicate detection** compares the payload WITHOUT `received_at` (it is network-dependent). Same → replay stored
   response; different → 409 PAYLOAD_MISMATCH.
5. **Ruleset failed to compile at SESSION_START** → `ruleset = None`; money-out events that reach the engine get
   `default` (from the raw JSON), `matched_rules: []`, `facts: {}`.
6. **balance_after on DECLINE / FROZEN / INSUFFICIENT_FUNDS** → the unchanged available balance.
7. **Hold capacity hour key** = Dhaka hour of the held event's `ts` (`YYYY-MM-DDTHH`).
8. **ANALYST_VERDICT FRAUD on a TRANSFER we never processed** → no payee known → nothing marked.
