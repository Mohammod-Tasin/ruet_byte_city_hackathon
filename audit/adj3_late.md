# adj3: g18 S-1802 seq 6 LOGIN (gap wave), oracle 409 vs app 200

Verdict: HARNESS ARTIFACT (tests/replay_inprocess.py build_schedule). App correct, oracle correct on what it was fed.

Root cause: build_schedule keys `by_seq` by seq alone (`by_seq.setdefault(s, d)`) and matches gap waves to late copies
without the session. For S-1801 gap lost=6 (late 6 = RULES_UPDATE), `by_seq[6]` is S-1802's seq-6 LOGIN, so that delivery is
scheduled a SECOND time (after the S-1801 gap block, +5500 ms). So S-1802 seq 6 is sent twice:
 1. in its own gap block (lost=5, parked behind 5): app gives up 5 after 1500 ms, processes 6 -> 200 ACK (correct);
 2. as a bogus "late" copy -> identical payload of a processed seq -> replays 200.
run_oracle.timeline() maps delivery index -> time, so the later send overwrites the earlier; the oracle sees seq 6 only at the
late time, after 5 was given up and 6 not yet... it answers 409, and that one expectation is compared to BOTH sends.
Same bug: the real S-1801 late seq-6 RULES_UPDATE is only sent via the fallback loop (it passed).
Timer semantics (_arm/_gap: one timer per missing seq, not restarted by later arrivals) match the oracle; not involved.

Spec (6.2): "A late copy of a dropped event ... arrives at least 4 s after its slot was given up"; STALE_SEQ: "An event arrives
after the night has already moved past its seq without it." Seq 6 was never given up (only 5 was).

Minimal fix (tests/replay_inprocess.py, A's file): key by_seq by (session, seq) and in the gap loop match `lost`/`order`
against the gap wave's session (waves have "session"); look up `by_seq.get((session, lost))`.
