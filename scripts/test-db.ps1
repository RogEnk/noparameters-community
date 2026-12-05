<#
.SYNOPSIS
Run the Django tests against throwaway database containers (Podman or Docker).

.EXAMPLE
scripts\test-db.ps1 postgres apps.donations
scripts\test-db.ps1 all
scripts\test-db.ps1 down

Containers use fixed, test-only credentials and bind to 127.0.0.1 only.
PostgreSQL is the production target; MariaDB 11.8 LTS is the newest release
Django 5.2 supports. SQLite is a quick smoke run and hides locking and
constraint problems, so it is not enough on its own.
Set $env:PYTHON to use a specific interpreter (for example a virtualenv).
#>
param(
    [ValidateSet("postgres", "mariadb", "sqlite", "all", "down")]
    [string]$Engine = "postgres",
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$TestArgs
)

$ErrorActionPreference = "Continue"
$python = if ($env:PYTHON) { $env:PYTHON } else { "python" }
$runtime = if ($env:CONTAINER_RUNTIME) { $env:CONTAINER_RUNTIME }
           elseif (Get-Command podman -ErrorAction SilentlyContinue) { "podman" }
           elseif (Get-Command docker -ErrorAction SilentlyContinue) { "docker" }
$pgImage = if ($env:PG_IMAGE) { $env:PG_IMAGE } else { "docker.io/library/postgres:17" }
$mariaImage = if ($env:MARIADB_IMAGE) { $env:MARIADB_IMAGE } else { "docker.io/library/mariadb:11.8" }
$pgPort = if ($env:PG_PORT) { $env:PG_PORT } else { "5433" }
$mariaPort = if ($env:MARIADB_PORT) { $env:MARIADB_PORT } else { "3307" }

function Assert-Runtime {
    if (-not $runtime) { throw "Podman or Docker is required for $Engine." }
}

function Test-Container($name) {
    & $runtime inspect $name *> $null
    return $LASTEXITCODE -eq 0
}

function Wait-For($name, [string[]]$probe) {
    do { Start-Sleep 1; & $runtime exec $name @probe *> $null } until ($LASTEXITCODE -eq 0)
}

function Start-Postgres {
    Assert-Runtime
    if (-not (Test-Container djangora-test-pg)) {
        & $runtime run -d --name djangora-test-pg -p "127.0.0.1:${pgPort}:5432" `
            -e POSTGRES_USER=djangora -e POSTGRES_PASSWORD=testpass -e POSTGRES_DB=djangora $pgImage | Out-Null
    }
    & $runtime start djangora-test-pg *> $null
    Wait-For djangora-test-pg @("pg_isready", "-U", "djangora")
    & $runtime exec djangora-test-pg psql -U djangora -c "ALTER USER djangora CREATEDB" | Out-Null
}

function Start-MariaDb {
    Assert-Runtime
    if (-not (Test-Container djangora-test-mariadb)) {
        & $runtime run -d --name djangora-test-mariadb -p "127.0.0.1:${mariaPort}:3306" `
            -e MARIADB_ROOT_PASSWORD=testroot -e MARIADB_DATABASE=djangora `
            -e MARIADB_USER=djangora -e MARIADB_PASSWORD=testpass $mariaImage | Out-Null
    }
    & $runtime start djangora-test-mariadb *> $null
    Wait-For djangora-test-mariadb @("mariadb", "-uroot", "-ptestroot", "-e", "SELECT 1")
    # Django creates and drops its own test_ database.
    & $runtime exec djangora-test-mariadb mariadb -uroot -ptestroot `
        -e "GRANT ALL ON *.* TO 'djangora'@'%'; FLUSH PRIVILEGES;" | Out-Null
}

function Invoke-Tests($label, $url) {
    Write-Host "== Tests on $label =="
    if ($url) { $env:DATABASE_URL = $url } else { Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue }
    & $python manage.py test --noinput @TestArgs | Out-Host
    return [int]$LASTEXITCODE
}

$failed = 0
switch ($Engine) {
    "down" { Assert-Runtime; & $runtime rm -f djangora-test-pg djangora-test-mariadb *> $null }
    "postgres" { Start-Postgres; $failed = Invoke-Tests postgres "postgres://djangora:testpass@127.0.0.1:$pgPort/djangora" }
    "mariadb" { Start-MariaDb; $failed = Invoke-Tests mariadb "mysql://djangora:testpass@127.0.0.1:$mariaPort/djangora" }
    "sqlite" { $failed = Invoke-Tests sqlite $null }
    "all" {
        Start-Postgres; Start-MariaDb
        foreach ($run in @(@("postgres", "postgres://djangora:testpass@127.0.0.1:$pgPort/djangora"),
                           @("mariadb", "mysql://djangora:testpass@127.0.0.1:$mariaPort/djangora"),
                           @("sqlite", $null))) {
            if ((Invoke-Tests $run[0] $run[1]) -ne 0) { $failed = 1 }
        }
    }
}
exit $failed
