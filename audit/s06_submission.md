# S06 Submission audit (read-only; 10 Dec 2026 ~20:45 BST HEAD 6df22b5)

Note: the "submission rules" and README requirements live in the Participant Guidelines (not in docs/). Problem Statement §13 only requires: base URL, GitHub repo (public or shared), video, all before 22:00. README items checked against the task brief.

| Requirement | Evidence | Status |
|---|---|---|
| Public HTTPS base URL | README: https://api.bitecity.shikhor.net (Caddy TLS) | DONE (live reachability not tested here) |
| GET /health -> {"status":"ok"} 200 | app/main.py:11 | DONE |
| POST /decide | app/main.py | DONE |
| README exists | README.md | DONE |
| README: setup/run | "Run locally" (venv, pip, uvicorn) | DONE |
| README: stack | line 3 + architecture (Python 3.12, FastAPI, uvicorn, httpx, pytest) | DONE |
| README: AI tools used | "AI tools used" section | DONE |
| README: credits/team | "Team" + "Credits" | DONE |
| README: env vars | table matches app/compiler.py (LLM_PROVIDER, LLM_KEYS/LLM_API_KEY, LLM_MODELS/LLM_MODEL, CEREBRAS_KEY/MODEL, LLM_FALLBACKS, COMPILE_CACHE_PATH) | DONE |
| Docker/deploy claims | Dockerfile, docker-compose.yml, deploy.yml all match | DONE |
| Failover status codes + 60 s skip | compiler.py:281-282 (401/402/403/404/429/5xx; 60 s) | DONE |
| Evidence tests pass | `python -m pytest -q` = 1867 passed, 34 skipped | DONE |
| No commits after 22:00 | last commit 20:43 +06; (DECISIONS/PLAN say enforce) | DONE so far (process item) |
| Final deploy + live replay + record deployed hash | PLAN.md REMAINS, unchecked | PARTIAL |
| Repo public (22:00-22:05) / or shared | PLAN REMAINS, unchecked; cannot verify | PARTIAL (action pending) |
| Disable GitHub workflow | .github/workflows/deploy.yml still present (SSH step fails); PLAN REMAINS | PARTIAL (note: touching .github needs Tasin; must be before 22:00 commit cutoff, or disable in GitHub UI, which is not a commit) |
| Explanation video | none in repo/README; PLAN REMAINS | MISSING (form item) |
| Submission form | PLAN REMAINS | MISSING (not yet done) |
| README: video link | README has no video link | MISSING (optional; form carries it) |
| Keep service up until 12 Dec 22:00 | PLAN: no VPS reboot / caddy recreate | PARTIAL (ongoing) |

Counts: DONE 12, PARTIAL 4, MISSING 3 (of 19).

## README inaccuracies
1. `pytest -q` fails on a fresh checkout here: 3 collection errors "No module named 'app'" (no pytest.ini/pyproject/rootdir sys.path). `python -m pytest -q` works (1867 passed). Fix README to `python -m pytest -q` (or add pytest.ini with `pythonpath = .`, Tasin's call).
2. "~1,900 tests": actual 1867 passed + 34 skipped (fine, approximate).
3. `RUN_LIVE_LLM=1 pytest tests/test_compiler.py`: also needs LLM_API_KEY/LLM_KEYS (test is skipped otherwise, tests/test_compiler.py:11); README does mention "uses your API keys" - OK, but same pytest-path issue.
4. "Run locally" uses `.venv\Scripts\activate` and `pip install -r requirements.txt`: requirements are unpinned (fastapi, uvicorn[standard], httpx, pytest); not wrong but not reproducible. Python 3.14 was used locally; README says 3.12.
5. Config text "tests/nights/rule_cache.json serves the practice nights with no key": it only works if COMPILE_CACHE_PATH points to it; the Dockerfile copies only `app`, so tests/ is not in the image (consistent, just local-only). Wording OK but not explicit.
6. No other claims contradicted: file names (app/*.py, compiler_prompt.md, tests/replay_*.py, tests/nights, red-team suites), replay args (`--url`), 8 nights, health/decide endpoints all verified.
