# Portable PostgreSQL control script for this project only.
# ASCII-only on purpose: Windows PowerShell 5.1 reads .ps1 as the ANSI codepage
# when the file has no BOM, so Chinese comments would be mangled.
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet("start", "stop", "restart", "status", "psql")]
    [string]$Action = "status"
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PgBin       = Join-Path $ProjectRoot ".local\pgsql\bin"
$PgData      = Join-Path $ProjectRoot ".local\pgdata"
$PgLog       = Join-Path $ProjectRoot ".local\pg.log"
$PgHost      = "127.0.0.1"
$PgPort      = 55432
$PgUser      = "gfc"
$PgDatabase  = "gfc"

$PgCtl     = Join-Path $PgBin "pg_ctl.exe"
$PgIsReady = Join-Path $PgBin "pg_isready.exe"
$Psql      = Join-Path $PgBin "psql.exe"

function Assert-Install {
    if (-not (Test-Path -LiteralPath $PgCtl)) {
        throw "pg_ctl not found: $PgCtl -- unzip portable PostgreSQL into .local\pgsql first"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $PgData "PG_VERSION"))) {
        throw "data directory not initialized: $PgData -- run initdb first"
    }
}

function Test-Ready {
    if (-not (Test-Path -LiteralPath $PgIsReady)) { return $false }
    & $PgIsReady -h $PgHost -p $PgPort --timeout=2 *> $null
    return ($LASTEXITCODE -eq 0)
}

function Format-Endpoint {
    # Build "host:port" via -f, never "$var:" -- PowerShell parses $var: as a
    # scope/drive qualifier.
    return ("{0}:{1}" -f $PgHost, $PgPort)
}

function Start-Db {
    Assert-Install
    if (Test-Ready) {
        Write-Host ("[db] already running on {0}" -f (Format-Endpoint))
        return
    }

    # Single-string arguments: -ArgumentList with an array loses quoting
    # silently in PowerShell 5.1. -WindowStyle Hidden is mandatory, otherwise
    # the caller hangs waiting for postgres.exe stdout to close.
    $ctlArgs = 'start -D "{0}" -l "{1}" -w -t 30' -f $PgData, $PgLog
    Start-Process -FilePath $PgCtl -ArgumentList $ctlArgs -WindowStyle Hidden | Out-Null

    for ($i = 0; $i -lt 40; $i++) {
        if (Test-Ready) {
            Write-Host ("[db] started on {0}" -f (Format-Endpoint))
            return
        }
        Start-Sleep -Milliseconds 500
    }

    Write-Warning ("[db] not ready after 20s, tail of {0}:" -f $PgLog)
    if (Test-Path -LiteralPath $PgLog) { Get-Content -LiteralPath $PgLog -Tail 20 }
    exit 1
}

function Stop-Db {
    Assert-Install
    if (-not (Test-Ready)) {
        Write-Host "[db] not running"
        return
    }

    & $PgCtl stop -D $PgData -m fast | Out-Null

    for ($i = 0; $i -lt 30; $i++) {
        if (-not (Test-Ready)) {
            Write-Host "[db] stopped"
            return
        }
        Start-Sleep -Milliseconds 500
    }

    Write-Warning "[db] still running after 15s; try: pg_ctl stop -m immediate"
}

function Show-Status {
    Assert-Install
    if (-not (Test-Ready)) {
        Write-Host ("[db] not running (data dir: {0})" -f $PgData)
        return
    }

    Write-Host ("[db] running on {0}" -f (Format-Endpoint))
    $version = & $Psql -h $PgHost -p $PgPort -U $PgUser -d $PgDatabase -tAc "select version();"
    Write-Host ("     {0}" -f $version)

    $vector = & $Psql -h $PgHost -p $PgPort -U $PgUser -d $PgDatabase -tAc "select extversion from pg_extension where extname = 'vector';"
    Write-Host ("     pgvector: {0}" -f $vector)

    $migrated = & $Psql -h $PgHost -p $PgPort -U $PgUser -d $PgDatabase -tAc "select version_num from alembic_version;"
    Write-Host ("     alembic: {0}" -f $migrated)
}

function Open-Psql {
    Assert-Install
    if (-not (Test-Ready)) { throw "[db] not running -- run start first" }
    & $Psql -h $PgHost -p $PgPort -U $PgUser -d $PgDatabase
}

switch ($Action) {
    "start"   { Start-Db }
    "stop"    { Stop-Db }
    "restart" { Stop-Db; Start-Db }
    "status"  { Show-Status }
    "psql"    { Open-Psql }
}