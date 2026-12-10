# Night Watch — rules for Claude

## Source of truth
`docs/` (Night_Watch_Problem_Statement.pdf, Night_Watch_Rule_Language.pdf, Night_Watch_Night_0.json).
Use exact field names and codes from them.

## Module ownership
- `app/validate.py` — A
- `app/features.py` — B
- `app/rules.py`, `app/bank.py` — C
- `app/sequencer.py`, `app/compiler.py`, `app/models.py`, `app/session.py`, `app/main.py` — Tasin (shared contracts; only Tasin edits)

## Rules
- Never return 500.
- Never kill processes you did not start.
- Never touch `.github/`, `Dockerfile`, `docker-compose.yml` unless asked.
- Before fixing a bug, state the root cause and the doc line it violates.
