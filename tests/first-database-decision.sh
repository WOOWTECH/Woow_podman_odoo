#!/usr/bin/env bash
# When install.sh creates the first database: the real decision with controlled PostgreSQL answers.
# tests/live-first-database.sh runs the creation itself on a disposable host.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=../scripts/odoo-helpers.sh
. "$REPO/scripts/odoo-helpers.sh"
ql_die() { echo "DIE $*"; exit 1; }
ql_info() { :; }
ql_env_get() { [[ $1 == WOOW_ODOO_DB_FILTER ]] && printf '%s' "$fake_filter" || printf '%s' "${2:-}"; }
odoo_create_first_database() { echo "CREATE $1"; }
podman() {
  case "$*" in
    *'SELECT datname'*) printf '%s' "$fake_dbs" ;;
    *ir_module_module*) printf '%s' "$fake_state" ;;
  esac
}
fails=0
expect() { # expect <name> <pattern> <databases> <filter> [module state]
  local got
  fake_dbs=$3 fake_filter=$4 fake_state=${5:-base:installed,web:installed}
  got=$(odoo_ensure_first_database odoo) || true
  # shellcheck disable=SC2053 # the pattern is a glob
  if [[ $got == $2 ]]; then echo "ok   $1"; else echo "FAIL $1: $got"; fails=1; fi
}
expect 'an empty cluster gets the database' 'CREATE odoo' '' '^odoo$'
expect 'an empty cluster without a filter gets it too' 'CREATE odoo' '' ''
expect 'an existing database is kept' '' $'odoo\nshop' '^odoo$'
expect 'a half-installed database is left alone' 'DIE *manual recovery*' odoo '^odoo$' 'base:to install'
expect 'nothing is added beside other databases' 'DIE *already has databases (shop test) but not odoo*' $'shop\ntest' '^odoo$'
expect 'a filter that would hide the new database is refused' 'DIE *would hide*' '' '^shop$'
grep -qF "NOT IN ('postgres', '\$ODOO_FIRST_DB_STAGE')" "$REPO/scripts/odoo-helpers.sh" \
  || { echo 'FAIL an unfinished first database is listed as a database'; fails=1; }
((fails == 0))
