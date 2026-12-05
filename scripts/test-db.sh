#!/usr/bin/env bash
# Run the Django tests against throwaway database containers (Podman or Docker).
#
#   scripts/test-db.sh [postgres|mariadb|sqlite|all] [manage.py test args...]
#   scripts/test-db.sh down            # remove the test containers
#
# Containers use fixed, test-only credentials and bind to 127.0.0.1 only.
# PostgreSQL is the production target; MariaDB 11.8 LTS is the newest release
# Django 5.2 supports. SQLite is a quick smoke run and hides locking and
# constraint problems, so it is not enough on its own.
set -euo pipefail

ENGINE="${1:-postgres}"
shift || true

RUNTIME="${CONTAINER_RUNTIME:-$(command -v podman || command -v docker || true)}"
PYTHON="${PYTHON:-python}"
PG_IMAGE="${PG_IMAGE:-docker.io/library/postgres:17}"
MARIADB_IMAGE="${MARIADB_IMAGE:-docker.io/library/mariadb:11.8}"
PG_PORT="${PG_PORT:-5433}"
MARIADB_PORT="${MARIADB_PORT:-3307}"

need_runtime() {
    [ -n "$RUNTIME" ] || { echo "Podman or Docker is required for $ENGINE." >&2; exit 1; }
}

start_postgres() {
    need_runtime
    "$RUNTIME" container exists djangora-test-pg 2>/dev/null || "$RUNTIME" inspect djangora-test-pg >/dev/null 2>&1 ||
        "$RUNTIME" run -d --name djangora-test-pg -p "127.0.0.1:$PG_PORT:5432" \
            -e POSTGRES_USER=djangora -e POSTGRES_PASSWORD=testpass -e POSTGRES_DB=djangora "$PG_IMAGE" >/dev/null
    "$RUNTIME" start djangora-test-pg >/dev/null 2>&1 || true
    until "$RUNTIME" exec djangora-test-pg pg_isready -U djangora >/dev/null 2>&1; do sleep 1; done
    "$RUNTIME" exec djangora-test-pg psql -U djangora -c "ALTER USER djangora CREATEDB" >/dev/null
}

start_mariadb() {
    need_runtime
    "$RUNTIME" inspect djangora-test-mariadb >/dev/null 2>&1 ||
        "$RUNTIME" run -d --name djangora-test-mariadb -p "127.0.0.1:$MARIADB_PORT:3306" \
            -e MARIADB_ROOT_PASSWORD=testroot -e MARIADB_DATABASE=djangora \
            -e MARIADB_USER=djangora -e MARIADB_PASSWORD=testpass "$MARIADB_IMAGE" >/dev/null
    "$RUNTIME" start djangora-test-mariadb >/dev/null 2>&1 || true
    until "$RUNTIME" exec djangora-test-mariadb mariadb -uroot -ptestroot -e "SELECT 1" >/dev/null 2>&1; do sleep 1; done
    # Django creates and drops its own test_ database.
    "$RUNTIME" exec djangora-test-mariadb mariadb -uroot -ptestroot \
        -e "GRANT ALL ON *.* TO 'djangora'@'%'; FLUSH PRIVILEGES;" >/dev/null
}

run_tests() {
    echo "== Tests on $1 =="
    "$PYTHON" manage.py test --noinput "${@:2}"
}

case "$ENGINE" in
    down)
        need_runtime
        "$RUNTIME" rm -f djangora-test-pg djangora-test-mariadb 2>/dev/null || true
        ;;
    postgres)
        start_postgres
        DATABASE_URL="postgres://djangora:testpass@127.0.0.1:$PG_PORT/djangora" run_tests postgres "$@"
        ;;
    mariadb)
        start_mariadb
        DATABASE_URL="mysql://djangora:testpass@127.0.0.1:$MARIADB_PORT/djangora" run_tests mariadb "$@"
        ;;
    sqlite)
        env -u DATABASE_URL "$PYTHON" manage.py test --noinput "$@"
        ;;
    all)
        "$0" postgres "$@"
        "$0" mariadb "$@"
        "$0" sqlite "$@"
        ;;
    *)
        echo "Usage: $0 [postgres|mariadb|sqlite|all|down] [manage.py test args...]" >&2
        exit 2
        ;;
esac
