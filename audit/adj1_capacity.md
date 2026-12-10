# adj1: HOLD_CAPACITY_EXCEEDED disagreements (g16, g25, g27, g28)

Verdict: HARNESS ARTIFACT in tests/replay_inprocess.py build_schedule (A's file). App and oracle are both right.

Root cause: the `ooo` branch of build_schedule groups deliveries by `block` only (not session_id) and
`send_order[block]` is keyed by block only, so with several sessions the later wave's `order` overwrites the earlier one
(g16: block 0 = S-1601 order [5,4], then S-1602 order [6,4] wins). Then `g = {_seq_of(x): x ...}` is keyed by seq alone,
so same-seq events of different sessions collide (S-1601 seq4 vs S-1602 seq4), and `[g[s] for s in order if s in g]`
silently DROPS deliveries. g16 replays 21 of 24 deliveries; the dropped ones include S-1601 seq4/5 (the first HOLD that
consumes the capacity) -> the app never sees that HOLD, capacity is not used, the later transfer correctly gets
HOLD/MULE_ACTIVITY and balance_after is higher by exactly the missing/held amount. Also a spurious 409 on S-1602 seq5
(wrong-session event reordered/duplicated into the batch).
Evidence: replay prints 21 total vs 24 deliveries in the fixture; S-1601 seq 4,5,7,8,9 never appear in the output.
Same pattern in g25 (blocks 0/1 shared by S-2501..S-2503), g27 (block 0 shared by S-2701/S-2702), g28 (block 0 by S-2801/S-2802).

Spec check (Problem Statement 10.2 step 5 / 10.3): "The decision is HOLD and this hour's capacity is used up: the decision
becomes APPROVE and reason_codes becomes [HOLD_CAPACITY_EXCEEDED]"; "at most hold_capacity_per_hour holds in each hour, by the
Dhaka clock, in which the held events happened. Only final HOLDs use capacity". app/bank.py L83-91 and tests/oracle/bank.py
L226-231 implement the same thing (Dhaka hour of event ts, count final HOLDs, cap per session config). No order/hour-key
difference found; per-session capacity differs in g16 (S-1601 cap 1, S-1602 cap 2) and both sides read it per session.

Per group: g16 6/7/11, g25 5/7/8, g27 7/8, g28 8 -> HARNESS ARTIFACT (not APP wrong, not ORACLE wrong).
Minimal fix (owner A, tests/replay_inprocess.py, not applied): key send_order by (session_id, block) and `g` by
(session_id, seq); in the ooo grouping branch split the consecutive same-block run per session. Re-run the oracle after.
Note oracle's run_oracle.timeline reuses build_schedule only for t_ms, so oracle expectations are unaffected.
