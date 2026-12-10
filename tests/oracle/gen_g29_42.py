"""Generates tests/oracle/nights/g29..g42 (events + waves only, no expected bodies).
Rule texts come ONLY from tests/nights/rule_texts.json. Run: python tests/oracle/gen_g29_42.py"""
import json, pathlib
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "tests/oracle/nights"
TXT = json.loads((ROOT / "tests/nights/rule_texts.json").read_text(encoding="utf-8"))
TZ = timezone(timedelta(hours=6))
T0 = datetime(2026, 12, 10, 22, 30, tzinfo=TZ)
iso = lambda d: d.isoformat()
CUST = {"C-1": ("A-1", "SALARIED", "Dhaka"), "C-2": ("A-2", "STUDENT", "Rajshahi")}


def cust(cid="C-1"):
    return {"id": cid, "segment": CUST[cid][1], "age_band": "26-35", "avg_monthly_out": 30000,
            "home_geo": CUST[cid][2], "account_age_days": 800, "last_active_days": 1}


def cp(i, first_seen=None):
    return {"account_id": f"X-{i}", "bank": "Eastern Bank", "name": f"Payee {i}", "first_seen": first_seen}


def rules(version, items):  # items: (id, priority, enabled, textkey)
    return {"version": version, "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": i, "priority": p, "enabled": e, "text": TXT[k]["text"]} for i, p, e, k in items]}


class Night:
    def __init__(self, n, title, mechanic, rs, balances=(100000, 100000), hold_cap=5):
        self.n, self.title, self.mech, self.sid = n, title, mechanic, f"S-g{n}"
        self.evs, self.used = [], set()
        for _, _, _, k in rs:
            self.used.add(k)
        acc = [{"account_id": CUST[c][0], "customer_id": c, "balance": b} for c, b in zip(CUST, balances)]
        self.add(0, "SESSION_START", config={"night_start": iso(T0), "night_end": iso(T0 + timedelta(hours=5, minutes=30)),
                 "hold_capacity_per_hour": hold_cap, "gap_timeout_ms": 1500, "accounts": acc,
                 "rules": rules("R-1", rs) if rs else rules("R-1", [])})

    def add(self, minute, typ, sec=0, **f):
        ts = T0 + timedelta(minutes=minute, seconds=sec)
        e = {"session_id": self.sid, "seq": len(self.evs) + 1, "received_at": iso(ts + timedelta(seconds=3)),
             "ts": iso(ts), "type": typ}
        e.update(f)
        self.evs.append(e)
        return e["seq"]

    def _m(self, minute, typ, c, **f):
        return self.add(minute, typ, customer=cust(c), account_id=CUST[c][0], **f)

    def transfer(self, m, amt, c="C-1", i=1, memo="x", rail="NPSB", first_seen=None, sec=0):
        return self._m(m, "TRANSFER", c, rail=rail, device_id="D-1", geo="Dhaka", counterparty=cp(i, first_seen),
                       amount=amt, memo=memo, sec=sec)

    def cashout(self, m, amt, c="C-1"): return self._m(m, "MFS_CASHOUT", c, amount=amt, agent_id="AG-1", geo="Dhaka", memo="cash")
    def bill(self, m, amt, c="C-1"): return self._m(m, "BILL_PAY", c, amount=amt, biller_category="ELECTRICITY")

    def card(self, m, amt, c="C-1", country="US", mode="ONLINE", sec=0):
        return self._m(m, "CARD_TXN", c, amount=amt, card_id="CARD-1", entry_mode=mode,
                       merchant={"id": "M-1", "category": "ELECTRONICS", "country": country}, sec=sec)

    def login(self, m, ok, c="C-1", sec=0): return self.add(m, "LOGIN", customer=cust(c), device_id="D-1", geo="Dhaka", success=ok, sec=sec)
    def swap(self, m, c="C-1"): return self.add(m, "SIM_SWAP", customer=cust(c))
    def salary(self, m, amt, c="C-1"): return self.add(m, "SALARY_CREDIT", customer=cust(c), account_id=CUST[c][0], amount=amt, source="Byte Ltd")
    def verdict(self, m, ref, v): return self.add(m, "ANALYST_VERDICT", ref_seq=ref, verdict=v)
    def update(self, m, ver, items):
        self.used |= {k for *_, k in items}
        return self.add(m, "RULES_UPDATE", rules=rules(ver, items))
    def end(self, m): return self.add(m, "SESSION_END")

    def dump(self, ooo=(), gap=None):
        """ooo: list of seq lists, each = one out-of-order block (send order = reversed seqs unless given as list).
        Waves follow the Night 0 / night_5 format."""
        blocks = {s: (b, lst) for b, lst in enumerate(ooo) for s in lst}
        waves, dl, i, done = [], [], 1, set()
        by = {e["seq"]: e for e in self.evs}
        order = sorted(by)
        run = []
        for s in order:
            if s in blocks and blocks[s][0] not in done:
                if run: waves.append({"kind": "seq", "seqs": run}); run = []
                b, lst = blocks[s]; done.add(b)
                waves.append({"kind": "ooo", "block": b, "order": list(lst), "stagger_ms": 40})
            elif s not in blocks:
                run.append(s)
        if run: waves.append({"kind": "seq", "seqs": run})
        # keep waves in send order: rebuild by seq position
        waves = []
        run = []
        done = set()
        for s in order:
            if s in blocks:
                if run: waves.append({"kind": "seq", "seqs": run}); run = []
                b, lst = blocks[s]
                if b not in done:
                    done.add(b); waves.append({"kind": "ooo", "block": b, "order": list(lst), "stagger_ms": 40})
            else:
                run.append(s)
        if run: waves.append({"kind": "seq", "seqs": run})
        for s in order:
            d = {"event": by[s], "wave": "ooo" if s in blocks else "seq"}
            if s in blocks: d["block"] = blocks[s][0]
            dl.append(d)
        doc = {"night": f"g{self.n}", "title": self.title, "mechanic": self.mech, "path": "main",
               "format_notes": "Same as tests/nights/night_5_out_of_order.json minus expected data: deliveries listed in seq order, "
                               "wave 'seq' = in order, wave 'ooo'+block k = part of ooo block k; waves[] gives SEND order "
                               "(ooo order = seqs in send order, stagger_ms between sends). NO status/body: oracle fills them.",
               "waves": waves, "rules_used": sorted(self.used), "deliveries": dl}
        (OUT / f"night_g{self.n}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
        return self.used


A = ("R-A", 10, True, "R1_ATO02")
used = set()
def fin(n, **k): used.update(n.dump(**k))

# g29: RULES_UPDATE adds rule that reads history from BEFORE the update
n = Night(29, "update reads pre-update history", "RULES_UPDATE after sim swap + out txns; rule sees them", [])
n.swap(5); n.transfer(10, 4000, i=1); n.cashout(15, 2000)
n.transfer(20, 3000, i=2)                     # no rules yet -> default
n.update(21, "R-2", [A])                      # swap 16m ago, out_count_10m has MFS at 15? (21-10=11 -> only t=20..)
n.transfer(22, 3000, i=3)                     # new payee, out in 10m (the t=20 one) -> DECLINE+freeze
n.transfer(23, 100, i=4); n.end(30); fin(n)

# g30: failed login 45m window boundary
n = Night(30, "failed logins 45m inclusive boundary", "R2_ATO03: fails at exactly t-45 count, t-46 do not",
          [("R-ATO3", 20, True, "R2_ATO03")])
n.swap(1); n.login(2, False, sec=0)   # t=2m
n.login(3, False)                      # t=3m
n.transfer(48, 1000, i=1)              # window [3,48]: fails at 3 and ... 2 is out(46)->count1 -> approve
n.login(49, False)
n.transfer(94, 1000, i=2)              # window [49,94]: fail@49 only +? count1
n.login(95, False); n.login(96, False)
n.transfer(140, 1000, i=3)             # window [95,140]: 95 inclusive,96 -> count2, swap 139m ago -> no (>60) approve
n.swap(141); n.login(142, False); n.login(143, False)
n.transfer(186, 1000, i=4)             # [141,186]: fails 142,143 =2; swap 45m -> HOLD
n.transfer(188, 1000, i=5)             # [143,188]: only 143 -> count1 -> approve
n.end(190); fin(n, ooo=[[8, 7]])

# g31: multi-match severity
n = Night(31, "multi-match severity", "HOLD + DECLINE-continue + APPROVE-continue on one event",
          [("R-ENUM", 5, True, "03_in_enum_approve"), ("R-MULE", 10, True, "01_not_over_group"),
           ("R-NUM", 20, True, "06_number_1_and_string_7000"), ("R-BN", 30, True, "05_contains_any_bangla")],
          balances=(100000, 100000))
n.transfer(5, 450, c="C-2", i=1, memo="hello", rail="NPSB")        # enum approve; not(<5000&NPSB)=false
n.transfer(10, 7000, c="C-1", i=2, memo="7000")                    # new payee: mule HOLD + decline(06) -> DECLINE
n.transfer(15, 6000, c="C-1", i=3, memo="Bikash CASH out", rail="RTGS")  # HOLD x2
n.transfer(20, 300, c="C-2", i=4, memo="বিকাশ", rail="BEFTN")      # approve+hold(mule)+hold(bn) -> HOLD
n.transfer(25, 450, c="C-2", i=5, memo="ok", rail="NPSB", first_seen="2026-12-01")
n.end(30); fin(n)

# g32: disabled rules and enabling via update
n = Night(32, "disabled then enabled", "enabled:false rule never matches; RULES_UPDATE enables it",
          [("R-MEMO", 10, False, "02_is_missing"), ("R-HOLD", 20, True, "01_not_over_group")])
n.transfer(5, 30000, i=1, memo=None)
n.update(10, "R-2", [("R-MEMO", 10, True, "02_is_missing"), ("R-HOLD", 20, False, "01_not_over_group")])
n.transfer(12, 30000, i=2, memo=None); n.transfer(14, 30000, i=3, memo="m", rail="RTGS")
n.update(16, "R-3", [("R-MEMO", 10, True, "02_is_missing"), ("R-HOLD", 20, True, "01_not_over_group")])
n.transfer(18, 30000, i=4, memo="m", rail="RTGS"); n.transfer(20, 25000, i=5, memo=None)
n.end(25); fin(n, ooo=[[4, 3]])

# g33: stop vs continue, priority order
n = Night(33, "stop vs continue", "priority 5 stop approve-all hides later; lower priority via update removes it",
          [("R-ALL", 5, True, "11_empty_all"), ("R-ATO", 10, True, "R1_ATO02")])
n.swap(2); n.transfer(5, 60000, i=1)
n.update(8, "R-2", [("R-ALL", 50, True, "11_empty_all"), ("R-ATO", 10, True, "R1_ATO02")])
n.transfer(10, 60000, i=2); n.update(12, "R-3", [("R-ATO", 10, True, "R1_ATO02"), ("R-MEMO", 11, True, "02_is_missing")])
n.transfer(14, 25000, i=3, memo=None); n.transfer(16, 25000, i=4, memo="a")
n.end(20); fin(n)

# g34: out_sum_60m / failed logins 30m / balance, window boundary
n = Night(34, "out_sum_60m boundary", "nested any/all; sum >200000 incl. event at exactly t-60",
          [("R-NEST", 10, True, "08_nested_either_both")], balances=(900000, 100000))
n.transfer(0, 100000, i=1); n.transfer(5, 100000, i=2)
n.transfer(60, 1, i=3)      # window [0,60]: 200000+? out_sum includes current? (exclusive of current) -> 200000 not >
n.transfer(65, 1, i=4)      # [5,65]: 100000+1.. -> approve
n.transfer(66, 100001, i=5); n.transfer(70, 5, i=6)  # [10,70] 100001+1+... approve ; includes
n.cashout(75, 100000); n.bill(76, 1); n.transfer(77, 1, i=7)
n.end(80); fin(n, ooo=[[4, 3]])

# g35: card count 5m boundary
n = Night(35, "card_cnt_5m boundary", "card txns exactly 5m apart; online foreign",
          [("R-CT", 10, True, "04_not_in_freeze")])
n.card(0, 100); n.card(1, 100); n.card(2, 100)
n.card(5, 100)               # window [0,5]: 0,1,2 =3 -> DECLINE+freeze
n.update(7, "R-2", [("R-CT", 10, True, "04_not_in_freeze")])
n.card(8, 100, country="IN"); n.card(30, 100); n.card(31, 100); n.card(32, 100, mode="POS"); n.card(35, 100)
n.end(40); fin(n)

# g36: hour / geo / out_count_15m
n = Night(36, "hold lte geo", "09: hour<=5 Dhaka, non-home geo, out_count_15m<=2; 15m boundary",
          [("R-DORM", 10, True, "09_hold_lte_geo")])
n.transfer(5, 100, i=1)
for k, m in enumerate((100, 105, 110, 115)):
    n.transfer(m, 100, i=2 + k)
n.transfer(130, 100, i=9)   # 15m window [115,130]: 115 only
n.salary(131, 500); n.transfer(145, 100, i=10)
n.end(150); fin(n)
# NOTE: night spans 22:30..; hour<=5 only in the 04:00+ range -> not reached; hour check sees false (documented)

# g37: confirmed fraud + verdicts
n = Night(37, "confirmed fraud via verdict", "12: payee confirmed fraud and first paid <=3 days",
          [("R-CF", 10, True, "12_confirmed_fraud")])
s = n.transfer(5, 1000, i=1, first_seen="2026-12-09")
n.transfer(8, 1000, i=2, first_seen="2026-12-01")
n.verdict(10, s, "FRAUD")
n.transfer(12, 1000, i=1, first_seen="2026-12-09")
n.transfer(14, 1000, i=2, first_seen="2026-12-01")
s2 = n.transfer(16, 1000, i=3, first_seen="2026-12-08"); n.verdict(18, s2, "LEGIT"); n.transfer(20, 1000, i=3, first_seen="2026-12-08")
n.verdict(22, 3, "FRAUD"); n.transfer(24, 1000, i=2, first_seen="2026-12-01")
n.end(30); fin(n)

# g38: update removes then re-adds; ooo around update
n = Night(38, "update ooo", "RULES_UPDATE inside an out-of-order block; later events use new ruleset",
          [("R-A", 10, True, "R1_ATO02")])
n.swap(1); n.transfer(3, 5000, i=1)
n.update(5, "R-2", [("R-B", 10, True, "R2_ATO03")])
n.transfer(6, 60000, i=2); n.login(7, False); n.login(8, False)
n.transfer(9, 100, i=3)
n.update(10, "R-3", [("R-A", 10, True, "R1_ATO02"), ("R-B", 20, True, "R2_ATO03")])
n.transfer(11, 100, i=4); n.transfer(12, 100, i=5); n.end(15); fin(n, ooo=[[4, 3, 5], [10, 9, 8]])

# g39: unicode memo
n = Night(39, "unicode memo contains_any", "05 Bangla + ASCII case-insensitive; null memo; 02 missing",
          [("R-BN", 10, True, "05_contains_any_bangla"), ("R-MEMO", 20, True, "02_is_missing")])
for k, m in enumerate(["বিকাশ পাঠাও", "send CASH now", "cAsH", "hello", "বিকাশ", None, "", "ক্যাশ"]):
    n.transfer(3 + 2 * k, 30000 if k % 2 else 100, i=k + 1, memo=m)
n.end(30); fin(n)

# g40: constant rules
n = Night(40, "weird rules together", "empty in, undefined fact, number-vs-string, in-enum",
          [("R-E", 10, True, "10_empty_in"), ("R-U", 20, True, "07_undefined_concept"),
           ("R-N", 30, True, "06_number_1_and_string_7000"), ("R-S", 40, True, "03_in_enum_approve")])
n.transfer(5, 450, c="C-2", i=1, memo="7000"); n.transfer(7, 450, c="C-1", i=2, memo="7000")
n.transfer(9, 7000, c="C-1", i=3, memo=7000 if False else "7001", first_seen="2026-12-10")
n.cashout(11, 100, c="C-2"); n.bill(13, 100, c="C-2"); n.end(20); fin(n)

# g41: out_count_10m across types + sim swap at exactly 60m
n = Night(41, "ATO exact boundaries", "R1_ATO02: swap exactly 60m ago; out count 10m across MFS/card/bill",
          [("R-A", 10, True, "R1_ATO02")])
n.swap(0); n.salary(1, 100000)
n.transfer(60, 100, i=1)                 # swap 60m, new payee, no out in 10m, amt<50000 -> approve
n.bill(62, 100); n.transfer(72, 100, i=2)   # bill at 62: exactly 10m before 72 inclusive -> count1; swap 72>60 -> approve
n.swap(80); n.cashout(81, 100); n.transfer(91, 100, i=3)   # cashout exactly 10m -> DECLINE
n.card(100, 100); n.transfer(111, 100, i=4)  # card 11m ago -> approve
n.transfer(140, 50000, i=5)                  # swap 60m, amt>=50000 -> DECLINE
n.transfer(141, 49999, i=6); n.end(145); fin(n, ooo=[[6, 5]])

# g42: gap + holds capacity 2, update mid
n = Night(42, "hold capacity + update", "hold_capacity_per_hour=2; holds from 01 rule; update mid-night",
          [("R-MULE", 10, True, "01_not_over_group")], hold_cap=2)
for k in range(4): n.transfer(2 + k, 6000, i=k + 1, rail="RTGS")
n.update(8, "R-2", [("R-MULE", 10, True, "01_not_over_group"), ("R-ATO", 5, True, "R1_ATO02")])
n.swap(9); n.transfer(10, 6000, i=9, rail="RTGS"); n.transfer(11, 60000, i=10)
n.transfer(70, 6000, i=11, rail="RTGS"); n.transfer(71, 6000, i=12, rail="RTGS"); n.transfer(72, 6000, i=13, rail="RTGS")
n.end(80); fin(n, ooo=[[5, 4], [12, 11]])

side = {TXT[k]["text"]: TXT[k]["compiled"] for k in sorted(used)}
(OUT / "rule_sidecar_g29_42.json").write_text(json.dumps(side, indent=1, ensure_ascii=False), encoding="utf-8")
print(len(side), "rule texts;", len(list(OUT.glob("night_g*.json"))), "nights")
