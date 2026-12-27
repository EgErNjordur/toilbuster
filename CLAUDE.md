# Toilbuster
A learning project: cloud operations automation in Python.

## Commands
- Install: uv sync --all-groups && npm ci --prefix infra
- Test: uv run pytest --cov
- Lint: uv run ruff check . && uv run ruff format --check .
- Check the AWS templates: cd infra && npx cdk synth Toilbuster --quiet

## Rules
- Write tests for every change; keep coverage at 80% or higher.
- Never run terraform apply or destroy, or cdk deploy or destroy; never use production credentials.
- Never read or print secrets or .env files.
- Small changes, one concern per commit, Conventional Commit messages.
- The scanner is read-only. Don't add AWS permissions that change anything.
- Code that handler.py imports may use only boto3 and the standard library.
