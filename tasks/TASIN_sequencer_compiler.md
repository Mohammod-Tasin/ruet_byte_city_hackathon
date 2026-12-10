# Task Tasin — Sequencer + rule compiler

Status: done (`app/sequencer.py`, `app/compiler.py` implemented).

Files: `app/sequencer.py`, `app/compiler.py` (+ shared `main.py`, `models.py`, `session.py`).
Read: Problem §5.1, §6, §8.4 (409/422 rows), RL §1 (all), §1.7, §1.8, §2.

## Part 1 — `sequencer.submit(event) -> (status, body)`
Per session, events are processed ONE AT A TIME, in seq order, by a single pump. Many sessions run concurrently.
1. `validate()` → 400: return it. No state change, not stored, does not take the seq's turn.
2. SESSION_START (seq 1, sent alone): if session exists → treat as duplicate (step 3). Else create Session from config,
   compile (await), store ACK or 422, append to history, next_seq = 2.
3. Duplicate: seq already in `responses` → payload equal ignoring `received_at` → return the STORED response
   (even if rules changed since; a stored 422 is replayed as 422). Different → 409 PAYLOAD_MISMATCH.
   Same seq still waiting (not processed yet) → equal: await the same future; different → 409 PAYLOAD_MISMATCH.
4. `seq < next_seq` and not stored (given up) → 409 STALE_SEQ.
5. `seq == next_seq` → process now. `seq > next_seq` → park in `pending[seq]` with a Future and await it.
6. Pump (after every arrival and every processed event): while `next_seq in pending` → process it, resolve its
   future, `next_seq += 1`. If `pending` is non-empty but `next_seq` is not there → start ONE gap timer
   (`config.gap_timeout_ms`) for that missing seq; when it fires and the seq still hasn't come → `given_up.add(seq)`,
   `next_seq += 1`, pump again. Cancel the timer if the missing seq arrives. A late copy of a given-up seq → STALE_SEQ.
7. Processing = RULES_UPDATE → compile (failure: 422, keep old ruleset) · else `bank.process`. Then store
   `(status, body, payload)` in `responses[seq]` and append the event to `history` (also for 422 — it took its turn).
8. Wrap everything: no exception may escape; every request answers in < 8 s.
Test with Night 0: waves `ooo` order [4, 3] → 4 must wait for 3, then both answer.

## Part 2 — `compiler.compile_ruleset(ruleset) -> CompiledRuleset`
- Each rule `text` → LLM → JSON `{when, then{decision,reason,freeze}, stop}`. Compile rules in parallel (asyncio.gather).
- System prompt = RL §1.1–1.7 + the FULL keyword table + the Night 0 example (text → compiled JSON) + strict output rules:
  only keywords from the table; a concept not in the table → fact `"undefined.<short_name>"` (reads as missing);
  numbers exactly as written; strings exactly as quoted; enum words → exact enum (e.g. "aged 60 or more" → "60+");
  "the number 1" → integer 1 vs "the string "7000"" → "7000"; boundary words map per RL §1.7.
- Validate the output: structure, ops ∈ {eq,neq,gt,gte,lt,lte,in,not_in,contains_any,is_missing}, numeric ops have int values,
  in/not_in/contains_any have lists, decision/reason enums valid, freeze only true on DECLINE, nesting ≤ 5.
  Invalid → retry once; still invalid → CompileError (→ 422).
- Cache by sha256(text) in memory AND in a JSON file (`/app/data/compile_cache.json`) so identical texts compile
  identically and instantly. temperature 0. Total time budget 6 s.
- `id`, `priority`, `enabled` come from the JSON, never from the LLM. Sort by (priority, id).
- API key from env (`.env` on the server, never in git).
- Provider order: Gemini first, then Cerebras. Mistral and Meta are not default providers.
- Deploy is manual: run `/opt/bytecity/deploy.sh` on the VPS.

## Prompts
Sent from the chat: Part 1 first, then Part 2.
