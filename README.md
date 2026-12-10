# Night Watch

Fraud-decision service for the RUET CSE Fest "Byte City" AI Hackathon.

[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-async%20ASGI-009688.svg)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-python%3A3.12--slim-2496ED.svg)](https://www.docker.com/)
[![Tests](https://img.shields.io/badge/tests-1873%20passed%20%2F%2034%20skipped-success.svg)](#testing-and-verification)
[![Oracle](https://img.shields.io/badge/oracle-831%2F831%20agree-success.svg)](#testing-and-verification)
[![Replay](https://img.shields.io/badge/replay-151%2F151-success.svg)](#testing-and-verification)

A bank sends a night of events: logins, SIM swaps, transfers, cash-outs, card payments, bill payments,
analyst verdicts and more. For every money-out event the service returns a decision (`APPROVE`, `HOLD` or
`DECLINE`), reason codes, the matched rules and the facts those rules read.

The fraud rules arrive as plain English. An LLM compiles them once into the Rule Language; every decision is
then made by deterministic code. The LLM never decides a transaction.

- Live URL: <https://api.bitecity.shikhor.net> (`/health`, `/docs`)
- Spec: [`docs/`](docs/) — Problem Statement, Rule Language and the Night 0 practice night
- [`PLAN.md`](PLAN.md) holds the architecture and module contracts
- [`DECISIONS.md`](DECISIONS.md) holds how we read the ambiguous spec points

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Live Demo](#live-demo)
- [API Reference](#api-reference)
- [Architecture](#architecture)
- [Rule Compiler](#rule-compiler)
- [Design Decisions](#design-decisions)
- [Getting Started](#getting-started)
- [Testing and Verification](#testing-and-verification)
- [Project Structure](#project-structure)
- [Deployment](#deployment)
- [Tech Stack](#tech-stack)
- [AI Models and Coding Assistants Used](#ai-models-and-coding-assistants-used)
- [Team](#team)
- [Credits](#credits)

---

## Overview

Night Watch is a FastAPI service that answers `POST /decide` for every event in a simulated banking night.
Each event is validated, ordered per session, and — for money-out events — run through a seven-step decision
pipeline that produces a decision, reason codes, matched rules and the facts the rules read.

The ruleset itself is written in plain English and changes between nights. An LLM compiles each rule into a
structured condition tree; the result is cached by a hash of the rule text, so a given rule is compiled once.
All evaluation afterwards is deterministic Python: the same event against the same ruleset always yields the
same answer.

State is held in memory and every session is processed strictly in `seq` order, so out-of-order arrivals,
network gaps and duplicate deliveries are handled without ever losing or reordering an event.

---

## Key Features

- **15 event types** validated per request, from `SESSION_START` to `TRANSFER` and `ANALYST_VERDICT`
  (`app/models.py`, `app/validate.py`)
- **Strict per-session ordering** — one pump per session processes events in `seq` order, so a session's
  ledger is exact (`app/sequencer.py`)
- **Out-of-order arrival** — an event with a higher `seq` waits for its turn; the answer is held back, not lost
- **Gap timeout** — if a `seq` never arrives, the session gives it up after `gap_timeout_ms` and moves on; a
  late copy of that `seq` is answered `409 STALE_SEQ`
- **Idempotent duplicates** — a repeated `seq` with the same payload replays the stored response byte for
  byte; a different payload gets `409 PAYLOAD_MISMATCH`
- **LLM rule compiler** with a content-hash cache and multi-provider failover (see
  [Rule Compiler](#rule-compiler))
- **Pending-rule retry** — if the LLM is unreachable or out of quota the rules stay pending and are
  resolved at the next money-out event, instead of failing the night
- **Hold capacity** per Dhaka hour, so a slow night cannot flood the analysts (`DECISIONS.md` 7)
- **Analyst verdicts** — `FRAUD` releases a held amount, `LEGIT` captures it, and a `FRAUD` verdict marks
  the payee as a fraudster for the rest of the night
- **Freeze** — a `DECLINE` rule with `freeze` freezes the account for the rest of the night
- **Never HTTP 500** — every failure path returns a documented status; malformed input becomes
  `400 MALFORMED_JSON`

---

## Live Demo

The service is deployed and running.

| URL | What it shows |
|---|---|
| <https://api.bitecity.shikhor.net/health> | Health check. Returns `{"status": "ok"}` |
| <https://api.bitecity.shikhor.net/docs> | Interactive Swagger UI for `POST /decide` |
| <https://api.bitecity.shikhor.net/openapi.json> | OpenAPI document |

---

## API Reference

### Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/decide` | Send one event. Returns a decision body, an error body, or an ACK. |
| `GET` | `/health` | Health check. Returns `{"status": "ok"}`. |
| `GET` | `/docs` | Swagger UI. |
| `GET` | `/openapi.json` | OpenAPI schema. |

### Request

Every request is one JSON object. The envelope is `session_id`, `seq`, `type`, `ts` and `received_at`; the
remaining fields depend on `type`. `ts` and `received_at` are always `YYYY-MM-DDTHH:MM:SS+06:00`.

```bash
curl -X POST https://api.bitecity.shikhor.net/decide \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "S-014",
    "seq": 6,
    "ts": "2026-12-10T23:20:00+06:00",
    "received_at": "2026-12-10T23:20:03+06:00",
    "type": "TRANSFER",
    "customer": {
      "id": "C-113",
      "segment": "SALARIED",
      "age_band": "26-35",
      "avg_monthly_out": 30000,
      "home_geo": "Rajshahi",
      "account_age_days": 1460,
      "last_active_days": 1
    },
    "account_id": "A-113",
    "rail": "NPSB",
    "device_id": "D-ff02",
    "geo": "Dhaka",
    "counterparty": {
      "account_id": "X-771",
      "bank": "Eastern Bank",
      "name": "Rakib Traders",
      "first_seen": null
    },
    "amount": 15000,
    "memo": "invest bonus"
  }'
```

### Response

This is the actual body returned by the running code for the request above (Night 0, `seq 6`), captured
in-process from the live code path:

```json
{
  "decision": "HOLD",
  "reason_codes": ["ACCOUNT_TAKEOVER"],
  "matched_rules": ["R-ATO-03"],
  "actions": [],
  "balance_after": 65000,
  "facts": {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": true,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2
  },
  "explanation": "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2."
}
```

| Field | Meaning |
|---|---|
| `decision` | `APPROVE`, `HOLD`, `DECLINE` for money-out events; `APPROVE` for money coming in; `ACK` otherwise |
| `reason_codes` | Reasons of the matched rules, or one system code from the pipeline. `["NONE"]` when there is nothing to report. |
| `matched_rules` | Rule ids in evaluation order. `[]` if no rule matched or the rules were not evaluated. |
| `actions` | `[]`, or one `FREEZE` action. |
| `balance_after` | Available balance of `account_id` after the event. Money events only. |
| `facts` | The facts the live rules read, `null` for a missing value. Omitted when the event never reached the rule engine. |
| `explanation` | Human-readable reason for the decision. Not scored. |

### Error responses

An error has a status and a body of the form `{"error": "<CODE>"}`. Both the status and the code are graded.

| Status | Code | When |
|---|---|---|
| `400` | `MALFORMED_JSON` | The body is not valid JSON, or is not a JSON object. |
| `400` | `MISSING_FIELD` | A required field is absent, or present with the value `null`. |
| `400` | `INVALID_FIELD` | A field has the wrong type or an impossible value. |
| `400` | `UNKNOWN_TYPE` | `type` is not one of the 15 event types. |
| `400` | `UNKNOWN_SESSION` | The `session_id` has had no `SESSION_START`. |
| `400` | `UNKNOWN_ACCOUNT` | A money event's `account_id`, or the `counterparty.account_id` of an `INTERNAL` transfer, is not in `config.accounts`. |
| `409` | `PAYLOAD_MISMATCH` | A `seq` already seen arrives with a different payload. |
| `409` | `STALE_SEQ` | An event arrives after the night has moved past its `seq` without it. |
| `422` | `COMPILATION_FAILED` | The English of a valid `SESSION_START` or `RULES_UPDATE` could not be turned into rules. |

A `400` changes no state, is not stored and does not take its `seq`'s turn. A `422` does take its `seq`'s turn.

---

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

### Module responsibilities

| Module | Responsibility |
|---|---|
| `app/main.py` | HTTP layer. Parses JSON, returns `400 MALFORMED_JSON` for junk, and never lets an exception become a `500`. |
| `app/sequencer.py` | Per-session pump. Validation, duplicate detection, out-of-order parking, gap timers, `STALE_SEQ`, and the compile step. |
| `app/validate.py` | Request validation. Returns the first problem as `(400, CODE)` or `None`. Never raises. |
| `app/compiler.py` | English rule text to a validated condition tree via an LLM, with caching, failover and pending rules. |
| `app/compiler_prompt.md` | The compiler's system prompt: the Rule Language, the full keyword table and the Night 0 example. |
| `app/bank.py` | The seven-step decision pipeline, holds, hold capacity, analyst verdicts and freeze. |
| `app/rules.py` | Rule evaluation. `evaluate(rs, lookup)` and `fact_names(rs)`. |
| `app/features.py` | Fact lookup. `get_fact(name, event, session)` returns a value or the `MISSING` sentinel. |
| `app/models.py` | Shared constants and dataclasses: `EVENT_TYPES`, `MISSING`, `ACK`, `parse_ts`, `CompiledRuleset`. |
| `app/session.py` | The in-memory `Session` dataclass and the global `SESSIONS` registry. |

### Decision pipeline

Every valid, new money event runs through these steps in order. The first step that produces a response ends
the pipeline, except that steps 5 to 7 always follow step 4.

1. **Money coming in** — credit the amount, answer `APPROVE` with `["NONE"]`. No rules are consulted.
2. **Frozen account** — `DECLINE` with `["ACCOUNT_FROZEN"]`.
3. **Funds** — the available balance is below the amount, so `DECLINE` with `["INSUFFICIENT_FUNDS"]`.
4. **Rule engine** — evaluate the live ruleset and collect the facts its enabled rules read.
5. **Hold capacity** — a `HOLD` in an hour whose analyst capacity is used up becomes `APPROVE` with
   `["HOLD_CAPACITY_EXCEEDED"]`. `matched_rules` does not change.
6. **Freeze** — a final `DECLINE` with a matched `DECLINE` rule that has `freeze` adds a `FREEZE` action and
   freezes the account.
7. **Apply and store** — move the money, set `balance_after` and store the response under its `seq`.

Non-money events skip all of this and answer the plain ACK.

---

## Rule Compiler

Code: `app/compiler.py`. Prompt: `app/compiler_prompt.md`.

- **Temperature 0, JSON mode.** The returned rule is strictly validated against the Rule Language: structure,
  operator set, value types, decision and reason enums, and a maximum nesting depth of 5.
- **Cache** keyed by the sha256 of the rule text, held in memory and on disk. Identical texts compile once and
  always produce the same ruleset. The cache path is `COMPILE_CACHE_PATH`, by default
  `/app/data/compile_cache.json`.
- **Failover order.** Every model is tried against every configured key, then the fallback list. With
  `LLM_PROVIDER=gemini` and `CEREBRAS_KEY` set, the default order is Gemini pairs, then Cerebras
  `qwen-3.8-27b`. `LLM_FALLBACKS` overrides the fallback list explicitly, and also accepts a generic
  OpenAI-compatible form `oai|<base_url>|<model>|<KEY_ENV>`.
- **Provider skip.** A key and model pair that answers `401`, `402`, `403`, `404`, `429` or a `5xx` is skipped
  for 60 seconds, and the next pair is tried immediately.
- **Budgets.** A ruleset compile is bounded by 4.5 s and a single request by 5.0 s, so every answer stays
  inside the grader's 8 s per-call limit.
- **Pending rules.** A compile timeout, an unset provider, or a quota or network failure leaves the rules
  pending and the request is answered `ACK`. Pending rules are resolved at the next money-out event, with a
  20 s cooldown between attempts and an instant path for texts already in the cache.
- **When 422 happens.** `422 COMPILATION_FAILED` is returned only when the LLM output is invalid twice in a
  row, or when the ruleset structure itself is bad. An unreachable or out-of-quota LLM never produces a 422.

---

## Design Decisions

The full list is in [`DECISIONS.md`](DECISIONS.md). In short:

- **Several matched rules:** the most severe decision wins (`DECLINE` > `HOLD` > `APPROVE`). No match gives the
  ruleset default.
- **Reason codes:** the reasons of matched rules in evaluation order, without duplicates. `NONE` is dropped
  when another reason is present.
- **Freeze:** only when the final decision is `DECLINE` and a matched `DECLINE` rule has `freeze`.
- **Duplicate detection** ignores `received_at`, since it depends on the network. The same payload replays the
  stored response; a different payload gives `409 PAYLOAD_MISMATCH`.
- **If the ruleset fails to compile at `SESSION_START`**, money-out events fall back to the ruleset default
  with `matched_rules: []` and `facts: {}`.
- **`balance_after`** on `DECLINE`, `FROZEN` and `INSUFFICIENT_FUNDS` is the unchanged available balance.
- **The hold capacity hour key** is the Dhaka hour of the held event's `ts`, as `YYYY-MM-DDTHH`.

---

## Getting Started

### Prerequisites

- Python 3.12 (the Docker image and the deployed service both use `python:3.12-slim`)
- A compiler API key, if you want to compile rules that are not already cached

### Run locally

**Windows (PowerShell or cmd)**

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Linux / macOS**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- Use `127.0.0.1`, not `localhost`. An IPv6 lookup adds about 2 s on Windows.
- Run **exactly one** uvicorn worker. All state is in memory, so the per-session ordering depends on it.
- The service then answers on <http://127.0.0.1:8000/health> and <http://127.0.0.1:8000/docs>.

### Run with Docker

```bash
docker compose up --build
```

`docker-compose.yml` builds the image, reads `.env` if present, mounts `./data` at `/app/data` for the
compile cache and attaches to the external `bytecity_net` network. The container is limited to 1 GB of
memory and 1.5 CPUs.

### Environment variables

| Variable | Meaning |
|---|---|
| `LLM_PROVIDER` | Primary provider: `gemini`, `openai`, `anthropic`, `meta` or `mistral`. |
| `LLM_KEYS` or `LLM_API_KEY` | API keys for the primary provider. `LLM_KEYS` takes a comma-separated list. |
| `LLM_MODELS` or `LLM_MODEL` | Model names for the primary provider. A default exists per provider. |
| `LLM_FALLBACKS` | Explicit fallback list, for example `oai\|https://api.cerebras.ai/v1\|qwen-3.8-27b\|CEREBRAS_KEY`. |
| `CEREBRAS_KEY` | Enables the default fallback to Cerebras after the primary pairs. |
| `CEREBRAS_MODEL` | Optional. Overrides the default Cerebras model. |
| `COMPILE_CACHE_PATH` | Compile cache file. Defaults to `/app/data/compile_cache.json`. Point it at `tests/nights/rule_cache.json` to compile the practice nights with no key at all. |

Without any key, only rule texts that are already in the cache compile.

---

## Testing and Verification

```bash
python -m pytest -q                                      # live-LLM tests are skipped
RUN_LIVE_LLM=1 python -m pytest tests/test_compiler.py   # live compile cases, uses your API keys
python tests/replay_inprocess.py --quiet                 # Night 0 + tests/nights in-process, no server
python tests/replay_night.py <file-or-dir> <base_url>    # replay against a running server
python tests/oracle/run_oracle.py                        # independent oracle over the generated nights
python tests/oracle/load.py <url>                        # load test, defaults to the live URL
```

Add `--url <base>` to `replay_inprocess.py` to replay the same fixtures against a live server instead of
in-process.

### Results

| Check | Command | Result |
|---|---|---|
| Test suite | `python -m pytest -q` | **1873 passed**, 34 skipped (live-LLM tests) |
| Fixture replay | `python tests/replay_inprocess.py --quiet` | **151 / 151** deliveries, 0 failed, across 8 nights |
| Night 0 | `python tests/replay_inprocess.py --quiet` | **7 / 7** deliveries |
| Independent oracle | `python tests/oracle/run_oracle.py` | **831 / 831** deliveries agree over 42 generated nights |
| Live load test | `python tests/oracle/load.py` | **230 requests, 0 5xx** |

The oracle is a separate implementation of the pipeline and the fact engine under `tests/oracle/`. It imports
nothing from `app/`, so agreement between the two is evidence that the service behaves as the spec
describes, not that two copies of the same code agree.

`tests/nights/` holds eight hand-computed nights in the Night 0 format. The replay runners compare the
status, the error code, the decision, the reason codes, the matched rules, the actions, `balance_after` and
every expected fact.

---

## Project Structure

```
ruet_byte_city_hackathon/
├── app/                    the service: HTTP layer, sequencer, compiler, rules, features, bank
├── audit/                  compliance audits, one markdown file per spec area
├── docs/                   Problem Statement, Rule Language and the Night 0 practice night
├── tasks/                  the per-owner task briefs and their progress notes
├── tests/                  the test suite, the eight hand-computed nights and the compile cache
│   ├── nights/             eight hand-computed night fixtures plus rule_cache.json
│   └── oracle/             the independent oracle, 42 generated nights and the load tester
├── AGENTS.md               the rules every contributor and AI agent follows
├── CLAUDE.md               agent notes for the Claude Code workflow
├── DECISIONS.md            how we read the spec points the docs leave open
├── PLAN.md                 architecture, module contracts and the current status
├── Dockerfile              python:3.12-slim, one uvicorn worker
├── docker-compose.yml      the service definition, with the compile-cache volume
└── requirements.txt        fastapi, uvicorn, httpx, pytest
```

---

## Deployment

- **Deployment is manual.** Tasin runs `/opt/bytecity/deploy.sh` on the VPS. Merging to `main` does not
  deploy, and the GitHub Actions workflow has been removed, so there is no automatic deploy.
- The image is built from `Dockerfile` (`python:3.12-slim`, one uvicorn worker on port 8000) and run through
  `docker-compose.yml` with `restart: unless-stopped`.
- Caddy terminates HTTPS and proxies to the app on the `bytecity_net` network. The public URL is
  <https://api.bitecity.shikhor.net>.
- `.env` holds the API keys on the server and is git-ignored. `./data` is mounted at `/app/data` so the
  compile cache survives a restart.

---

## Tech Stack

| Layer | Choice |
|---|---|
| Language | Python 3.12 |
| Web framework | FastAPI, served by uvicorn (one worker, in-memory state) |
| HTTP client | httpx (the compiler talks to the LLM providers with it) |
| Testing | pytest, plus a hand-written independent oracle |
| Rule compilation | LLM via a cached, failover-enabled compiler (`app/compiler.py`) |
| Packaging | Docker (`python:3.12-slim`), Docker Compose |
| TLS | Caddy, reverse proxying to the app |
| Hosting | VPS, deployed by a manual script |

---

## AI Models and Coding Assistants Used

- **Claude Code** (Claude Opus and Sonnet, including parallel subagents): development, tests, red-team
  reviews and audits.
- **Claude chat**: planning, architecture and the task split.
- **T3 Code** and **Puku**: coding assistance by teammates.
- **Runtime rule compiler** (compiles rule text only): Google Gemini 3.6 / 3.5 Flash as primary, Cerebras
  `qwen-3.8-27b` as fallback.
- Decisions are deterministic code. The LLM never decides a transaction.

---

## Team

| Who | Built |
|---|---|
| **Tasin** (Mohammod-Tasin) | `sequencer`, LLM `compiler` + prompt, `models`, `session`, `main`, Docker/CI/deploy, replay harness, nights, docs |
| **A — saikot05** | `validate` (all 400 codes), `tests/replay_inprocess.py` |
| **B — Atikshahriar928** | `features` (event paths, built-ins, all `f.*` history features) |
| **C — Programming-bro** | `rules` engine, `bank` pipeline (holds, freeze, verdicts) |

---

## Credits

FastAPI, Starlette, uvicorn, httpx and pytest; Google Gemini and Cerebras APIs; Caddy; and the hackathon
organizers for the Problem Statement and the Rule Language.
