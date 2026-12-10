# AGENTS.md — Rules for every AI agent and every human on this repo

## Source of truth
- `docs/Night_Watch_Problem_Statement.pdf` (problem §n) and `docs/Night_Watch_Rule_Language.pdf` (RL §n).
- `docs/Night_Watch_Night_0.json` is one practice night with the exact expected responses.
- `PLAN.md` holds the architecture and module contracts.
- `DECISIONS.md` holds how we read ambiguous spec points.
- Field names, enum values, error codes and status codes must match the docs character for character.
- If the docs are silent, do NOT invent. Write the question in your PR description and tell Tasin.

## Stack
- Python 3.12 · FastAPI · uvicorn (ONE worker, all state in memory) · httpx · pytest.
- Deploy: Docker on Tasin's VPS.
- Run: `uvicorn app.main:app --host 127.0.0.1 --port 8000`. Use 127.0.0.1, never `localhost`: IPv6 adds about 2 s on Windows.
- Live: `https://api.bitecity.shikhor.net` (`/health`, `/docs`).
- Deploys are manual: Tasin runs `/opt/bytecity/deploy.sh` on the VPS. Merging to `main` does not deploy.
- The GitHub workflow was removed. There is no automatic deploy.

## Ownership — edit ONLY your files
| File | Owner |
|---|---|
| `app/validate.py`, `tests/replay_night.py`, `tests/test_validate.py` | A |
| `app/features.py`, `tests/test_features.py` | B |
| `app/rules.py`, `app/bank.py`, `tests/test_rules.py`, `tests/test_bank.py` | C |
| `app/main.py`, `app/models.py`, `app/session.py`, `app/sequencer.py`, `app/compiler.py`, infra, docs | Tasin |

Need a change in a file you do not own? Ask its owner. Never "just fix it" there.

## Git
- Work on your own branch (`a`, `b`, `c`). Commit often.
- Before every push, run `git pull origin main`.
- Open a PR to `main`. Only Tasin merges.
- Never push to `main`. Never force-push.
- After 10:00 PM: NO commits and NO pushes, by anyone (problem §4).

## Coding rules
1. Never return HTTP 500. Never let an exception escape a module function.
2. `bool` is a subclass of `int` in Python. A number check must be `isinstance(x, int) and not isinstance(x, bool)`.
3. A missing value is the sentinel `models.MISSING`. Never use `None` for "missing". `None` is converted only when building `facts`.
4. For timestamps, always use `models.parse_ts()`. Windows are on `ts`, never `received_at`.
5. Use pure functions where possible. No global state except `session.SESSIONS`.
6. No new dependencies without asking Tasin.

## Debugging rule
Reproduce → state the root cause in one sentence → quote the doc line → fix → run ALL tests again.

## Safety
- Never kill processes you did not start.
- Never touch the VPS, `.github/`, `Dockerfile` or `docker-compose.yml`.
- Never commit secrets or `.env`.
- Exception: `.github/`, `Dockerfile` and `docker-compose.yml` may be touched only when Tasin explicitly asks.
