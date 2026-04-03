[CmdletBinding()]
param(
    [string]$PgHost = "127.0.0.1",
    [int]$Port = 5432,
    [string]$User = "postgres",
    [string]$Database = "postgres",
    [string]$Password,
    [switch]$IncludeIdle,
    [switch]$IncludeAllBackends,
    [switch]$AsJson
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Find-Psql {
    $command = Get-Command psql -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }

    $commonPath = "C:\Program Files\PostgreSQL\14\bin\psql.exe"
    if (Test-Path $commonPath) {
        return $commonPath
    }

    throw "psql.exe was not found in PATH or in the default PostgreSQL 14 install path."
}

function Invoke-PsqlQuery {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Sql
    )

    $formatArgs = @("-X", "-v", "ON_ERROR_STOP=1", "-P", "pager=off")
    if ($AsJson) {
        $formatArgs += @("-t", "-A")
        $wrappedSql = "SELECT COALESCE(json_agg(row_to_json(t)), '[]'::json)::text FROM ($Sql) AS t;"
    }
    else {
        $formatArgs += @("-P", "border=2")
        $wrappedSql = $Sql
    }

    & $script:PsqlPath `
        @formatArgs `
        -h $PgHost `
        -p $Port `
        -U $User `
        -d $Database `
        -c $wrappedSql

    if ($LASTEXITCODE -ne 0) {
        throw "psql failed while executing query."
    }
}

function Write-Section {
    param([string]$Title)

    Write-Host ""
    Write-Host ("=" * 80)
    Write-Host $Title
    Write-Host ("=" * 80)
}

$script:PsqlPath = Find-Psql

$previousPassword = $null
$hadPasswordVar = Test-Path Env:PGPASSWORD
if ($hadPasswordVar) {
    $previousPassword = $env:PGPASSWORD
}

try {
    if ($PSBoundParameters.ContainsKey("Password")) {
        $env:PGPASSWORD = $Password
    }

    Write-Host "Using psql: $PsqlPath"
    Write-Host "Connecting to $PgHost`:$Port / database=$Database / user=$User"

    Write-Section "Databases And Connection Counts"
    Invoke-PsqlQuery @"
SELECT
    datname,
    numbackends,
    xact_commit,
    xact_rollback,
    blks_read,
    blks_hit
FROM pg_stat_database
ORDER BY datname;
"@

    Write-Section "Active Queries"
    Invoke-PsqlQuery @"
SELECT
    pid,
    usename,
    datname,
    application_name,
    client_addr,
    wait_event_type,
    wait_event,
    state,
    now() - query_start AS duration,
    query_start,
    LEFT(query, 400) AS query
FROM pg_stat_activity
WHERE state <> 'idle'
ORDER BY query_start NULLS LAST;
"@

    Write-Section "Long-Running Active Queries"
    Invoke-PsqlQuery @"
SELECT
    pid,
    usename,
    datname,
    now() - query_start AS duration,
    wait_event_type,
    wait_event,
    LEFT(query, 400) AS query
FROM pg_stat_activity
WHERE state = 'active'
ORDER BY duration DESC NULLS LAST;
"@

    if ($IncludeIdle) {
        Write-Section "Idle Connections"
        Invoke-PsqlQuery @"
SELECT
    pid,
    usename,
    datname,
    application_name,
    client_addr,
    state,
    backend_start,
    state_change
FROM pg_stat_activity
WHERE state = 'idle'
ORDER BY backend_start;
"@
    }

    Write-Section "Connection State Summary"
    Invoke-PsqlQuery @"
SELECT
    COALESCE(datname, '(none)') AS datname,
    COALESCE(state, '(none)') AS state,
    COUNT(*) AS connections
FROM pg_stat_activity
GROUP BY datname, state
ORDER BY datname, state;
"@

    if ($IncludeAllBackends) {
        Write-Section "All Backend Types"
        Invoke-PsqlQuery @"
SELECT
    pid,
    backend_type,
    datname,
    usename,
    application_name,
    client_addr,
    state
FROM pg_stat_activity
ORDER BY backend_type, pid;
"@
    }
}
finally {
    if ($PSBoundParameters.ContainsKey("Password")) {
        if ($hadPasswordVar) {
            $env:PGPASSWORD = $previousPassword
        }
        else {
            Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        }
    }
}
