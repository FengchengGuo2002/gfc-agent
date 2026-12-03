param()
# One-shot quality gate: ruff (lint+format) -> mypy -> pytest.
$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $PSScriptRoot)

& uv run ruff check .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& uv run ruff format --check .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& uv run mypy
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& uv run pytest -q
exit $LASTEXITCODE