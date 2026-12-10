# S1 secret audit
Scope: 45 commits (git rev-list --all), working tree, tests/nights/rule_cache.json.
CRITICAL: none. No key patterns (AQ., csk-, mstrl_, AIza, BEGIN OPENSSH/RSA/EC, generic KEY=value) in any commit or tracked file.
Only hit: working-tree .env (untracked, ignored by .gitignore line 1, never in history). Holds AQ.Ab8..., LLM_15..., mstrl_..., csk-w6... (prefixes only).
rule_cache.json is tracked (1 commit); contains no keys (only sha-like hex cache keys).
Workflow deploy.yml uses secrets.VPS_KEY (GitHub secret, not literal); VPS IP 217.216.39.239 is in the file (low).
.gitignore: .env, __pycache__, data/. Gaps (low): no .env.*, *.pem, *.key, .pytest_cache, .venv; ensure .env is not copied into Docker image (.dockerignore absent?).
