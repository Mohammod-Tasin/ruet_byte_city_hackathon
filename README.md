# Night Watch

Fraud-decision service for the RUET CSE Fest "Byte City" AI Hackathon.

A bank sends a night of events: logins, SIM swaps, transfers, cash-outs, card payments, analyst verdicts and more.
For every money-out event the service returns a decision (`APPROVE`, `HOLD` or `DECLINE`), reason codes, matched rules
and the facts those rules read. The fraud rules arrive as plain English. An LLM compiles them to the Rule Language.
All decisions are made by deterministic code.

- Live URL: <https://api.bitecity.shikhor.net>
- Spec: `docs/` (Problem Statement, Rule Language, Night 0).
- `PLAN.md` holds the architecture. `DECISIONS.md` holds how we read ambiguous spec points.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /decide` | Send one event. Returns the decision or an ACK. |
| `GET /health` | Health check. |
| `/docs` | Swagger UI. |

## Architecture

```
POST /decide ─► main.py        parse JSON (else 400 MALFORMED_JSON); never an HTTP 500
             ─► sequencer.py   per-session order: validate, duplicates (409), wait for turn
                               (out-of-order, gap timeout, stale), then process
                  validate.py     400 errors (MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE, ...)
                  compiler.py     SESSION_START / RULES_UPDATE: English rules -> compiled ruleset (422 on failure)
                  bank.py         other events: money-in, frozen, funds, rules, hold capacity, freeze, apply
                      rules.py        evaluate(ruleset, lookup), fact_names(ruleset)
                      features.py     get_fact(name, event, session): event.*, built-ins, f.* history features
```

All state is in memory (`app/session.py`). One uvicorn worker keeps the order per session exact.

### LLM rule compiler

Code: `app/compiler.py`. Prompt: `app/compiler_prompt.md`.

- Temperature 0, JSON mode. The returned rule is strictly validated against the Rule Language.
- Compile cache keyed by the sha256 of the rule text. It lives in memory and on disk, so a text is compiled once.
- Failover order: Gemini (several keys and models), then Cerebras `qwen-3.8-27b`.
- A provider pair that returns 401/402/403/404/429/5xx is skipped for 60 s.
- Mistral and Meta are not in the default order. They can be added only through `LLM_FALLBACKS`.
- If the LLM is out of quota or the network fails, the rule becomes a pending rule.
  Pending rules are retried at the next money-out event.
- 422 is returned only when the LLM output is invalid.

### Other folders

- `audit/` holds compliance audits.
- `tests/oracle/` holds an independent differential oracle and 42 generated nights.

## Design decisions

Full list in [DECISIONS.md](DECISIONS.md). In short:

- Several matched rules: the most severe decision wins (`DECLINE` > `HOLD` > `APPROVE`). No match gives the default.
- Reason codes: matched rules in evaluation order, no duplicates. `NONE` is dropped when another reason exists.
- Freeze only when the final decision is `DECLINE` and a matched `DECLINE` rule has `freeze`.
- Duplicate detection ignores `received_at`. Same payload replays the stored response. Different payload gives 409 `PAYLOAD_MISMATCH`.
- If the ruleset fails to compile at `SESSION_START`, money-out events get the default decision.
- `balance_after` on `DECLINE`, `FROZEN` and `INSUFFICIENT_FUNDS` is the unchanged available balance.

## Setup and run locally

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows. On Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- Use `127.0.0.1`, not `localhost`. IPv6 lookup adds about 2 s on Windows.
- Run exactly one uvicorn worker. State is in memory.
- Set variables in the environment or in a git-ignored `.env`. Without a key, only cached rule texts compile.

| Variable | Meaning |
|---|---|
| `LLM_PROVIDER` | Primary provider: `gemini`, `openai` or `anthropic`. |
| `LLM_KEYS` or `LLM_API_KEY` | API keys for the primary provider (`LLM_KEYS` is a comma list). |
| `LLM_MODELS` or `LLM_MODEL` | Primary model name(s). A default exists per provider. |
| `CEREBRAS_KEY` | Enables the default fallback to Cerebras after the primary pairs. |
| `CEREBRAS_MODEL` | Optional. Overrides the default Cerebras model. |
| `LLM_FALLBACKS` | Explicit fallback list, for example `oai\|https://api.cerebras.ai/v1\|qwen-3.8-27b\|CEREBRAS_KEY`. |
| `COMPILE_CACHE_PATH` | Compile cache file. Default `/app/data/compile_cache.json`. Point it at `tests/nights/rule_cache.json` to compile the practice nights with no key. |

## Tests

```bash
python -m pytest -q                                      # live-LLM tests are skipped
RUN_LIVE_LLM=1 python -m pytest tests/test_compiler.py   # live compile cases, uses your API keys
python tests/replay_inprocess.py                         # Night 0 + tests/nights in-process, no server (add --url <base> to go live)
python tests/replay_night.py <file-or-dir> <base_url>    # e.g. docs/Night_Watch_Night_0.json http://127.0.0.1:8000
python tests/oracle/run_oracle.py                        # independent oracle over generated nights
python tests/oracle/load.py <url>                        # load test (default: the live URL)
```

Verified results:

- `pytest`: 1873 passed, 34 live-LLM tests skipped.
- Independent oracle: 831/831 deliveries agree over 42 generated nights.
- Replay of `tests/nights` and Night 0: 151/151 and 7/7.
- Live load test: 230 requests, 0 5xx.

`tests/nights/` holds eight hand-computed nights in the Night 0 format. The replay runners compare status, error code,
decision, reason codes, matched rules, actions, `balance_after` and every expected fact.

## Deployment

- Deployment is manual. Run `/opt/bytecity/deploy.sh` on the VPS.
- Merging to `main` does not deploy.
- The Docker image (`Dockerfile`, Python 3.12-slim, one uvicorn worker) runs through `docker-compose.yml`.
- Caddy terminates HTTPS and proxies to the app on the `bytecity_net` network.
- `.env` holds the keys. `./data` is mounted at `/app/data` for the compile cache.

## Tech stack

Python 3.12, FastAPI, uvicorn (one worker, in-memory state), httpx, pytest, Docker, Caddy (HTTPS), VPS.

## AI models and coding assistants used

- **Claude Code** (Claude Opus and Sonnet, including parallel subagents): development, tests, red-team reviews, audits.
- **Claude chat**: planning, architecture and task split.
- **T3 Code** and **Puku**: coding assistance by teammates.
- **Runtime rule compiler** (compiles rule text only): Google Gemini 3.6 / 3.5 Flash as primary, Cerebras `qwen-3.8-27b` as fallback.
- Decisions are deterministic code. The LLM never decides a transaction.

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
