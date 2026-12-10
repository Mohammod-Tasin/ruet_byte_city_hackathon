"""English rule text -> validated condition tree, via an LLM (httpx, no SDKs)."""
import asyncio
import copy
import hashlib
import json
import logging
import os
import re
import tempfile
import time
from pathlib import Path

import httpx

from .models import CompiledRule, CompiledRuleset

log = logging.getLogger("nightwatch.compiler")


class CompileError(Exception):
    pass


class CompileUnavailable(CompileError):
    """The LLM could not be reached / quota / timeout: not the rule's fault, worth retrying later."""


DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
REASONS = {"ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
           "DORMANT_REACTIVATION", "NONE"}
OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}
MAX_DEPTH = 5
ATTEMPT_TIMEOUT_S = 5.5
TOTAL_BUDGET_S = 4.5
MIN_RETRY_S = 1.0  # retry only if at least this much budget remains

DEFAULT_MODELS = {"anthropic": "claude-haiku-5-5", "openai": "gpt-4.1-mini",
                  "gemini": "gemini-2.0-flash", "meta": "muse-spark-1.3",
                  "mistral": "mistral-small-2603"}
CEREBRAS_URL = "https://api.cerebras.ai/v1"
CEREBRAS_MODEL = "qwen-3.8-27b"
# OpenAI-compatible chat/completions providers -> base URL (Meta: https://dev.meta.ai/docs/protocols/chat-completions)
OPENAI_COMPAT = {"openai": "https://api.openai.com/v1", "meta": "https://api.meta.ai/v1",
                 "mistral": "https://api.mistral.ai/v1"}

# ---------------------------------------------------------------- validation


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _cond(c, depth=0):
    if not isinstance(c, dict):
        raise ValueError("condition must be an object")
    keys = set(c)
    if keys == {"fact", "op", "value"} or keys == {"fact", "op"}:
        fact, op, val = c["fact"], c["op"], c.get("value")
        if not isinstance(fact, str) or not fact:
            raise ValueError("fact must be a non-empty string")
        if op not in OPS:
            raise ValueError(f"bad op {op!r}")
        if op == "is_missing":
            val = None  # RL §1.4: value ignored
        elif isinstance(val, dict):
            raise ValueError(f"{op} value must be a scalar or list")
        # any other JSON type is kept: rules.py evaluates type mismatches to false (RL §1.4)
        if isinstance(val, list):
            val = list(val)
        return {"fact": fact, "op": op, "value": val}
    if len(keys) == 1:
        (k,) = keys
        if k in ("all", "any"):
            if depth + 1 > MAX_DEPTH:
                raise ValueError("nesting too deep")
            if not isinstance(c[k], list):  # empty list is valid (RL §1.3)
                raise ValueError(f"{k} needs a list")
            return {k: [_cond(x, depth + 1) for x in c[k]]}
        if k == "not":
            if depth + 1 > MAX_DEPTH:
                raise ValueError("nesting too deep")
            return {"not": _cond(c["not"], depth + 1)}
    raise ValueError(f"invalid condition keys {sorted(keys)}")


def validate_compiled(obj) -> dict:
    """Validate and normalize an LLM rule body. Raises ValueError."""
    if not isinstance(obj, dict) or set(obj) != {"when", "then", "stop"}:
        raise ValueError("top-level keys must be exactly when, then, stop")
    then = obj["then"]
    if not isinstance(then, dict) or not {"decision", "reason"} <= set(then) \
            or set(then) - {"decision", "reason", "freeze"}:
        raise ValueError("then keys must be decision, reason, freeze")
    if then["decision"] not in DECISIONS:
        raise ValueError("bad decision")
    if then["reason"] not in REASONS:
        raise ValueError("bad reason")
    freeze = then.get("freeze", False)
    if not isinstance(freeze, bool):
        raise ValueError("freeze must be bool")
    if freeze and then["decision"] != "DECLINE":
        freeze = False  # freeze is meaningful only with DECLINE (RL §1.3): coerce, don't reject the ruleset
    if not isinstance(obj["stop"], bool):
        raise ValueError("stop must be bool")
    return {"when": _cond(obj["when"]),
            "then": {"decision": then["decision"], "reason": then["reason"], "freeze": freeze},
            "stop": obj["stop"]}


def _parse(text: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I).strip()
    return validate_compiled(json.loads(t))


# ---------------------------------------------------------------- cache

_mem: dict = {}
_cache_loaded = False


def _cache_path() -> str:
    return os.environ.get("COMPILE_CACHE_PATH", "/app/data/compile_cache.json")


def _load_cache():
    global _cache_loaded
    if _cache_loaded:
        return
    _cache_loaded = True
    try:
        with open(_cache_path(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            for k, v in d.items():
                try:
                    _mem.setdefault(k, validate_compiled(v))
                except ValueError:
                    pass
    except Exception:
        pass


def _save_cache():
    try:
        p = _cache_path()
        d = os.path.dirname(p) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(_mem, f)
        os.replace(tmp, p)
    except Exception:
        pass


# ---------------------------------------------------------------- LLM call

_client = None
_client_loop = None
_prompt = None


def _system_prompt() -> str:
    global _prompt
    if _prompt is None:
        try:
            _prompt = Path(__file__).with_name("compiler_prompt.md").read_text(encoding="utf-8")
        except OSError as e:
            raise CompileError(f"compiler prompt unavailable: {type(e).__name__}")
    return _prompt


def _csv(*names):
    for n in names:
        v = [x.strip() for x in os.environ.get(n, "").split(",") if x.strip()]
        if v:
            return list(dict.fromkeys(v))
    return []


def _config():
    """-> [(provider, key, model, key_index)] in preference order: best model first, every key per model,
    then the optional LLM_FALLBACK_* pair (so it is used only when every primary pair is exhausted)."""
    prov = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if prov not in DEFAULT_MODELS:
        raise CompileUnavailable(f"unknown or unset LLM_PROVIDER {prov!r}")
    keys = _csv("LLM_KEYS", "LLM_API_KEY")
    if not keys:
        raise CompileUnavailable("LLM_KEYS / LLM_API_KEY not set")
    models = _csv("LLM_MODELS", "LLM_MODEL") or [DEFAULT_MODELS[prov]]
    pairs = [(prov, k, m, i) for m in models for i, k in enumerate(keys)]
    spec = os.environ.get("LLM_FALLBACKS", "").strip()
    if not spec and os.environ.get("CEREBRAS_KEY", "").strip():  # default order: Gemini pairs -> Cerebras
        spec = "oai|%s|%s|CEREBRAS_KEY" % (CEREBRAS_URL, os.environ.get("CEREBRAS_MODEL", "").strip() or CEREBRAS_MODEL)
    for item in spec.split(","):
        # "provider|model|KEY_ENV" or generic OpenAI-compatible "oai|<base_url>|<model>|KEY_ENV", tried in listed order
        parts = [x.strip() for x in item.split("|")]
        if parts and parts[0].lower() == "oai" and len(parts) == 4 and parts[1].startswith("http"):
            fkey = os.environ.get(parts[3], "").strip()
            if fkey and parts[2]:
                pairs.append(("oai@" + parts[1].rstrip("/"), fkey, parts[2], 0))
            continue
        if len(parts) != 3 or not parts[0]:
            continue
        fprov, fmodel, keyenv = parts[0].lower(), parts[1], parts[2]
        fkey = os.environ.get(keyenv, "").strip()
        if fprov not in DEFAULT_MODELS:
            log.warning("ignoring unknown fallback provider %r", fprov)
        elif fkey:
            pairs.append((fprov, fkey, fmodel or DEFAULT_MODELS[fprov], 0))
    return pairs


def _http() -> httpx.AsyncClient:
    global _client, _client_loop
    loop = asyncio.get_running_loop()
    if _client is None or _client_loop is not loop:  # a client is bound to its event loop
        _client, _client_loop = httpx.AsyncClient(timeout=ATTEMPT_TIMEOUT_S), loop
    return _client


async def _call_llm(text: str, prov: str, key: str, model: str) -> str:
    """Return raw model text for the rule text from one (key, model)."""
    system = _system_prompt()
    user = f"Rule text:\n{text}"
    c = _http()
    if prov == "anthropic":
        r = await c.post("https://api.anthropic.com/v1/messages",
                         headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                         json={"model": model, "max_tokens": 1024, "temperature": 0,
                               "system": system,
                               "messages": [{"role": "user", "content": user},
                                            {"role": "assistant", "content": "{"}]})
        r.raise_for_status()
        return "{" + "".join(b.get("text", "") for b in r.json()["content"])
    if prov.startswith("oai@"):  # generic OpenAI-compatible endpoint: base URL is carried in the provider string
        body = {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"
        r = await c.post(f"{prov[4:]}/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body)
        r.raise_for_status()
        c0 = r.json()["choices"][0]["message"]["content"]
        return c0 if isinstance(c0, str) else ""
    if prov in OPENAI_COMPAT:
        body = {"model": model, "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": user}]}
        if prov == "meta":  # json_object undocumented (prompt + _parse handle JSON); Muse is tuned at default temperature
            body["reasoning_effort"] = "minimal"  # "none" is a 400; keep latency low
        else:
            body.update(temperature=0, response_format={"type": "json_object"})
        r = await c.post(f"{OPENAI_COMPAT[prov]}/chat/completions",
                         headers={"Authorization": f"Bearer {key}"}, json=body)
        r.raise_for_status()
        c0 = r.json()["choices"][0]["message"]["content"]
        if isinstance(c0, list):  # Mistral reasoning models may return typed chunks
            c0 = "".join(b.get("text", "") for b in c0 if isinstance(b, dict) and b.get("type") == "text")
        return c0
    r = await c.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                     headers={"x-goog-api-key": key},
                     json={"systemInstruction": {"parts": [{"text": system}]},
                           "contents": [{"role": "user", "parts": [{"text": user}]}],
                           "generationConfig": {"temperature": 0,
                                                "responseMimeType": "application/json",
                                                "thinkingConfig": {"thinkingBudget": 0}}})
    r.raise_for_status()
    return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])


_exhausted: dict = {}  # (key, model) -> monotonic time until which the pair is skipped
EXHAUSTED_FOR_S = 60.0
FAILOVER_STATUS = {401, 402, 403, 404, 429, 500, 502, 503, 504}


async def compile_text(text: str, _deadline: float | None = None) -> dict:
    """English rule text -> validated normalized body. Cached; fails over across (key, model) pairs."""
    _load_cache()
    h = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if h in _mem:
        return copy.deepcopy(_mem[h])
    pairs = _config()  # fail fast, before any network
    _system_prompt()
    deadline = _deadline if _deadline is not None else time.monotonic() + TOTAL_BUDGET_S
    last, fails, tried, invalid = "no attempt", {}, 0, 0
    while True:
        now = time.monotonic()
        remaining = deadline - now
        if remaining < (MIN_RETRY_S if tried else 0.1):
            break
        pair = next(((pv, k, m, i) for pv, k, m, i in pairs
                     if _exhausted.get((k, m), 0) <= now and fails.get((k, m), 0) < 2), None)
        if pair is None:
            last = last if tried else "all (key, model) pairs exhausted"
            break
        prov, key, model, idx = pair
        tried += 1
        t0 = time.monotonic()
        try:
            raw = await asyncio.wait_for(_call_llm(text, prov, key, model),
                                         min(ATTEMPT_TIMEOUT_S, max(remaining, 0.1)))
            body = _parse(raw)
        except CompileError:
            raise
        except asyncio.TimeoutError:
            last = f"timeout ({model})"
            fails[(key, model)] = fails.get((key, model), 0) + 1
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            last = f"HTTP {code} ({model}, key#{idx})"
            if code in FAILOVER_STATUS:  # quota / overload / bad key: skip this pair for a while, go on now
                _exhausted[(key, model)] = time.monotonic() + EXHAUSTED_FOR_S
            else:
                fails[(key, model)] = fails.get((key, model), 0) + 1
        except httpx.HTTPError as e:
            last = f"http error {type(e).__name__} ({model})"
            fails[(key, model)] = fails.get((key, model), 0) + 1
        except (ValueError, KeyError, IndexError, TypeError) as e:
            last = f"invalid output: {e}"
            fails[(key, model)] = fails.get((key, model), 0) + 1
            invalid += 1
            if invalid >= 2:  # the text really does not compile (RL: invalid output twice)
                raise CompileError(f"rule compile failed: {last}")
        else:
            log.info("compiled rule via %s/%s key#%d in %.2fs (try %d)", prov, model, idx,
                     time.monotonic() - t0, tried)
            _mem[h] = body
            _save_cache()
            return copy.deepcopy(body)
        log.warning("compile try %d failed after %.2fs: %s", tried, time.monotonic() - t0, last)
    raise CompileUnavailable(f"rule compile failed: {last}")


# ---------------------------------------------------------------- ruleset


def _check_decision(d, what):
    if not isinstance(d, dict) or d.get("decision") not in DECISIONS or d.get("reason") not in REASONS:
        raise CompileError(f"invalid {what}")
    return {"decision": d["decision"], "reason": d["reason"]}


def _prepare(ruleset):
    """Validate structure + default; -> (default, enabled rule dicts). Raises plain CompileError."""
    if not isinstance(ruleset, dict) or not isinstance(ruleset.get("rules"), list):
        raise CompileError("ruleset must be an object with a rules list")
    default = _check_decision(ruleset.get("default"), "default")
    metas = []
    for r in ruleset["rules"]:
        if not (isinstance(r, dict) and isinstance(r.get("id"), str) and _int(r.get("priority"))
                and isinstance(r.get("text"), str)):
            raise CompileError("rule needs id, integer priority, text")
        if r.get("enabled") is True:
            metas.append(r)
    return default, metas


def _pend(r):
    return {"id": r["id"], "priority": r["priority"], "enabled": True, "text": r["text"]}


def pending_ruleset(ruleset: dict) -> CompiledRuleset:
    """All enabled rules pending (LLM unavailable / timed out); resolve_pending fills them in later."""
    default, metas = _prepare(ruleset)
    return CompiledRuleset(version=str(ruleset.get("version", "")), default=default, rules=[],
                           pending=[_pend(r) for r in metas])


async def compile_ruleset(ruleset: dict) -> CompiledRuleset:
    """[Tasin] English ruleset -> CompiledRuleset. Raises CompileError."""
    start = time.monotonic()
    default, metas = _prepare(ruleset)
    _load_cache()
    deadline = start + TOTAL_BUDGET_S
    results = await asyncio.gather(*(compile_text(r["text"], deadline) for r in metas), return_exceptions=True)
    rules, pending = [], []
    for r, b in zip(metas, results):
        if isinstance(b, CompileUnavailable):  # quota / network / timeout: keep the rule as pending
            pending.append(_pend(r))
        elif isinstance(b, CompileError):
            raise b
        elif isinstance(b, BaseException):  # defensive: never leak anything but the type
            raise CompileError(f"compile failed: {type(b).__name__}")
        else:
            rules.append(CompiledRule(id=r["id"], priority=r["priority"], enabled=True,
                                      when=b["when"], then=b["then"], stop=b["stop"]))
    rules.sort(key=lambda x: (x.priority, x.id))
    log.info("compiled %d rules in %.2fs", len(rules), time.monotonic() - start)
    if pending:
        log.warning("%d rule(s) pending (LLM unavailable): %s", len(pending), [p["id"] for p in pending])
    return CompiledRuleset(version=str(ruleset.get("version", "")), default=default, rules=rules, pending=pending)


PENDING_BUDGET_S = 1.0
RETRY_COOLDOWN_S = 20.0


def _cached(text: str):
    _load_cache()
    b = _mem.get(hashlib.sha256(text.encode("utf-8")).hexdigest())
    return copy.deepcopy(b) if b is not None else None


def _adopt(rs, todo, bodies):
    for p, b in zip(todo, bodies):
        if isinstance(b, dict):
            rs.rules.append(CompiledRule(id=p["id"], priority=p["priority"], enabled=True,
                                         when=b["when"], then=b["then"], stop=b["stop"]))
            rs.pending.remove(p)
    rs.rules.sort(key=lambda x: (x.priority, x.id))


async def resolve_pending(rs: CompiledRuleset, budget: float = PENDING_BUDGET_S) -> None:
    """Cached pending rules resolve instantly; the LLM is tried at most once per RETRY_COOLDOWN_S, within `budget`.
    The rest stay pending. Never raises."""
    if rs is None or not rs.pending:
        return
    try:
        todo = list(rs.pending)
        _adopt(rs, todo, [_cached(p["text"]) for p in todo])
        if not rs.pending or time.monotonic() < rs.next_retry:
            return
        deadline = time.monotonic() + budget
        todo = list(rs.pending)
        results = await asyncio.wait_for(
            asyncio.gather(*(compile_text(p["text"], deadline) for p in todo), return_exceptions=True), budget + 0.5)
        _adopt(rs, todo, results)
        if rs.pending:
            rs.next_retry = time.monotonic() + RETRY_COOLDOWN_S
    except asyncio.TimeoutError:
        rs.next_retry = time.monotonic() + RETRY_COOLDOWN_S
    except Exception:
        log.exception("resolve_pending failed")
