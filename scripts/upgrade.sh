#!/usr/bin/env bash
# scripts/upgrade.sh: upgrade Woow Odoo 18 to the images pinned in this checkout, with automatic
# rollback of the units when the upgrade fails.
#
#   From a new checkout (keep the old one for rollback) run scripts/upgrade.sh [--update-modules] [--no-backup]
#
#   --update-modules   after the upgrade, run `odoo -u all --stop-after-init` for every database.
#                      Off by default: it rewrites module data and takes minutes per database.
#
# Steps: backup -> save the installed units -> scripts/install.sh (pulls the new pinned images before
# any unit changes) -> ALTER EXTENSION vector UPDATE where pgvector is installed -> optional module
# update -> tests/smoke.sh. When any of them fails, the saved units are put back and Odoo is restarted
# on the previous images and modules. When the module update had already begun, the databases and files
# are put back from the pre-upgrade backup too (scripts/restore.sh first saves the state it replaces).
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=common.sh
. "$REPO/scripts/common.sh"
# shellcheck source=odoo-helpers.sh
. "$REPO/scripts/odoo-helpers.sh"

update_modules=0 no_backup=0 update_started=0 update_failed=0
while (($#)); do
  case $1 in
    --update-modules) update_modules=1 ;;
    --no-backup) no_backup=1 ;;
    -h | --help) sed -n '2,14p' "$0"; exit 0 ;;
    *) ql_die "unknown option $1 (see --help)" ;;
  esac
  shift
done
ql_preflight "$PODMAN_MIN"
[[ -f $ENV_FILE ]] || ql_die "$ENV_FILE does not exist: run scripts/install.sh first"
app_env_load
ql_lock "$APP"
snap=$(app_new_backup_dir upgrade)
data=''
if ((no_backup == 0)); then
  data=$("$REPO/scripts/backup.sh") || ql_die "backup failed; nothing was changed"
  ql_info "pre-upgrade backup: $data"
fi
app_snapshot "$snap/units"
podman inspect --format '{{.Name}} {{.ImageName}} {{.Image}}' odoo18-db odoo18-web >"$snap/images.txt" 2>/dev/null || true

if ODOO_UPGRADE_AUTHORIZED=1 "$REPO/scripts/install.sh" --no-smoke; then
  # pgvector keeps the extension version of the database it was created in: bring each one forward.
  while IFS= read -r db; do
    [[ -n $db ]] || continue
    actor=odoo
    [[ $(ql_env_get WOOW_ODOO_TENANT_CLOUD False) != True ]] || actor=postgres
    if [[ $(podman exec odoo18-db psql -X -U "$actor" -d "$db" -Atqc "SELECT 1 FROM pg_extension WHERE extname = 'vector'" 2>/dev/null) == 1 ]]; then
      podman exec odoo18-db psql -X -q -v ON_ERROR_STOP=1 -U "$actor" -d "$db" -c 'ALTER EXTENSION vector UPDATE' >/dev/null \
        && ql_info "pgvector updated in $db"
    fi
  done < <(odoo_databases || true)
  if ((update_modules)) && [[ $(ql_env_get WOOW_ODOO_TENANT_CLOUD False) != True ]]; then
    while IFS= read -r db; do
      [[ -n $db ]] || continue
      ql_info "updating modules in $db (this takes a while)"
      update_started=1
      podman exec odoo18-web odoo -c /etc/odoo/odoo.conf -d "$db" -u all --stop-after-init --no-http \
        || { ql_warn "module update failed for $db; see the lines above"; update_failed=1; break; }
    done < <(odoo_databases || true)
    if ((update_failed == 0)); then
      systemctl --user restart odoo.service && ql_wait_container_healthy odoo18-web 600 || update_failed=1
    fi
  fi
  if ((update_failed == 0)) && "$REPO/tests/smoke.sh" && odoo_record_package_dir; then
    ql_info "upgrade complete (unit snapshot: $snap)"
    exit 0
  fi
fi

ql_warn "upgrade failed; rolling back to the units saved in $snap/units"
app_snapshot_restore "$snap/units" || ql_die "rollback failed: no usable snapshot. Inspect $snap and journalctl --user -u odoo.service"
systemctl --user restart odoo-db.service odoo.service || true
if [[ -f $HOME/.config/containers/systemd/odoo-gateway.container ]]; then
  systemctl --user start odoo-gateway.service || true
fi
# The units are the previous ones again, but Odoo commits module by module: the databases may already
# belong to the new version. restore.sh needs the previous units, so it runs only now, and only once the
# database that was restarted above accepts connections again.
data_state=''
if ((update_started)); then
  if [[ -n $data ]]; then
    ql_warn "the module update had already changed the databases; putting back the pre-upgrade backup"
    if ! ql_wait_container_healthy odoo18-db 180 || ! "$REPO/scripts/restore.sh" --archive "$data" --confirm-restore "$APP"; then
      ql_die "the units were rolled back, but the databases were not: they may still hold the new version. When odoo18-db is healthy, run from the previous checkout: scripts/restore.sh --archive $data --confirm-restore $APP"
    fi
  else
    data_state='. The databases were NOT put back: the module update had already changed them and no backup was taken (--no-backup)'
  fi
fi
if ql_wait_container_healthy odoo18-web 300 && "$REPO/tests/smoke.sh" --quick; then
  url=http://$(app_local_host "$(ql_env_get WOOW_ODOO_BIND)"):$(ql_env_get WOOW_ODOO_PORT) closed=''
  while IFS= read -r db; do
    [[ -z $db ]] || odoo_login_page_ok "$url" "$db" || closed+=" $db"
  done <<<"$(odoo_served_databases)"
  if [[ -n $closed ]]; then
    ql_die "upgrade failed; the previous version is running again, but the login page of these databases does not open:$closed$data_state. If it did not open before the upgrade either, see Upgrade in the README"
  fi
  [[ -z $data_state ]] || ql_die "upgrade failed; the previous version is running again and the login pages open$data_state"
  ql_die "upgrade failed and was rolled back; the previous version is running again"
fi
if [[ -n $data ]]; then
  ql_die "upgrade failed and the rollback is unhealthy too. Restore data with: scripts/restore.sh --archive $data --confirm-restore $APP"
fi
ql_die "upgrade failed and the rollback is unhealthy too; see: journalctl --user -u odoo.service -n 100${data_state:-. No backup was taken (--no-backup)}"
