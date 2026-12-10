# adj2 duplicates verdict
Verdict: HARNESS/GENERATOR bug. App is right.
Spec Problem 6: "The same event may reach you more than once (same seq, same payload). Answer a duplicate with exactly the response you gave that seq the first time." DECISIONS.md 4: received_at excluded.
Dup payloads == first copies (only received_at differs for received_at_only; identical otherwise), dup_kind labels correct.
Cause: the 409 is STALE_SEQ, not PAYLOAD_MISMATCH. The original ooo copy of the dup'd seq was never sent. tests/replay_inprocess.py build_schedule keys send_order by `block` only, but ooo block ids restart per session (g25: S-2501 and S-2502 both block 0; g27 S-2701/S-2702; g28 S-2801/S-2802). send_order[0] is overwritten by the last session, so `[g[s] for s in order if s in g]` drops the other session's block (e.g. S-2502 seq 3,4 never sent) -> gap timeout -> dup arrives as stale. Same drop explains the other g25/g27/g28 balance/HOLD_CAPACITY diffs.
Fix: key by (session, block) in send_order and in the grouping loop, in tests/replay_inprocess.py (A's file), or make generator block ids globally unique.
