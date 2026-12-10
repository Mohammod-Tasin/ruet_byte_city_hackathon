"""Fill expected bodies for tests/oracle/nights/*.json with the independent oracle, then diff the app.

  python tests/oracle/run_oracle.py            # fill -> tests/oracle/expected/, replay in-process, report
  python tests/oracle/run_oracle.py --fill-only
"""
import asyncio, glob, json, os, sys, hashlib, copy
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from tests.oracle import seq as OSEQ, bank as OBANK, facts as OFACTS
import replay_inprocess as R

NIGHTS = ROOT / "tests/oracle/nights"; OUT = ROOT / "tests/oracle/expected"
# text -> compiled rule body {when,then,stop}; sidecars + the shared caches
_C = {}
for f in glob.glob(str(NIGHTS / "rule_sidecar*.json")):
    _C.update(json.load(open(f, encoding="utf-8")))


class _F:  # facts shim: oracle bank wants None for missing
    @staticmethod
    def get(n, e, h, s):
        v = OFACTS.get(n, e, h, s)
        return None if v is OFACTS.MISSING else v
OBANK._facts = _F


def compile_rules(rules):
    out = []
    for r in rules["rules"]:
        c = _C.get(r.get("text"))
        if c is None:
            return None
        out.append({"id": r["id"], "priority": r["priority"], "enabled": r["enabled"], **copy.deepcopy(c)})
    out.sort(key=lambda r: (r["priority"], r["id"]))
    return {"version": rules.get("version"), "default": rules["default"], "rules": out}


class Bank:
    @staticmethod
    def process(st, e):
        t = e["type"]
        if t in ("SESSION_START", "RULES_UPDATE"):
            rules = e["config"]["rules"] if t == "SESSION_START" else e["rules"]
            if t == "SESSION_START":
                st["balances"] = {a["account_id"]: a["balance"] for a in e["config"]["accounts"]}
                st["hold_capacity_per_hour"] = e["config"]["hold_capacity_per_hour"]
                st["default"] = rules["default"]
            rs = compile_rules(rules)
            if rs is None:
                if t == "SESSION_START": st["ruleset"] = None
                return 422, {"error": "COMPILATION_FAILED"}
            st["ruleset"] = rs
            return 200, dict(OBANK.ACK)
        return OBANK.process(st, e)


def timeline(night):
    """t_ms per delivery index, following replay_inprocess.build_schedule batches."""
    ids = {id(d): i for i, d in enumerate(night["deliveries"])}
    t, out = 0, {}
    for b in R.build_schedule(night):
        last = t
        for j, d in enumerate(b):
            if d.get("wave") == "late": t += d.get("send_after_ms") or 2000
            if d.get("wave") == "dup": t += d.get("send_after_ms") or 0
            if id(d) in ids: out[ids[id(d)]] = t + j * 40
            last = max(last, t + j * 40)
        t = last + 100
    return out


def fill(path):
    night = json.load(open(path, encoding="utf-8")); ds = night["deliveries"]
    tl = timeline(night)
    res = OSEQ.run_night([{"t_ms": tl.get(i, 100 * i), "event": d["event"]} for i, d in enumerate(ds)], Bank)
    for d, (s, b) in zip(ds, res):
        d["status"], d["body"] = s, b
    OUT.mkdir(exist_ok=True)
    p = OUT / Path(path).name
    json.dump(night, open(p, "w", encoding="utf-8"), indent=1)
    return p


def split_sessions(p):
    night = json.load(open(p, encoding="utf-8")); groups = {}; cur = None
    for d in night["deliveries"]:
        ev = d.get("event")
        if isinstance(ev, dict) and isinstance(ev.get("session_id"), str): cur = ev["session_id"]
        groups.setdefault(cur, []).append(d)
    if len(groups) <= 1: return [p]
    out = []
    for sid, ds in groups.items():
        n = dict(night, deliveries=ds,
                 waves=[w for w in night.get("waves", []) if w.get("session") in (None, sid)])
        sp = OUT / "split" / f"{Path(p).stem}.{sid}.json"; sp.parent.mkdir(exist_ok=True)
        json.dump(n, open(sp, "w", encoding="utf-8")); out.append(sp)
    return out


async def main():
    paths = [fill(p) for p in sorted(glob.glob(str(NIGHTS / "*.json"))) if "sidecar" not in p]
    print("filled", len(paths))
    if "--fill-only" in sys.argv: return
    R._ensure_compile_env(); R._seed_compile_cache()
    tr = R.InProcessTransport(); tot = bad = 0
    for p in paths:
        rs = []
        for sp in split_sessions(p):  # replay_inprocess.build_schedule keys ooo blocks by block only -> replay per session
            rs += await R.replay_night(sp, tr, "or", verbose=False)
        fails = [r for r in rs if not r.passed]
        tot += len(rs); bad += len(fails)
        print(f"{p.name}: {len(rs)-len(fails)}/{len(rs)}")
        for r in fails:
            print("   FAIL seq", r.seq, r.etype, r.wave, "|", "; ".join(r.diffs)[:300])
    print(f"TOTAL {tot-bad}/{tot} agree")

if __name__ == "__main__":
    asyncio.run(main())
