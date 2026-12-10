# DECISIONS.md — spec points the docs do not settle

Each decision: question, what we do, status. Change only via Tasin.

## Rules engine

1. **Several matched rules, no stop: which decision wins?**
   - We use the most severe matched decision: DECLINE > HOLD > APPROVE.
   - If no rule matched, we use `default.decision`.
   - Status: confirmed by organizers on Discord 20:05. Left to participant design.

2. **What are the `reason_codes` when several rules match?**
   - We list the reasons of matched rules in evaluation order, without duplicates.
   - `NONE` is dropped when any other reason is present.
   - If no rule matched, the result is `[default.reason]`.
   - Status: confirmed by organizers on Discord 20:05. Left to participant design.

3. **When is an account frozen?** (problem §10.2 step 6)
   - Only if the final decision is DECLINE and a matched DECLINE rule has `freeze`.

## Sequencing and sessions

4. **How do we detect duplicates?**
   - We compare the payload without `received_at`, because it depends on the network.
   - Same payload: replay the stored response.
   - Different payload: 409 `PAYLOAD_MISMATCH`.

5. **What if the ruleset fails to compile at SESSION_START?**
   - `ruleset = None`.
   - Money-out events that reach the engine get `default` (from the raw JSON), `matched_rules: []` and `facts: {}`.

## Bank

6. **What is `balance_after` on DECLINE, FROZEN and INSUFFICIENT_FUNDS?**
   - The unchanged available balance.

7. **What is the hold capacity hour key?**
   - The Dhaka hour of the held event's `ts`, as `YYYY-MM-DDTHH`.

8. **What if ANALYST_VERDICT says FRAUD for a TRANSFER we never processed?**
   - No payee is known, so nothing is marked.

## Added after implementation

Each item below was checked against the current code.

9. **Which event does a "latest earlier event" feature use?**
   - `f.last_memo`, `f.last_out_memo`, `f.last_reset_method` and `f.new_device` pick the latest event by `ts`.
   - On equal `ts`, the later history entry wins.
   - Status: implemented.

10. **How are float amounts treated?**
    - Amounts are whole Taka. A float such as `10000.0` is ignored by the sum, max, `dev_big` and small-card features.
    - Status: implemented.

11. **What if the LLM compiler cannot answer?**
    - A compile timeout, an unset provider, or an LLM quota or network failure leaves the rules pending. We answer ACK, never 422.
    - Pending rules are resolved at the next money-out event.
    - We return 422 only for invalid output twice, or for a bad ruleset structure.
    - Status: implemented.

12. **Which leaf values can a rule use?**
    - A leaf value of any JSON type except an object compiles.
    - A type mismatch at evaluation time is false (RL §1.4).
    - Status: implemented.

13. **How do we bound the gap timeout and parked sequences?**
    - The gap timeout is clamped to 0..60000 ms.
    - A very large parked `seq` does not build a giant `given_up` set.
    - Status: implemented.
