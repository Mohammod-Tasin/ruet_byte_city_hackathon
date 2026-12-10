# S11 risk audit (48 h evaluation) - read-only review

Timing facts (Problem Statement §6.2/§12): 8 s per /decide, gap 1500 ms, bursts ~30, several nights concurrently, /health 200 within 90 s, service up until 12 Dec 22:00.

## Ranked risks

1. HIGH - Pending-rule retry stacks across a queued burst (latency > 8 s)
   - app/sequencer.py:91-92 calls `resolve_pending` (up to PENDING_BUDGET_S=3 s, app/compiler.py:389) before EVERY money-out event while any rule is pending; the pump is strictly serial per session (sequencer.py:105-116).
   - If the LLM is down/rate-limited and a rule stays pending, event k in a parked burst of 30 waits for k x 3 s. Only the first 2 events finish inside 8 s; the rest time out and "have no effect" / fail every check.
   - Pairs marked exhausted (compiler.py:320) skip fast, but plain timeouts (compiler.py:314) are not marked, so each event burns the full 3 s.
   - Mitigation: after one failed resolve, set a per-ruleset `next_retry` (e.g. now+30 s) and skip `resolve_pending` until then; or cap to 1 attempt per session per 10 s.

2. HIGH - Gap give-up + compile exceed 8 s on RULES_UPDATE
   - Gap wait 1.5 s (sequencer.py:143) then `_compile` budget COMPILE_BUDGET_S=6.5 (sequencer.py:10,73) = 8.0 s+ overhead, past the 8 s client timeout when a RULES_UPDATE (or its predecessor) arrives out of order. Also any event parked behind an in-flight slow RULES_UPDATE inherits its 6 s.
   - Mitigation: make COMPILE_BUDGET_S 4.5 and compiler TOTAL_BUDGET_S 4.0 (compiler.py:34) when the event waited for a gap; simplest: reduce both globally, since cached rules cost ~0 s. Slow compile then yields pending (200 ACK) rather than 422.

3. HIGH - Unbounded `seq` makes gap give-up hang the whole loop (can break /health)
   - validate.py:136 only requires positive int. A parked seq like 10**12 makes `_gap` run `s.given_up.update(range(missing, upto))` (sequencer.py:149-150): billions of ints, blocks the single event loop, OOM at the 1 g limit (docker-compose mem_limit: 1g), /health stops answering, all concurrent nights die.
   - Even a modest forged seq (e.g. 50000) permanently gives up all slots below it and kills the night.
   - Mitigation: in `_gap` store a watermark instead of a set (`given_up_upto = upto`; test `seq < s.next_seq` already covers it, so just drop the set update), and reject/limit seq above e.g. next_seq+100000 in sequencer. The watermark change is 2 lines (sequencer.py:150).

4. MEDIUM - Restart / crash loses all state
   - SESSIONS and _RT are process memory (session.py:25, sequencer.py:21); only the compile cache is on disk (compose volume ./data). After any restart or OOM kill, live nights get `400 UNKNOWN_SESSION` (sequencer.py:163-164) for the rest of the night; "no reruns".
   - Mitigation: operational only (no deploys/reboots while a night may be running; PLAN already forbids VPS reboot). Do the final deploy early and stop redeploying. Optional: persist events by session in an append-only file and replay on boot (not minimal).

5. MEDIUM - Concurrent nights share LLM quota; new rules fall to pending
   - 12 concurrent nights each SESSION_START compile rules in parallel (compiler.py:370). One 429 marks that (key, model) exhausted for 60 s globally (compiler.py:280-281, 320-321); everyone then fails over to Cerebras, then pairs=None -> CompileUnavailable -> rules pending -> wrong decisions until resolved (and feeds risk 1). Cache only helps repeated texts.
   - Mitigation: raise concurrency headroom by checking Gemini/Cerebras quotas now, add a second Cerebras key, and pre-warm cache with likely rule texts (already done for Night 0).

6. MEDIUM - Slow compile becomes 422 at SESSION_START, ruleset None for the whole night
   - `asyncio.wait_for(..., 6.5)` timeout is mapped to `422 COMPILATION_FAILED` (sequencer.py:74-75) and ruleset stays None (DECISIONS #5). Normal LLM trouble returns pending (200) first because compiler budget 6.0 < 6.5, so this mainly triggers on event-loop starvation or many gathered calls. Cost: the night runs on defaults.
   - Mitigation: on TimeoutError in `_compile`, fall back to pending/ACK instead of 422 (only a real CompileError should 422).

7. LOW-MEDIUM - Exceptions swallowed as 200 ACK instead of a true answer
   - sequencer.py:94-96, 196-198, main.py:31-33, bank.py:130-132 return ACK on any bug. No 500 is possible (good), but a money-out event gets an ACK body (wrong shape, state not updated), failing its checks silently. A raise inside `validate` also becomes 200 ACK for a malformed event instead of 400.
   - Mitigation: keep; add error logging alerts. No code change needed for 500 safety.

8. LOW - Memory growth: sessions never evicted
   - No SESSION_END cleanup: `SESSIONS`, `_RT`, `Session.history/responses` (each response stores the payload, sequencer.py:111-112) live until restart. features scan history per fact (O(n) per event). For tens of nights x hundreds of events this is a few MB; not a 48 h risk unless a client loops thousands of sessions. Also `_RT` leaves done futures/timers none.
   - Mitigation: on SESSION_END response + 10 min, drop `_RT[sid]` and keep only `responses` (needed for duplicates); or cap SESSIONS at e.g. 500 oldest-evicted.

9. LOW - Event-loop blocking
   - LLM calls are async httpx (compiler.py:224-277); no sync LLM call blocks the loop. Sync work: `_save_cache` writes the whole cache JSON on every new compile (compiler.py:153-163, fine but grows), `bank.process` CPU (history scans), `_proj`/`_same` per duplicate. 30-request bursts are fine; `Session.lock` is unused (session.py:22) but the single-pump design makes it unnecessary. One worker only (Dockerfile), so no cross-worker split-brain.
   - Mitigation: none required; keep `--workers 1`.

10. LOW - /health
   - main.py:11-13 is a trivial async handler, cannot 500. It can only fail through risk 3 (loop blocked), OOM kill, or the container restarting (compose `restart: unless-stopped` recovers it, but state is lost per risk 4).

## Not found
- No path that raises HTTP 500: handler wraps submit, JSON errors (including RecursionError) give 400 MALFORMED_JSON (main.py:24-27).
- Duplicate in-flight requests are safe: `asyncio.shield` (sequencer.py:178,188) keeps the pump future alive when a client disconnects at 8 s.
