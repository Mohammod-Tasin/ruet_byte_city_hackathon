import asyncio
from app import sequencer as S
from app.session import Session


def test_gap_giveup_huge_seq_is_cheap():
    s = Session("x", {"gap_timeout_ms": 1}); s.next_seq = 1
    rt = S._Runtime(); rt.pending = {10**12: None}
    s.config = {"gap_timeout_ms": 1}
    asyncio.run(S._gap(s, rt, 1))
    assert s.next_seq == 10**12 and len(s.given_up) == 0
