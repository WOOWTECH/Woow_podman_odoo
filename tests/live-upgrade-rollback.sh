#!/usr/bin/env bash
# tests/live-upgrade-rollback.sh: a failed upgrade really goes back, on a real, disposable host (CI). It
# installs and upgrades Odoo, so it refuses to run where Woow Odoo is already configured.
#
#   WOOW_DISPOSABLE_HOST=1 tests/live-upgrade-rollback.sh <older checkout>
#       A host of the older release, with Live Chat AI, a small addon of its own, a partner and an
#       attachment, runs `scripts/upgrade.sh --update-modules` of this checkout three times:
#       1. the update of the host's own addon fails, after Live Chat AI has already been updated
#       2. every module is updated, but the final check fails (the addons directory has another owner)
#       3. nothing is wrong
#       After 1 and 2 the older release, its module versions and the data must be back; 3 must succeed.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
ENV_FILE=$HOME/.config/odoo18/odoo18.env
PACKAGE_DIR=$HOME/.config/odoo18/package-dir
MANIFEST=$HOME/.local/state/woow-quadlet/odoo18/manifest
ADDONS=$HOME/.local/share/odoo18/addons
BACKUPS=$HOME/.local/share/woow-backups/odoo18
URL=http://127.0.0.1:18069
SHIPPED=im_livechat_ai                 # a module whose version differs between the two releases
BETWEEN=woow_rollback_between          # Odoo commits a module's new version when the next one is loaded
PROBE=woow_rollback_probe              # the addon whose update fails
[[ ${WOOW_DISPOSABLE_HOST:-} == 1 ]] || { echo 'set WOOW_DISPOSABLE_HOST=1 on a throwaway host' >&2; exit 2; }
[[ ! -e $ENV_FILE ]] || { echo "Woow Odoo is already configured here ($ENV_FILE)" >&2; exit 2; }
[[ -x ${1:-}/scripts/install.sh ]] || { sed -n '2,12p' "$0"; exit 2; }
OLD=$(cd "$1" && pwd -P)

WORK=$(mktemp -d)
LOG=$WORK/upgrade.log
say() { printf 'upgrade-rollback: [%s s] %s\n' "$SECONDS" "$*"; }
fail() { say "FAIL: $*"; exit 1; }
# Unit states and logs only: tests/smoke.sh (A5) checks that these logs hold no password.
finish() {
  local status=$?
  if ((status != 0)); then
    say "stopped with status $status"
    podman ps -a --format '{{.Names}} {{.Status}}' || true
    if [[ -f $LOG ]]; then echo '--- upgrade.sh, warnings and errors'; grep -aE '^FAIL |WARNING: |ERROR: ' "$LOG" | tail -n 40 || true; fi
    echo '--- first database'; tail -n 60 "$HOME"/.local/state/woow-quadlet/odoo18/bootstrap/*.log 2>/dev/null || true
    echo '--- odoo-db.service'; journalctl --user -u odoo-db.service -n 40 --no-pager || true
    echo '--- odoo.service'; journalctl --user -u odoo.service -n 80 --no-pager || true
  fi
  rm -rf -- "$WORK"
}
trap finish EXIT
expect() { [[ $2 == "$3" ]] || fail "$1: got '$2', expected '$3'"; }
logged() { grep -qaF -- "$1" "$LOG" || fail "upgrade.sh did not say: $1"; }
sql() { podman exec odoo18-db psql -X -U odoo -d "$1" -v ON_ERROR_STOP=1 -Atqc "$2"; }
api() { "$REPO/tests/live-api.py" "$1" --database odoo --admin-login admin --password-secret odoo18-odoo-admin-password --url "$URL"; }

# ---- what the host looks like ------------------------------------------------------------------------
version() { sql odoo "SELECT latest_version FROM ir_module_module WHERE name = '$1' AND state = 'installed'"; }
modules() {
  sql odoo "SELECT string_agg(name || ':' || state || ':' || coalesce(latest_version, ''), ' ' ORDER BY name)
    FROM ir_module_module WHERE state NOT IN ('uninstalled', 'uninstallable')"
}
probe_value() { sql odoo "SELECT value FROM ir_config_parameter WHERE key = '$PROBE.release'"; }
login_code() { curl -s -o /dev/null -w '%{http_code}' -m 60 "$URL/web/login" || true; }
# None before the first upgrade: the directory does not exist yet.
archives() { [[ ! -d $BACKUPS ]] || find "$BACKUPS" -maxdepth 1 -type f -name 'odoo18-*.tar' -printf '%f\n' | LC_ALL=C sort; }
# The directory of downloaded modules that the running container has.
mounted() { podman inspect --format '{{range .Mounts}}{{if eq .Destination "/opt/woow/public-addons"}}{{.Source}}{{end}}{{end}}' odoo18-web; }
# locked <checkout> <module>: the version that release ships
locked() {
  python3 -c 'import json, sys
print(next(s["modules"][sys.argv[2]]["version"] for s in json.load(open(sys.argv[1]))["sources"] if sys.argv[2] in s["modules"]))' \
    "$1/config/woow-addons.lock.json" "$2"
}
# archived <archive> <module>: the module's version in the database dump of a backup. Filtered inside the
# container, because a long `podman exec` output can lose its end on podman 4.9.
# shellcheck disable=SC2016 # expanded by the sh and the awk in the container
archived() {
  tar -xOf "$BACKUPS/$1" --wildcards '*/databases/odoo.dump' | podman exec -i odoo18-db sh -ec '
    trap "rm -f -- /tmp/rollback-test.dump" EXIT
    cat >/tmp/rollback-test.dump
    pg_restore --data-only --table=ir_module_module --file=- /tmp/rollback-test.dump | awk -F "\t" -v module="$1" "$2"' _ "$2" '
    /^COPY public\.ir_module_module \(/ {
      gsub(/^[^(]*\(|\).*$/, ""); count = split($0, column, ", ")
      for (i = 1; i <= count; i++) at[column[i]] = i
      rows = 1; next
    }
    /^\\\.$/ { rows = 0 }
    rows && $at["name"] == module { print $at["latest_version"] }'
}

# ---- the host's own addons ---------------------------------------------------------------------------
# addon <name> <depends on> <version> [field]: one system parameter; a wrong field name makes its update fail
addon() {
  local dir=$ADDONS/$1
  mkdir -p "$dir"
  : >"$dir/__init__.py"
  printf '{"name": "%s", "version": "%s", "depends": ["%s"], "data": ["data.xml"], "license": "LGPL-3"}\n' "$1" "$3" "$2" >"$dir/__manifest__.py"
  cat >"$dir/data.xml" <<XML
<odoo>
    <record id="release" model="ir.config_parameter">
        <field name="key">$1.release</field>
        <field name="${4:-value}">$3</field>
    </record>
</odoo>
XML
  chmod -R a+rX "$dir"
}

# ---- one upgrade ---------------------------------------------------------------------------------------
# upgrade: runs upgrade.sh, its status in UPGRADE_STATUS and the names of the archives it made in MADE
upgrade() {
  local before
  before=$(archives) UPGRADE_STATUS=0
  "$REPO/scripts/upgrade.sh" --update-modules 2>&1 | tee "$LOG" || UPGRADE_STATUS=$?
  mapfile -t MADE < <(comm -13 <(printf '%s\n' "$before") <(archives))
}

# went_back <what failed>: the older release is running again with its own modules and data
went_back() {
  local archive
  ((UPGRADE_STATUS != 0)) || fail "$1, but upgrade.sh ended with status 0"
  logged 'upgrade failed and was rolled back; the previous version is running again'
  expect 'checkout after the rollback' "$(cat "$PACKAGE_DIR")" "$OLD"
  cmp -s "$WORK/manifest" "$MANIFEST" || fail 'the list of installed files is not the older one'
  sha256sum --quiet -c "$WORK/manifest" || fail 'an installed unit is not the older one'
  expect 'downloaded modules of the running Odoo' "$(mounted)" "$OLD_MOUNT"

  # Both backups are there and readable. The second one holds what the rollback replaced: the newer
  # module proves that the upgrade had really changed the database before it failed.
  expect 'number of new archives' "${#MADE[@]}" 2
  for archive in "${MADE[@]}"; do
    (cd "$BACKUPS" && sha256sum --quiet -c "$archive.sha256") || fail "$archive is damaged"
  done
  logged "pre-upgrade backup: $BACKUPS/${MADE[0]}"
  logged "pre-restore archive: $BACKUPS/${MADE[1]}"
  expect "$SHIPPED in the pre-upgrade archive" "$(archived "${MADE[0]}" "$SHIPPED")" "$OLD_VERSION"
  expect "$SHIPPED in the pre-restore archive" "$(archived "${MADE[1]}" "$SHIPPED")" "$NEW_VERSION"

  expect 'modules after the rollback' "$(modules)" "$OLD_MODULES"
  expect 'value of the own addon after the rollback' "$(probe_value)" 18.0.1.0.0
  api verify || fail 'the partner or the attachment is not intact'
  expect 'the login page' "$(login_code)" 200
  say "$1: the older release, its modules and the data are back"
}

# ---- the older release -----------------------------------------------------------------------------------
OLD_VERSION=$(locked "$OLD" "$SHIPPED")
NEW_VERSION=$(locked "$REPO" "$SHIPPED")
[[ $OLD_VERSION != "$NEW_VERSION" ]] || fail "both releases ship $SHIPPED $OLD_VERSION: this test needs a module that changes"
"$OLD/scripts/install.sh" --accept-defaults || fail 'the older release does not install'
addon "$BETWEEN" "$SHIPPED" 18.0.1.0.0
addon "$PROBE" "$BETWEEN" 18.0.1.0.0
podman exec odoo18-web odoo -c /etc/odoo/odoo.conf -d odoo -i "$PROBE" --without-demo=all --stop-after-init --no-http \
  || fail 'the modules cannot be installed on the older release'
systemctl --user restart odoo.service
for _ in $(seq 60); do [[ $(login_code) != 200 ]] || break; sleep 5; done
expect 'the login page of the older release' "$(login_code)" 200
expect "$SHIPPED of the older release" "$(version "$SHIPPED")" "$OLD_VERSION"
expect 'the own addon' "$(version "$PROBE")" 18.0.1.0.0
api seed || fail 'the partner and the attachment cannot be created'
api verify || fail 'the partner and the attachment cannot be read'
expect 'checkout of the older release' "$(cat "$PACKAGE_DIR")" "$OLD"
cp "$MANIFEST" "$WORK/manifest"
sha256sum --quiet -c "$WORK/manifest" || fail 'the list of installed files does not match the files'
OLD_MODULES=$(modules)
OLD_MOUNT=$(mounted)
say 'the older release is installed, with its own addon and data'

# ---- 1. a module update fails ---------------------------------------------------------------------------
addon "$BETWEEN" "$SHIPPED" 18.0.2.0.0
addon "$PROBE" "$BETWEEN" 18.0.2.0.0 no_such_field
upgrade
logged "Invalid field 'no_such_field'"
logged 'module update failed for odoo'
went_back 'a module update failed'

# ---- 2. the final check fails ------------------------------------------------------------------------------
addon "$PROBE" "$BETWEEN" 18.0.2.0.0
# Owned by the Odoo user of the container: a usual mistake on a rootless host. Odoo can still read it.
podman unshare chown 100:101 "$ADDONS"
upgrade
podman unshare chown 0:0 "$ADDONS"
expect 'failed checks' "$(grep -a '^FAIL ' "$LOG" | cut -c1-7)" 'FAIL A9'
went_back 'the final check failed'

# ---- 3. nothing is wrong --------------------------------------------------------------------------------
upgrade
expect 'status of the last upgrade' "$UPGRADE_STATUS" 0
expect 'number of new archives' "${#MADE[@]}" 1
expect 'checkout after the upgrade' "$(cat "$PACKAGE_DIR")" "$REPO"
[[ $(mounted) != "$OLD_MOUNT" ]] || fail 'Odoo still has the downloaded modules of the older release'
expect "$SHIPPED after the upgrade" "$(version "$SHIPPED")" "$NEW_VERSION"
expect 'the own addon after the upgrade' "$(version "$PROBE") $(probe_value)" '18.0.2.0.0 18.0.2.0.0'
expect 'unfinished modules' "$(sql odoo "SELECT count(*) FROM ir_module_module WHERE state IN ('to install', 'to upgrade', 'to remove')")" 0
api verify || fail 'the data did not survive the upgrade'
expect 'the login page' "$(login_code)" 200
say 'the same upgrade succeeds once nothing is wrong'
say ok
