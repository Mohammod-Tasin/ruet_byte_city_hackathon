"""Perf guard: every f.* feature over a 3000-event history must stay well under 1 s total."""
import sys, time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import features
from app.models import DHAKA
from app.session import Session


def test_all_features_fast_on_big_history():
    t0 = datetime(2026, 12, 10, 22, 30, tzinfo=DHAKA)
    types = ["LOGIN", "TRANSFER", "CARD_TXN", "MFS_CASHOUT", "BILL_PAY"]
    hist = [{"type": types[i % 5], "ts": (t0 + timedelta(seconds=10 * i)).isoformat(), "account_id": "A-1",
             "customer": {"id": "C-1"}, "device_id": "D-1", "card_id": "K-1", "amount": 100 + i, "success": i % 2 == 0,
             "counterparty": {"account_id": f"X-{i % 7}"}, "agent_id": "AG-1"} for i in range(3000)]
    s = Session("S", {}, balances={"A-1": 1})
    s.history = hist
    ev = dict(hist[-1], ts=(t0 + timedelta(seconds=30001)).isoformat(), type="TRANSFER")
    t = time.perf_counter()
    for name in features._FEATURES:
        features.get_fact(name, ev, s)
    assert time.perf_counter() - t < 1.0
