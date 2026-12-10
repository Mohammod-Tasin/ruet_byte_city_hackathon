"""Deterministic generator for oracle nights g01..g14 (events + waves only, no expected bodies).
Run: python tests/oracle/gen_g01_14.py   -> tests/oracle/nights/g01.json..g14.json + rule_sidecar_g01_14.json
Rule texts come only from tests/nights/rule_cache.json (via rule_texts.json)."""
import json, os, random
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
NIGHTS = os.path.join(HERE, "..", "nights")
OUT = os.path.join(HERE, "nights")
TXT = json.load(open(os.path.join(NIGHTS, "rule_texts.json"), encoding="utf-8"))
CACHE = json.load(open(os.path.join(NIGHTS, "rule_cache.json"), encoding="utf-8"))
TZ = timezone(timedelta(hours=6))
BASE = datetime(2026, 12, 10, 22, 30, tzinfo=TZ)
SEG = ["SALARIED", "STUDENT", "ELDERLY", "SMALL_BIZ"]


def iso(d):
    return d.isoformat(timespec="seconds")


class Night:
    def __init__(self, n, title, mech, rules, accts, cap):
        self.n, self.title, self.mech, self.rule_keys = n, title, mech, rules
        self.accts, self.cap, self.ev, self.rng = accts, cap, [], random.Random(n)
        self.waves = None
        self.add_raw(BASE, "SESSION_START", config={
            "night_start": iso(BASE), "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": cap, "gap_timeout_ms": 1500,
            "accounts": [{"account_id": f"A-{n}{i}", "customer_id": f"C-{n}{i}", "balance": b}
                         for i, b in enumerate(accts, 1)],
            "rules": self.ruleset("R-1", rules)})

    def ruleset(self, ver, keys):
        return {"version": ver, "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [{"id": "R-" + k, "priority": 10 * (i + 1), "enabled": True, "text": TXT[k]["text"]}
                          for i, k in enumerate(keys)]}

    def at(self, hhmm):
        h, m = map(int, hhmm.split(":")[:2]); s = int(hhmm.split(":")[2]) if hhmm.count(":") == 2 else 0
        return datetime(2026, 12, 10 if h >= 22 else 11, h, m, s, tzinfo=TZ)

    def add_raw(self, ts, typ, **f):
        e = {"session_id": f"S-g{self.n:02d}", "seq": len(self.ev) + 1,
             "received_at": iso(ts + timedelta(seconds=2)), "ts": iso(ts), "type": typ}
        e.update(f); self.ev.append(e); return e["seq"]

    def cust(self, a):
        return {"id": f"C-{self.n}{a}", "segment": SEG[a % 4], "age_band": "26-35", "avg_monthly_out": 40000,
                "home_geo": "Dhaka", "account_age_days": 700, "last_active_days": 1}

    def add(self, hhmm, typ, a=1, **f):
        ts = self.at(hhmm)
        if typ in ("SESSION_END", "ANALYST_VERDICT", "RULES_UPDATE"):
            return self.add_raw(ts, typ, **f)
        base = {"customer": self.cust(a)}
        if typ not in ("SIM_SWAP", "LOGIN", "SALARY_CREDIT", "REMITTANCE_IN"):
            pass
        if typ in ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY", "SALARY_CREDIT", "REMITTANCE_IN"):
            base["account_id"] = f"A-{self.n}{a}"
        base.update(f)
        return self.add_raw(ts, typ, **base)

    def xfer(self, hhmm, amt, a=1, rail="RTGS", payee=1, seen=None, memo="payment", **f):
        return self.add(hhmm, "TRANSFER", a, amount=amt, rail=rail, device_id=f"D-{self.n}{a}", geo="Dhaka",
                        counterparty={"account_id": "A-%d2" % self.n if rail == "INTERNAL" else f"X-{self.n}{payee:02d}",
                                      "bank": "Eastern Bank", "name": f"Payee {payee}", "first_seen": seen},
                        memo=memo, **f)

    def mfs(self, hhmm, amt, a=1):
        return self.add(hhmm, "MFS_CASHOUT", a, amount=amt, agent_id="AG-7", geo="Dhaka", memo="cash")

    def card(self, hhmm, amt, a=1, country="BD", mode="POS"):
        return self.add(hhmm, "CARD_TXN", a, amount=amt, card_id=f"CARD-{self.n}{a}",
                        merchant={"id": "M-5", "category": "GROCERY", "country": country}, entry_mode=mode)

    def bill(self, hhmm, amt, a=1):
        return self.add(hhmm, "BILL_PAY", a, amount=amt, biller_category="ELECTRICITY")

    def sal(self, hhmm, amt, a=1):
        return self.add(hhmm, "SALARY_CREDIT", a, amount=amt, source="Byte Textiles Ltd")

    def rem(self, hhmm, amt, a=1):
        return self.add(hhmm, "REMITTANCE_IN", a, amount=amt, source_country="UAE")

    def login(self, hhmm, a=1, ok=True):
        return self.add(hhmm, "LOGIN", a, device_id=f"D-{self.n}{a}", geo="Dhaka", success=ok)

    def swap(self, hhmm, a=1):
        return self.add(hhmm, "SIM_SWAP", a)

    def verdict(self, hhmm, ref, v):
        return self.add(hhmm, "ANALYST_VERDICT", ref_seq=ref, verdict=v)

    def end(self, hhmm):
        return self.add(hhmm, "SESSION_END")

    def ooo(self, *blocks):
        """blocks: (lo_seq, hi_seq) ranges sent reversed; everything else in order."""
        self.waves = list(blocks)

    def dump(self):
        seqs = [e["seq"] for e in self.ev]; waves, dl, b = [], [], 0
        ooo = {s: i for i, (lo, hi) in enumerate(self.waves or []) for s in range(lo, hi + 1)}
        cur, i = [], 0
        while i < len(seqs):
            s = seqs[i]
            if s in ooo:
                if cur: waves.append({"kind": "seq", "seqs": cur}); cur = []
                blk = [x for x in seqs if ooo.get(x) == ooo[s]]
                order = blk[::-1]
                waves.append({"kind": "ooo", "block": ooo[s], "order": order, "stagger_ms": 40})
                i += len(blk)
            else:
                cur.append(s); i += 1
        if cur: waves.append({"kind": "seq", "seqs": cur})
        for e in self.ev:
            d = {"event": e, "wave": "ooo" if e["seq"] in ooo else "seq"}
            if e["seq"] in ooo: d["block"] = ooo[e["seq"]]
            dl.append(d)
        assert 15 <= len(self.ev) <= 40, (self.n, len(self.ev))
        return {"night": f"G-{self.n:02d}", "title": self.title, "mechanic": self.mech, "path": "main",
                "rules_used": self.rule_keys,
                "format_notes": "Same as Night 0 / tests/nights. No expected bodies: events + delivery waves only. "
                                "deliveries in seq order; waves[] gives SEND order.",
                "open_questions": [], "waves": waves, "saved_reference": None, "saved_if_answered": None,
                "night_taka": None, "deliveries": dl}


def build():
    N = []
    # g01 ledger: credits, debits of every size, exact-zero balance
    n = Night(1, "Ledger basics", "balances after credits/debits on 2 accounts", ["03_in_enum_approve"], [100000, 50000], 5); N.append(n)
    n.sal("22:40", 45000); n.xfer("22:45", 8000, rail="NPSB"); n.rem("22:50", 12500, 2); n.mfs("22:55", 3500, 2)
    n.card("23:00", 2500, 2); n.bill("23:05", 1500, 2); n.xfer("23:10", 30000, rail="BEFTN", payee=2)
    n.login("23:15"); n.sal("23:20", 1); n.xfer("23:25", 100, rail="NPSB", payee=3, seen="2026-11-20")
    for k in range(6): n.xfer(f"23:{30+k}", 1000 * (k + 1), rail=["NPSB", "RTGS", "BEFTN"][k % 3], payee=k + 4)
    n.xfer("23:45", 100000, a=2, payee=9); n.xfer("23:50", 99000 + 2400, a=2, payee=9); n.end("00:10")
    # g02 every money type, rule 01 holds big/non-NPSB
    n = Night(2, "Every money type", "all 4 money-out + 2 credit types under a hold rule", ["01_not_over_group"], [500000, 200000], 3); N.append(n)
    n.sal("22:40", 60000); n.rem("22:45", 20000, 2)
    for i, r in enumerate(["NPSB", "RTGS", "BEFTN", "NPSB"]): n.xfer(f"22:{50+i}", [3000, 3000, 4999, 5000][i], rail=r, payee=i + 1)
    n.mfs("23:00", 7000); n.mfs("23:05", 100, 2); n.card("23:10", 9000, 2, "IN", "ONLINE"); n.card("23:15", 400, 2)
    n.bill("23:20", 2000); n.bill("23:25", 12000, 2); n.rem("23:30", 1, 1); n.sal("23:35", 5000, 2)
    for i in range(6): n.xfer(f"23:{40+i}", 1000, rail="NPSB", payee=10 + i)
    n.login("23:50"); n.end("23:59")
    # g03 INTERNAL
    n = Night(3, "INTERNAL rail", "INTERNAL transfers between own accounts, with and without holds", ["01_not_over_group"], [300000, 100000, 50000], 2); N.append(n)
    for i in range(5): n.xfer(f"22:{40+3*i}", [2000, 4000, 4999, 5000, 20000][i], a=1 + i % 2, rail="INTERNAL")
    n.xfer("23:05", 1000, rail="NPSB"); n.xfer("23:10", 1000, 3, rail="INTERNAL"); n.xfer("23:15", 60000, 3, rail="INTERNAL")
    n.xfer("23:20", 800, 2, rail="INTERNAL", seen="2026-12-01"); n.sal("23:25", 10000, 3)
    n.xfer("23:30", 9000, 3, rail="INTERNAL"); n.xfer("23:35", 250, 2, rail="INTERNAL"); n.mfs("23:40", 500, 2)
    n.xfer("23:45", 300, 1, rail="INTERNAL"); n.xfer("23:50", 700, 1, rail="NPSB"); n.xfer("23:55", 8000, 1, rail="INTERNAL")
    n.xfer("00:05", 4000, 1, rail="INTERNAL"); n.end("00:30")
    # g04 insufficient funds
    n = Night(4, "Insufficient funds", "debits exceeding available balance, exact boundary, credit then retry", ["11_empty_all"], [10000, 5000], 3); N.append(n)
    n.xfer("22:40", 10001); n.xfer("22:45", 10000, payee=2); n.xfer("22:50", 1, payee=2); n.sal("22:55", 700)
    n.xfer("23:00", 700, payee=3); n.mfs("23:05", 5001, 2); n.mfs("23:10", 5000, 2); n.card("23:15", 1, 2)
    n.bill("23:20", 1, 2); n.rem("23:25", 3000, 2); n.bill("23:30", 3001, 2); n.card("23:35", 3000, 2)
    n.xfer("23:40", 99999999, 2, payee=4); n.sal("23:45", 50, 1); n.xfer("23:50", 51, 1, payee=5); n.xfer("23:55", 50, 1, payee=5)
    n.bill("00:05", 1, 1); n.end("00:20")
    # g05-07 hold capacity 1..3 across Dhaka hour boundaries
    for cap, num in ((1, 5), (2, 6), (3, 7)):
        n = Night(num, f"Hold capacity {cap}", "holds per Dhaka hour across 23:59:59/00:00:00 and 22:59:59/23:00:00", ["01_not_over_group"], [2000000], cap); N.append(n)
        for k in range(cap + 2): n.xfer(f"22:{32+5*k}", 6000 + k, rail="RTGS", payee=k + 1)
        n.xfer("22:59:59", 7000, payee=20); n.xfer("23:00:00", 7001, payee=21)
        for k in range(cap + 1): n.xfer(f"23:{10+5*k}", 8000 + k, rail="BEFTN", payee=30 + k)
        n.xfer("23:50", 100, rail="NPSB", payee=40); n.xfer("23:59:59", 9000, payee=41); n.xfer("00:00:00", 9001, payee=42)
        for k in range(cap + 1): n.xfer(f"00:{10+5*k}", 9100 + k, rail="RTGS", payee=50 + k)
        n.sal("00:30", 1000); n.mfs("00:32", 100); n.card("00:34", 100); n.bill("00:36", 100); n.login("00:38")
        for k in range(3): n.xfer(f"00:{40+k}", 300 + k, rail="NPSB", payee=60 + k)
        n.end("01:00")
    # g08 verdict kinds
    n = Night(8, "Verdict kinds", "LEGIT/FRAUD on open hold, repeat on closed, non-hold ref, unknown ref, future ref", ["01_not_over_group"], [800000], 2); N.append(n)
    h1 = n.xfer("22:40", 10000, payee=1); h2 = n.xfer("22:45", 11000, payee=2); h3 = n.xfer("22:50", 12000, payee=3)
    a1 = n.xfer("22:55", 100, rail="NPSB", payee=4); lg = n.login("23:00")
    n.verdict("23:05", h1, "LEGIT"); n.verdict("23:06", h1, "FRAUD"); n.verdict("23:07", h2, "FRAUD"); n.verdict("23:08", h2, "LEGIT")
    n.verdict("23:09", a1, "FRAUD"); n.verdict("23:10", lg, "LEGIT"); n.verdict("23:11", 999, "FRAUD"); n.verdict("23:12", 33, "LEGIT")
    n.verdict("23:13", 1, "LEGIT"); n.xfer("23:20", 13000, payee=5); n.xfer("23:25", 14000, payee=6)
    n.verdict("23:30", h3, "FRAUD"); n.xfer("23:35", 15000, payee=7); n.verdict("23:40", 0 + n.ev[-1]["seq"] + 1, "LEGIT")
    n.xfer("23:45", 200, rail="NPSB", payee=8); n.end("00:10")
    # g09 confirmed_fraud payee
    n = Night(9, "Confirmed fraud payee", "FRAUD verdict on held transfer marks payee; later transfers hit rule", ["12_confirmed_fraud", "01_not_over_group"], [600000, 300000], 4); N.append(n)
    h = n.xfer("22:40", 9000, payee=7, seen="2026-12-09"); n.xfer("22:45", 9500, 2, payee=7, seen="2026-12-09")
    n.verdict("22:50", h, "FRAUD"); n.xfer("22:55", 4000, payee=7, seen="2026-12-09", rail="NPSB")
    n.xfer("23:00", 4000, payee=7, seen="2026-12-01", rail="NPSB"); n.xfer("23:05", 4000, 2, payee=7, seen="2026-12-08", rail="NPSB")
    n.xfer("23:10", 4000, payee=8, seen="2026-12-09", rail="NPSB"); h2 = n.xfer("23:15", 9900, payee=8, seen="2026-12-09")
    n.verdict("23:20", h2, "LEGIT"); n.xfer("23:25", 4000, payee=8, seen="2026-12-09", rail="NPSB")
    n.mfs("23:30", 1000); n.sal("23:35", 2000, 2); n.xfer("23:40", 3000, 2, payee=7, rail="NPSB", seen="2026-12-10")
    n.xfer("23:45", 3000, payee=9, rail="NPSB"); n.verdict("23:50", 2, "FRAUD"); n.xfer("23:55", 100, payee=7, seen="2026-12-09", rail="NPSB"); n.end("00:10")
    # g10 freezes via ATO
    n = Night(10, "Freeze ATO", "SIM swap + new payee transfer => DECLINE+freeze; later money-out FROZEN, credits still land", ["R1_ATO02"], [200000, 200000], 3); N.append(n)
    n.login("22:35"); n.xfer("22:40", 5000, payee=1, seen="2026-11-01"); n.swap("22:45"); n.xfer("22:50", 60000, payee=2)
    n.xfer("22:55", 1000, payee=1, seen="2026-11-01"); n.sal("23:00", 40000); n.mfs("23:05", 100); n.card("23:10", 100); n.bill("23:15", 100)
    n.rem("23:20", 5000); n.swap("23:25", 2); n.xfer("23:30", 100, 2, payee=3); n.xfer("23:35", 2000, 2, payee=3); n.xfer("23:40", 1000, 2, payee=3)
    n.xfer("23:45", 1000, 2, payee=1, seen="2026-11-01"); n.sal("23:50", 3000, 2); n.xfer("23:55", 1000, payee=4); n.end("00:10")
    # g11 freeze card testing
    n = Night(11, "Freeze card testing", "foreign online cards freeze on 4th attempt", ["04_not_in_freeze"], [150000, 150000], 3); N.append(n)
    for i in range(5): n.card(f"22:{40+i}", 500 + i, country="US", mode="ONLINE")
    n.card("22:50", 200, 2, "US", "POS"); n.card("22:51", 200, 2, "BD", "ONLINE"); n.card("22:52", 200, 2, "IN", "ONLINE")
    n.xfer("23:00", 100, 1, payee=1); n.rem("23:05", 1000, 1); n.sal("23:06", 2000, 1); n.bill("23:10", 50, 2)
    for i in range(4): n.card(f"23:{20+i}", 300, 2, "US", "ONLINE")
    n.card("23:30", 300, 2, "US", "ONLINE"); n.mfs("23:40", 10, 1); n.end("00:00")
    # g12 freezes + credits into frozen + insufficient
    n = Night(12, "Frozen accounts", "mule freeze then credits into frozen account, insufficient funds on unfrozen", ["12_confirmed_fraud", "01_not_over_group"], [50000, 30000], 2); N.append(n)
    h = n.xfer("22:40", 6000, payee=1, seen="2026-12-09"); n.verdict("22:45", h, "FRAUD")
    n.xfer("22:50", 1000, payee=1, seen="2026-12-09", rail="NPSB"); n.sal("22:55", 9000); n.rem("23:00", 100)
    n.xfer("23:05", 500, payee=2, rail="NPSB"); n.mfs("23:10", 50); n.card("23:15", 60); n.bill("23:20", 70)
    n.xfer("23:25", 40000, 2, payee=3, rail="NPSB"); n.xfer("23:30", 100000, 2, payee=3); n.sal("23:35", 4000, 2)
    n.xfer("23:40", 2000, 2, payee=1, seen="2026-12-10", rail="NPSB"); n.xfer("23:45", 1000, 2, payee=1, seen="2026-12-10", rail="NPSB")
    n.bill("23:50", 1, 2); n.sal("23:55", 1); n.end("00:10")
    # g13 holds + rules update mid-night
    n = Night(13, "Rules update with holds", "holds then RULES_UPDATE changing rule set, hold capacity unaffected", ["01_not_over_group"], [900000], 2); N.append(n)
    h = n.xfer("22:40", 7000, payee=1); n.xfer("22:45", 7100, payee=2); n.xfer("22:50", 7200, payee=3)
    n.add("22:55", "RULES_UPDATE", rules=n.ruleset("R-2", ["11_empty_all"])); n.xfer("23:00", 7300, payee=4); n.verdict("23:05", h, "LEGIT")
    n.add("23:10", "RULES_UPDATE", rules=n.ruleset("R-3", ["01_not_over_group", "03_in_enum_approve"]))
    n.xfer("23:15", 7400, payee=5); n.xfer("23:20", 7500, payee=6); n.xfer("23:25", 100, rail="NPSB", payee=7)
    n.card("23:30", 8000); n.bill("23:35", 9000); n.sal("23:40", 500); n.xfer("23:59:59", 6000, payee=8); n.xfer("00:00:00", 6001, payee=9); n.end("00:30")
    # g14 mixed + out-of-order blocks
    n = Night(14, "Mixed with out-of-order", "everything together, two ooo blocks", ["01_not_over_group", "R1_ATO02"], [400000, 120000], 2); N.append(n)
    n.sal("22:40", 5000); n.xfer("22:45", 9000, payee=1); n.login("22:50"); n.swap("22:55", 2); n.xfer("23:00", 30000, 2, payee=2)
    n.mfs("23:05", 100, 2); n.xfer("23:10", 9100, payee=3); n.verdict("23:15", 2, "FRAUD"); n.xfer("23:20", 100, rail="NPSB", payee=4)
    n.rem("23:25", 700, 2); n.card("23:30", 400, 1); n.bill("23:35", 300, 1); n.xfer("23:40", 9200, payee=5); n.xfer("23:59:59", 9300, payee=6)
    n.xfer("00:00:00", 9400, payee=7); n.sal("00:10", 100); n.end("00:20")
    n.ooo((5, 7), (12, 15))
    return N


def main():
    os.makedirs(OUT, exist_ok=True)
    side = {}
    for n in build():
        d = n.dump()
        json.dump(d, open(os.path.join(OUT, f"g{n.n:02d}.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        for dl in d["deliveries"]:
            e = dl["event"]
            r = e.get("config", {}).get("rules") or e.get("rules")
            for ru in (r or {}).get("rules", []):
                k = next(k for k, v in TXT.items() if v["text"] == ru["text"])
                side[ru["text"]] = CACHE[TXT[k]["sha256"]]
    p = os.path.join(OUT, "rule_sidecar_g01_14.json")
    cur = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    cur.update(side)
    json.dump(cur, open(p, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("ok", len(cur), "rule texts")


if __name__ == "__main__":
    main()
