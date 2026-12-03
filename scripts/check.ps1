param()
# One-shot quality gate: ruff (lint+format) -> mypy -> pytest.
$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $PSScriptRoot)

# 锁文件记录的是 pypi.org 的绝对地址；钉住索引源，避免本机镜像配置把 uv.lock 改回镜像地址（TEST-012）
$env:UV_DEFAULT_INDEX = "https://pypi.org/simple"

& uv run ruff check .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& uv run ruff format --check .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& uv run mypy
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& uv run pytest -q
exit $LASTEXITCODE