# Night Watch

Fraud-decision service for the RUET CSE Fest "Byte City" AI Hackathon (FastAPI; Python 3.12 in the Docker image).
A bank sends it a night of events (logins, SIM swaps, transfers, cash-outs, card payments, analyst verdicts, …) and
gets back, for every money-out event, a decision (`APPROVE` / `HOLD` / `DECLINE`), reason codes, matched rules and
the facts they read. The fraud rules arrive as **plain English** and are compiled to the Rule Language by an LLM.

- Live: <https://api.bitecity.shikhor.net> (`POST /decide`, `GET /health`, Swagger at `/docs`)
- Spec: `docs/` (Problem Statement, Rule Language, Night 0). `PLAN.md` = architecture and status, `DECISIONS.md` = how we read ambiguous spec points.

## Tech stack

Python 3.12 · FastAPI · uvicorn (one worker, all state in memory) · httpx · pytest · Docker + Caddy (HTTPS) on a VPS.

## Architecture

```
POST /decide ─► main.py        parse JSON (else 400 MALFORMED_JSON); never an HTTP 500
             ─► sequencer.py   per-session ordering: validate → duplicates (409) → wait for its turn
                               (out-of-order, gap timeout, stale) → process
                  validate.py     400 MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE / UNKNOWN_SESSION / UNKNOWN_ACCOUNT
                  compiler.py     SESSION_START / RULES_UPDATE: English rules → compiled ruleset (422 on failure)
                  bank.py         everything else: money-in → frozen → funds → rules → hold capacity → freeze → apply
                      rules.py        evaluate(ruleset, lookup), fact_names(ruleset)
                      features.py     get_fact(name, event, session): event.*, built-ins, all f.* history features
```

All state lives in memory (`session.py`), one uvicorn worker, so ordering per session is exact.

**LLM rule compiler** (`app/compiler.py`, prompt in `app/compiler_prompt.md`):
- temperature 0, JSON mode, strict validation of the returned rule against the Rule Language;
- cache keyed by sha256 of the rule text: in memory and on disk (`COMPILE_CACHE_PATH`, default `/app/data/compile_cache.json`),
  so a text is compiled once;
- failover Gemini (several keys / models) → Cerebras `qwen-3.8-27b` (any OpenAI-compatible endpoint via `LLM_FALLBACKS`);
  a pair that returns 401/402/403/404/429/5xx is skipped for 60 s;
- pending-rule retry: a rule that cannot be compiled because of LLM quota / network trouble becomes a *pending* rule and
  is resolved at the next money-out event, so one outage does not reject the whole ruleset; 422 only for invalid output.

## Run locally

```bash
python -m venv .venv && .venv\Scripts\activate        # Windows; use source .venv/bin/activate on Linux/macOS
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000      # 127.0.0.1, not localhost
```

Configuration (environment or a git-ignored `.env`; without a key only cached rule texts compile):

| Variable | Meaning |
|---|---|
| `LLM_PROVIDER`, `LLM_API_KEY` or `LLM_KEYS` (comma list), `LLM_MODEL` or `LLM_MODELS` | primary provider (`gemini`, `openai`, `anthropic`) |
| `CEREBRAS_KEY` (`CEREBRAS_MODEL`) | default fallback after the primary pairs |
| `LLM_FALLBACKS` | explicit fallback list, e.g. `oai\|https://api.cerebras.ai/v1\|qwen-3.8-27b\|CEREBRAS_KEY` |
| `COMPILE_CACHE_PATH` | compile cache file; `tests/nights/rule_cache.json` is used only if this variable points to it (then the practice nights compile with no key) |

## Tests

```bash
python -m pytest -q                         # about 1,870 tests; live-LLM ones are skipped
RUN_LIVE_LLM=1 python -m pytest tests/test_compiler.py   # 30 live compile cases (uses your API keys)
python tests/replay_night.py docs/Night_Watch_Night_0.json https://api.bitecity.shikhor.net
python tests/replay_night.py tests/nights https://api.bitecity.shikhor.net
python tests/replay_inprocess.py            # no server: Night 0 + 8 nights, in-process (add --url <base> to go live)
```

`tests/nights/` holds eight hand-computed scenario nights in the Night 0 format (ledger, hold capacity, verdicts, freeze,
out-of-order, gap/stale, duplicates, validation/isolation). Both replay runners compare status, error code, decision,
reason codes, matched rules, actions, `balance_after` and every expected fact: 151/151 deliveries pass.
Red-team suites: `tests/test_features_redteam.py`, `tests/test_rules_rt_*.py`, `tests/test_pipeline_redteam.py`.

## Audit & oracle

`audit/` holds compliance audits. `tests/oracle/` holds an independent differential oracle plus 42 generated nights
(run: `python tests/oracle/run_oracle.py`).

## Deploy

Docker image (`Dockerfile`, Python 3.12-slim, one uvicorn worker) run with `docker-compose.yml` on a VPS behind Caddy
(TLS, reverse proxy to the `bytecity_net` network). `.env` holds the keys; `./data` is mounted at `/app/data` for the
compile cache. Deployment is **manual**: run `/opt/bytecity/deploy.sh` on the VPS (merging to `main` does not deploy).

## AI models and coding assistants used

- **Claude Code** (Claude Opus / Sonnet, including parallel subagents) — development: implementation, tests, red-team reviews, audits.
- **Claude chat** — planning and the architecture / task split. **T3 Code** and **Puku** — coding assistance by teammates.
- **Runtime rule compiler** (rule compilation only, not decisions): Google Gemini 3.6 / 3.5 Flash (primary), Cerebras `qwen-3.8-27b` (fallback).
  Decisions themselves are deterministic code.

## Team

| Who | Built |
|---|---|
| **Tasin** (Mohammod-Tasin) | `sequencer`, LLM `compiler` + prompt, `models`, `session`, `main`, Docker/CI/deploy, replay harness, nights, docs |
| **A — saikot05** | `validate` (all 400 codes), `tests/replay_inprocess.py` |
| **B — Atikshahriar928** | `features` (event paths, built-ins, all `f.*` history features) |
| **C — Programming-bro** | `rules` engine, `bank` pipeline (holds, freeze, verdicts) |

## Credits

FastAPI, Starlette, uvicorn, httpx, pytest; Google Gemini and Cerebras APIs; Caddy; the hackathon organizers for the
Problem Statement and Rule Language.
