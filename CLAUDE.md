# Toilbuster
A learning project: cloud operations automation in Python.

## Commands
- Install: uv sync
- Test: uv run pytest --cov
- Lint: uv run ruff check . && uv run ruff format --check .

## Rules
- Write tests for every change; keep coverage at 80% or higher.
- Never run terraform apply or destroy; never use production credentials.
- Never read or print secrets or .env files.
- Small changes, one concern per commit, Conventional Commit messages.
