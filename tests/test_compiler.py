import asyncio
import copy
import json
import os

import pytest

from app.compiler import CompileError, compile_ruleset, compile_text, validate_compiled

needs_key = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_LLM") != "1" or not (os.environ.get("LLM_API_KEY") or os.environ.get("LLM_KEYS")),
    reason="live LLM tests run only with RUN_LIVE_LLM=1 and a key")


def L(fact, op, value=None):
    d = {"fact": fact, "op": op}
    if op != "is_missing":
        d["value"] = value
    return d


def out(decision, reason, freeze, stop):
    return {"decision": decision, "reason": reason, "freeze": freeze}, stop


def case(when, decision, reason, freeze, stop):
    return {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze}, "stop": stop}


def norm(x):
    """Drop 'value' of is_missing leaves (ignored by the engine); keep everything else."""
    if isinstance(x, dict):
        if x.get("op") == "is_missing":
            return {"fact": x["fact"], "op": "is_missing"}
        return {k: norm(v) for k, v in x.items()}
    if isinstance(x, list):
        return [norm(i) for i in x]
    return x


def canon(x):
    # json.dumps keeps 1 vs true distinct, list order preserved
    return json.dumps(norm(x), sort_keys=True, ensure_ascii=False)


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPILE_CACHE_PATH", str(tmp_path / "cache.json"))


# ---------------------------------------------------------------- Night 0
SIM_NEW = [
    L("f.mins_since_sim_swap", "lte", 60),
    L("counterparty.is_new", "eq", True),
    {"any": [L("event.amount", "gte", 50000), L("f.out_count_10m", "gte", 1)]},
]
ATO02 = case({"all": SIM_NEW}, "DECLINE", "ACCOUNT_TAKEOVER", True, True)
ATO03 = case(
    {"all": [L("f.failed_logins_45m", "gte", 2), L("f.mins_since_sim_swap", "lte", 60)]},
    "HOLD", "ACCOUNT_TAKEOVER", False, False)

NIGHT0 = [
    ("R1_ATO02", "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules.", ATO02),
    ("R2_ATO02", "Decline it as an account takeover and freeze the account when three things come together: the customer's latest SIM swap was 60 minutes ago or less, it's a transfer to a payee this customer has never paid before, and either the amount is at least 50000 Taka or this account already made at least 1 outgoing payment (a transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before this one. Once that matches, don't check any further rules.", ATO02),
    ("R2_ATO03", "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.", ATO03),
]

OUTPAY = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"

CASES = [
    ("01_not_over_group",
     'Hold it for the analysts as mule activity and keep checking the rest when it is not the case that both the amount is less than 5000 Taka and the transfer was sent by NPSB.',
     case({"not": {"all": [L("event.amount", "lt", 5000), L("event.rail", "eq", "NPSB")]}}, "HOLD", "MULE_ACTIVITY", False, False)),
    ("02_is_missing",
     'If the memo is missing or null and the amount is more than 20000 Taka, decline it as a social engineering scam, and don\'t check any further rules.',
     case({"all": [L("event.memo", "is_missing"), L("event.amount", "gt", 20000)]}, "DECLINE", "SOCIAL_ENGINEERING_SCAM", False, True)),
    ("03_in_enum_approve",
     'Approve it with no fraud reason, and keep checking the rest, when both the customer\'s segment is one of these: student, elderly, and the amount is no more than 500 Taka.',
     case({"all": [L("event.customer.segment", "in", ["STUDENT", "ELDERLY"]), L("event.amount", "lte", 500)]}, "APPROVE", "NONE", False, False)),
    ("04_not_in_freeze",
     'Decline it as card testing and freeze the account, and don\'t check any further rules, when all of these hold: the merchant\'s country is none of these: "BD", "IN"; the card was used online; and the card has already had 3 or more card payments in the 5 minutes before this one.',
     case({"all": [L("event.merchant.country", "not_in", ["BD", "IN"]), L("event.entry_mode", "eq", "ONLINE"), L("f.card_cnt_5m", "gte", 3)]}, "DECLINE", "CARD_TESTING", True, True)),
    ("05_contains_any_bangla",
     'Hold it as a social engineering scam and keep checking the rest if the memo contains any of these, ignoring case: "বিকাশ", "Cash".',
     case(L("event.memo", "contains_any", ["বিকাশ", "Cash"]), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False)),
    ("06_number_1_and_string_7000",
     'Decline it as mule activity, and keep checking the rest, if both whether the payee is new equals the number 1 and the memo is equal to the string "7000".',
     case({"all": [L("counterparty.is_new", "eq", 1), L("event.memo", "eq", "7000")]}, "DECLINE", "MULE_ACTIVITY", False, False)),
    ("07_undefined_concept",
     'Hold it as an account takeover and keep checking the rest when the customer\'s risk score is 80 or more.',
     case(L("undefined.risk_score", "gte", 80), "HOLD", "ACCOUNT_TAKEOVER", False, False)),
    ("08_nested_either_both",
     'Decline it as an account takeover and freeze the account, and don\'t check any further rules, when either both the customer failed to log in 3 or more times in the 30 minutes before this event and the account balance is less than 1000 Taka, or the total amount of ' + OUTPAY + ' from the same account in the 60 minutes before this one is more than 200000 Taka.',
     case({"any": [{"all": [L("f.failed_logins_30m", "gte", 3), L("account.balance", "lt", 1000)]}, L("f.out_sum_60m", "gt", 200000)]}, "DECLINE", "ACCOUNT_TAKEOVER", True, True)),
    ("09_hold_lte_geo",
     'Hold it for the analysts as a dormant reactivation and keep checking the rest if all of these: the hour in Dhaka is 5 or less; whether the event\'s place is exactly the customer\'s home place equals false; and the number of ' + OUTPAY + ' from the same account in the 15 minutes before this one is no more than 2.',
     case({"all": [L("txn.hour", "lte", 5), L("txn.geo_is_home", "eq", False), L("f.out_count_15m", "lte", 2)]}, "HOLD", "DORMANT_REACTIVATION", False, False)),
    ("10_empty_in",
     'Decline it as mule activity, and keep checking the rest, if the transfer rail is one of an empty list of values, which is never true.',
     case(L("event.rail", "in", []), "DECLINE", "MULE_ACTIVITY", False, False)),
    ("11_empty_all",
     'When all of an empty list of conditions are met, which is always true, approve it with no fraud reason and don\'t check any further rules.',
     case({"all": []}, "APPROVE", "NONE", False, True)),
    ("12_confirmed_fraud",
     'Decline it as mule activity and freeze the account, and don\'t check any further rules, if both the payee has been confirmed by the analysts as a fraudster equals true and the customer first paid this payee 3 days ago or less.',
     case({"all": [L("counterparty.confirmed_fraud", "eq", True), L("counterparty.first_seen_days", "lte", 3)]}, "DECLINE", "MULE_ACTIVITY", True, True)),
]


from compiler_cases_extra import EXTRA  # noqa: E402


def _run(text):
    return asyncio.run(compile_text(text))


@needs_key
@pytest.mark.parametrize("text,expected", [pytest.param(t, e, id=i) for i, t, e in NIGHT0])
def test_night0(text, expected):
    assert canon(_run(text)) == canon(expected)


@needs_key
@pytest.mark.parametrize("text,expected", [pytest.param(t, e, id=i) for i, t, e in CASES + EXTRA])
def test_case(text, expected):
    assert canon(_run(text)) == canon(expected)


@pytest.mark.parametrize("cid,text,expected", [pytest.param(i, t, e, id=i) for i, t, e in EXTRA])
def test_extra_expected_bodies_are_valid(cid, text, expected):
    assert canon(validate_compiled(expected)) == canon(expected)
    assert len({i for i, _, _ in EXTRA}) == len(EXTRA) == 15


# ---------------------------------------------------------------- offline
VALID = {"when": L("event.amount", "gte", 5), "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": True}, "stop": True}


def bad(**kw):
    d = copy.deepcopy(VALID)
    d.update(kw)
    return d


def test_validate_ok():
    assert validate_compiled(copy.deepcopy(VALID)) == VALID


def test_validate_freeze_default_false():
    b = copy.deepcopy(VALID)
    del b["then"]["freeze"]
    assert validate_compiled(b)["then"]["freeze"] is False


@pytest.mark.parametrize("body", [
    bad(extra=1),
    bad(when={"fact": "a", "op": "gte", "value": 1, "junk": 2}),
    bad(when={"fact": "a", "op": "between", "value": 1}),
    bad(then={"decision": "DECLINE", "reason": "FRAUDY", "freeze": False}),
    bad(when=L("a", "eq", {"x": 1})),
    bad(when={"all": [{"all": [{"all": [{"all": [{"all": [{"all": [L("a", "eq", 1)]}]}]}]}]}]}),
], ids=["extra_key", "leaf_extra_key", "bad_op", "bad_reason", "dict_eq", "nest_gt5"])
def test_validate_rejects(body):
    with pytest.raises(ValueError):  # validate_compiled raises ValueError
        validate_compiled(body)


def test_mismatched_value_types_compile_but_never_match():
    from app.models import CompiledRule, CompiledRuleset
    from app.rules import evaluate
    for v in ("7000", True, None, [1, 2]):
        b = validate_compiled(bad(when=L("a", "gt", v)))
        rs = CompiledRuleset("v", {"decision": "APPROVE", "reason": "NONE"},
                             [CompiledRule("A", 1, True, b["when"], b["then"], False)])
        assert evaluate(rs, lambda n: 9000)["decision"] == "APPROVE"


RS = {"version": "R-x", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []}


def test_no_key_pends(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_KEYS", raising=False)
    rs = dict(RS, rules=[{"id": "A", "priority": 1, "enabled": True, "text": "x"}])
    out = asyncio.run(compile_ruleset(rs))  # no key = LLM unavailable: pending, never 422
    assert out.rules == [] and [p["id"] for p in out.pending] == ["A"]


@pytest.mark.parametrize("rules", [[], [{"id": "A", "priority": 1, "enabled": False, "text": "x"}]], ids=["empty", "all_disabled"])
def test_empty_ruleset_no_network(monkeypatch, rules):
    monkeypatch.setenv("LLM_API_KEY", "fake-key")
    r = asyncio.run(compile_ruleset(dict(RS, rules=rules)))
    assert r.version == "R-x" and r.default == RS["default"] and r.rules == []


# ---- offline: multi-key / multi-model failover (no network) ----

_OK = ('{"when":{"fact":"event.amount","op":"gte","value":5},'
       '"then":{"decision":"HOLD","reason":"NONE","freeze":false},"stop":false}')


def _failover_env(monkeypatch, tmp_path, calls, bad):
    import httpx
    from app import compiler
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_KEYS", "k1,k2")
    monkeypatch.setenv("LLM_MODELS", "m1,m2")
    for v in ("LLM_FALLBACK_PROVIDER", "LLM_FALLBACK_KEY", "LLM_FALLBACK_MODEL", "LLM_FALLBACKS", "MISTRAL_KEY", "MISTRAL_MODEL", "CEREBRAS_KEY", "CEREBRAS_MODEL"):
        monkeypatch.delenv(v, raising=False)  # .env may define a fallback pair
    monkeypatch.setenv("COMPILE_CACHE_PATH", str(tmp_path / "c.json"))
    monkeypatch.setattr(compiler, "_mem", {})
    monkeypatch.setattr(compiler, "_cache_loaded", False)
    monkeypatch.setattr(compiler, "_exhausted", {})
    monkeypatch.setattr(compiler, "_system_prompt", lambda: "p")

    async def fake(text, prov, key, model):
        calls.append((key, model))
        if (key, model) in bad:
            raise httpx.HTTPStatusError("x", request=httpx.Request("POST", "http://x"),
                                        response=httpx.Response(429))
        return _OK
    monkeypatch.setattr(compiler, "_call_llm", fake)
    return compiler


def test_failover_skips_exhausted_pairs(monkeypatch, tmp_path):
    calls = []
    c = _failover_env(monkeypatch, tmp_path, calls, bad={("k1", "m1"), ("k2", "m1")})
    assert asyncio.run(c.compile_text("text one"))["then"]["decision"] == "HOLD"
    assert calls == [("k1", "m1"), ("k2", "m1"), ("k1", "m2")]  # best model, every key, then next model
    calls.clear()
    asyncio.run(c.compile_text("text two"))
    assert calls == [("k1", "m2")]  # exhausted pairs remembered and skipped
    calls.clear()
    c._exhausted.clear()  # the 60 s window passed
    asyncio.run(c.compile_text("text three"))
    assert calls[0] == ("k1", "m1")


def test_all_pairs_exhausted_raises_fast(monkeypatch, tmp_path):
    calls = []
    c = _failover_env(monkeypatch, tmp_path, calls,
                      bad={(k, m) for k in ("k1", "k2") for m in ("m1", "m2")})
    with pytest.raises(CompileError):
        asyncio.run(c.compile_text("text"))
    assert len(calls) == 4
    calls.clear()
    with pytest.raises(CompileError):
        asyncio.run(c.compile_text("text again"))
    assert calls == []


def test_fallback_used_only_after_primary_exhausted(monkeypatch, tmp_path):
    calls = []
    c = _failover_env(monkeypatch, tmp_path, calls,
                      bad={(k, m) for k in ("k1", "k2") for m in ("m1", "m2")})
    monkeypatch.setenv("LLM_FALLBACKS", "meta|fm|FK_ENV")
    monkeypatch.setenv("FK_ENV", "fk")
    assert asyncio.run(c.compile_text("text"))["then"]["decision"] == "HOLD"
    assert calls == [("k1", "m1"), ("k2", "m1"), ("k1", "m2"), ("k2", "m2"), ("fk", "fm")]
    calls.clear()
    asyncio.run(c.compile_text("text two"))
    assert calls == [("fk", "fm")]


def test_fallback_untouched_when_primary_works(monkeypatch, tmp_path):
    calls = []
    c = _failover_env(monkeypatch, tmp_path, calls, bad=set())
    monkeypatch.setenv("LLM_FALLBACKS", "meta|fm|FK_ENV")
    monkeypatch.setenv("FK_ENV", "fk")
    asyncio.run(c.compile_text("text"))
    assert calls == [("k1", "m1")]


def test_fallbacks_list_order_and_env_keys(monkeypatch, tmp_path):
    calls = []
    c = _failover_env(monkeypatch, tmp_path, calls,
                      bad={(k, m) for k in ("k1", "k2") for m in ("m1", "m2")} | {("mk", "mm")})
    monkeypatch.setenv("LLM_FALLBACKS", "mistral|mm|MK_ENV,meta|fm|FK_ENV,gemini|x|UNSET_ENV")
    monkeypatch.setenv("MK_ENV", "mk")
    monkeypatch.setenv("FK_ENV", "fk")
    assert asyncio.run(c.compile_text("text"))["then"]["decision"] == "HOLD"
    assert calls[-2:] == [("mk", "mm"), ("fk", "fm")]  # listed order; entry with unset key skipped
    assert ("mk", "mm") in [(k, m) for _, k, m, _ in c._config()]
    assert [p for p, *_ in c._config()][-2:] == ["mistral", "meta"]


def test_freeze_coerced_on_non_decline():
    for dec in ("APPROVE", "HOLD"):
        b = case(L("a", "eq", 1), dec, "NONE", True, False)
        assert validate_compiled(b)["then"]["freeze"] is False
    assert validate_compiled(case(L("a", "eq", 1), "DECLINE", "NONE", True, False))["then"]["freeze"] is True


def test_cerebras_is_default_fallback_and_oai_entries(monkeypatch, tmp_path):
    c = _failover_env(monkeypatch, tmp_path, [], bad=set())
    monkeypatch.setenv("CEREBRAS_KEY", "ck")
    pairs = c._config()
    assert pairs[-1] == ("oai@https://api.cerebras.ai/v1", "ck", c.CEREBRAS_MODEL, 0)  # Gemini pairs -> Cerebras
    assert not any(p[0] in ("mistral", "meta") for p in pairs)  # no Mistral/Meta in the default order
    monkeypatch.setenv("LLM_FALLBACKS", "oai|https://x.test/v1/|mx|OAI_ENV,oai|https://y.test|my|UNSET_ENV")
    monkeypatch.setenv("OAI_ENV", "ok")
    assert c._config()[-1] == ("oai@https://x.test/v1", "ok", "mx", 0)  # explicit list replaces the default; unset key skipped
    assert len(c._config()) == len(pairs)


def test_oai_request_shape(monkeypatch):
    import httpx
    from app import compiler as c
    seen = {}

    class FakeClient:
        async def post(self, url, headers=None, json=None):
            seen.update(url=url, headers=headers, body=json)
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]},
                                  request=httpx.Request("POST", url))
    monkeypatch.setattr(c, "_http", lambda: FakeClient())
    monkeypatch.setattr(c, "_system_prompt", lambda: "p")
    assert asyncio.run(c._call_llm("t", "oai@https://api.cerebras.ai/v1", "K", "gpt-oss-120b")) == "{}"
    assert seen["url"] == "https://api.cerebras.ai/v1/chat/completions"
    assert seen["headers"] == {"Authorization": "Bearer K"}
    assert seen["body"]["temperature"] == 0 and seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["reasoning_effort"] == "low"
    asyncio.run(c._call_llm("t", "oai@https://api.cerebras.ai/v1", "K", "qwen-3.8-27b"))
    assert "reasoning_effort" not in seen["body"]


def test_402_cools_pair_down(monkeypatch, tmp_path):
    import httpx
    calls = []
    c = _failover_env(monkeypatch, tmp_path, calls, bad=set())
    monkeypatch.setenv("LLM_FALLBACKS", "meta|fm|FK_ENV")
    monkeypatch.setenv("FK_ENV", "fk")

    async def fake(text, prov, key, model):
        calls.append(key)
        if key != "fk":
            raise httpx.HTTPStatusError("x", request=httpx.Request("POST", "http://x"), response=httpx.Response(402))
        return _OK
    monkeypatch.setattr(c, "_call_llm", fake)
    asyncio.run(c.compile_text("t402"))
    assert calls == ["k1", "k2", "k1", "k2", "fk"]  # one try each: 402 skips the pair, no repeat
    calls.clear()
    asyncio.run(c.compile_text("t402b"))
    assert calls == ["fk"]  # all 402 pairs are cooling down
