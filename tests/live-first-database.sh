#!/usr/bin/env bash
# tests/live-first-database.sh: the installer on a real, disposable host (CI). It installs, kills and
# removes Odoo, so it refuses to run where Woow Odoo is already configured.
#
#   WOOW_DISPOSABLE_HOST=1 tests/live-first-database.sh fresh
#       killed while the first database is created -> run again -> login page, sign-in, modules and
#       Taiwan defaults -> run again: nothing changes -> settings lost but data kept: refused, untouched
#   WOOW_DISPOSABLE_HOST=1 tests/live-first-database.sh upgrade <older checkout>
#       a host installed by the older release, with a database made by hand, is upgraded: the same
#       database, the database manager still open, nothing created
#   WOOW_DISPOSABLE_HOST=1 tests/live-first-database.sh nodb <older checkout>
#       a host installed by the older release without any database is upgraded while /web/health is
#       asked every half second: the smoke test's probe database is gone and Odoo still answers 200
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
ENV_FILE=$HOME/.config/odoo18/odoo18.env
URL=http://127.0.0.1:18069
[[ ${WOOW_DISPOSABLE_HOST:-} == 1 ]] || { echo 'set WOOW_DISPOSABLE_HOST=1 on a throwaway host' >&2; exit 2; }
[[ ! -e $ENV_FILE ]] || { echo "Woow Odoo is already configured here ($ENV_FILE)" >&2; exit 2; }

say() { printf 'first-database: %s\n' "$*"; }
fail() {
  say "FAIL: $*"
  tail -n 60 "$HOME"/.local/state/woow-quadlet/odoo18/bootstrap/*.log 2>/dev/null || true
  journalctl --user -u odoo.service -n 40 --no-pager 2>/dev/null || true
  exit 1
}
expect() { [[ $2 == "$3" ]] || fail "$1: got '$2', expected '$3'"; }
sql() { podman exec odoo18-db psql -X -U odoo -d "$1" -v ON_ERROR_STOP=1 -Atqc "$2"; }
databases() { sql postgres "SELECT string_agg(datname, ' ' ORDER BY datname) FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'"; }
manager() { curl -fsSL -m 60 "$URL/web/login" | grep /web/database/manager >/dev/null && echo open || echo closed; }

fresh() {
  local began wanted created log front
  log=$(mktemp)
  setsid "$REPO/scripts/install.sh" --accept-defaults >"$log" 2>&1 &
  local pid=$! deadline=$((SECONDS + 900))
  until [[ $(sql woow_first_setup "SELECT count(*) > 3 FROM ir_module_module WHERE state = 'installed'" 2>/dev/null || true) == t ]]; do
    kill -0 "$pid" 2>/dev/null || { cat "$log"; fail 'install.sh ended before it created the database'; }
    ((SECONDS < deadline)) || { cat "$log"; fail 'no module was installed in time'; }
    sleep 1
  done
  kill -KILL -- "-$pid"; wait "$pid" 2>/dev/null || true
  expect 'databases of an interrupted install' "$(databases)" woow_first_setup
  say 'killed while creating: only the unfinished database exists'

  began=$SECONDS
  "$REPO/scripts/install.sh" || fail 'the second install.sh failed'
  say "installed after $((SECONDS - began)) s"
  expect databases "$(databases)" odoo
  front=$(curl -fsSL -m 60 -o /dev/null -w '%{url_effective}' "$URL/")
  expect 'where / leads' "${front%%\?*}" "$URL/web/login"
  expect 'database manager on the login page' "$(manager)" closed
  "$REPO/tests/live-api.py" login --database odoo --admin-login admin --password-secret odoo18-odoo-admin-password --url "$URL" \
    || fail 'the administrator cannot sign in'
  expect 'the password admin' "$(python3 -c 'import sys, xmlrpc.client
print(xmlrpc.client.ServerProxy(sys.argv[1] + "/xmlrpc/2/common").authenticate("odoo", "admin", "admin", {}))' "$URL")" False
  expect administrator "$(sql odoo "SELECT u.login, p.lang, p.tz FROM res_users u JOIN res_partner p ON p.id = u.partner_id WHERE u.id = 2")" 'admin|zh_TW|Asia/Taipei'
  expect company "$(sql odoo "SELECT n.code, c.name FROM res_company o JOIN res_partner p ON p.id = o.partner_id
    JOIN res_country n ON n.id = p.country_id JOIN res_currency c ON c.id = o.currency_id")" 'TW|TWD'
  wanted=$(python3 -c 'import json, sys; print(" ".join(sorted(["base", "web", *json.load(open(sys.argv[1]))["install"]])))' "$REPO/config/woow-addons.lock.json")
  expect modules "$(sql odoo "SELECT string_agg(name, ' ' ORDER BY name COLLATE \"C\") FROM ir_module_module
    WHERE state = 'installed' AND name = ANY(string_to_array('$wanted', ' '))")" "$wanted"
  # A new database starts as Odoo 18 itself does: the downloaded modules wait in Apps.
  shipped=$(python3 -c 'import json, sys; print(" ".join(sorted(n for s in json.load(open(sys.argv[1]))["sources"] for n in s["modules"])))' "$REPO/config/woow-addons.lock.json")
  expect 'WoowTech modules offered in Apps' "$(sql odoo "SELECT string_agg(name, ' ' ORDER BY name COLLATE \"C\") FROM ir_module_module
    WHERE state = 'uninstalled' AND name = ANY(string_to_array('$shipped', ' '))")" "$shipped"
  # Apps lists a downloaded module by its Traditional Chinese name before it is installed, when its own
  # zh_TW.po translates the name.
  named=$(cd "$HOME"/.local/share/odoo18/woow-addons/*/ && grep -l 'ir.module.module,shortdesc:base.module_' -- */i18n/zh_TW.po | cut -d/ -f1 | sort | tr '\n' ' ' | sed 's/ $//')
  [[ $(wc -w <<<"$named") -ge 6 ]] || fail "only these downloaded modules translate their name: $named"
  expect 'downloaded modules listed by their Chinese name' "$(sql odoo "SELECT string_agg(name, ' ' ORDER BY name COLLATE \"C\") FROM ir_module_module
    WHERE name = ANY(string_to_array('$shipped', ' ')) AND coalesce(shortdesc->>'zh_TW', '') <> ''")" "$named"
  expect 'modules installed that Odoo itself does not start with' "$(sql odoo "SELECT count(*) FROM ir_module_module
    WHERE state = 'installed' AND (name LIKE 'woow%' OR name IN ('mail', 'im_livechat', 'portal', 'mail_fetchmail_durable'))")" 0
  expect 'demo data or unfinished modules' "$(sql odoo "SELECT count(*) FROM ir_module_module WHERE demo OR state IN ('to install', 'to upgrade')")" 0
  say 'login page, sign-in, modules and Taiwan defaults are right'

  created=$(sql postgres "SELECT oid FROM pg_database WHERE datname = 'odoo'")
  began=$(podman inspect --format '{{.State.StartedAt}}' odoo18-web)
  "$REPO/scripts/install.sh" || fail 'the third install.sh failed'
  expect 'database after another run' "$(sql postgres "SELECT oid FROM pg_database WHERE datname = 'odoo'")" "$created"
  expect 'start of Odoo after another run' "$(podman inspect --format '{{.State.StartedAt}}' odoo18-web)" "$began"
  say 'another run changed nothing'

  # The settings are gone, the volume is not, and its database has another name.
  systemctl --user stop odoo.service
  sql postgres 'ALTER DATABASE odoo RENAME TO shop'
  mv "$ENV_FILE" "$ENV_FILE.lost"
  if "$REPO/scripts/install.sh" --accept-defaults 2>"$log"; then fail 'install.sh added a database beside another one'; fi
  grep -q 'already has databases (shop) but not odoo' "$log" || { cat "$log"; fail 'the refusal does not say why'; }
  expect 'databases after the refusal' "$(databases)" shop
  sql postgres 'ALTER DATABASE shop RENAME TO odoo'
  mv "$ENV_FILE.lost" "$ENV_FILE"
  "$REPO/scripts/install.sh" || fail 'the last install.sh failed'
  say 'existing databases: nothing added, reason given'
}

upgrade() {
  local old=$1 created
  "$old/scripts/install.sh" --accept-defaults || fail 'the older release does not install'
  "$old/scripts/init-db.py" --database shop --admin-login owner@example.com --url "$URL" || fail 'init-db.py failed'
  "$REPO/tests/live-api.py" seed --database shop --admin-login owner@example.com --password-secret odoo18-shop-admin-password --url "$URL"
  created=$(sql postgres "SELECT oid FROM pg_database WHERE datname = 'shop'")
  "$REPO/scripts/upgrade.sh" || fail 'upgrade.sh failed'
  expect databases "$(databases)" shop
  expect 'the database' "$(sql postgres "SELECT oid FROM pg_database WHERE datname = 'shop'")" "$created"
  expect 'WoowTech modules installed by the upgrade' "$(sql shop "SELECT count(*) FROM ir_module_module WHERE state = 'installed' AND name LIKE 'woow%'")" 0
  expect 'database manager on the login page' "$(manager)" open
  "$REPO/tests/live-api.py" verify --database shop --admin-login owner@example.com --password-secret odoo18-shop-admin-password --url "$URL" \
    || fail 'the data did not survive the upgrade'
  say 'an older host keeps its database, its data and its database manager'
}

nodb() {
  local old=$1 poller stop
  "$old/scripts/install.sh" --accept-defaults || fail 'the older release does not install'
  expect databases "$(databases)" ''
  stop=$(mktemp -u)
  (while [[ ! -e $stop ]]; do curl -s -o /dev/null -m 2 "$URL/web/health" || true; sleep 0.5; done) &
  poller=$!
  "$REPO/scripts/upgrade.sh" || { touch "$stop"; wait "$poller" || true; fail 'upgrade.sh failed'; }
  touch "$stop"
  wait "$poller" || true
  rm -f "$stop"
  expect 'databases left by the upgrade' "$(databases)" ''
  expect '/web/health' "$(curl -s -o /dev/null -w '%{http_code}' -m 10 "$URL/web/health")" 200
  say 'an older host without a database keeps answering while it is upgraded and probed'
}

case ${1:-} in
  fresh) fresh ;;
  nodb) [[ -x ${2:-}/scripts/install.sh ]] || fail 'nodb needs the older checkout'; nodb "$(cd "$2" && pwd -P)" ;;
  upgrade) [[ -x ${2:-}/scripts/install.sh ]] || fail 'upgrade needs the older checkout'; upgrade "$(cd "$2" && pwd -P)" ;;
  *) sed -n '2,16p' "$0"; exit 2 ;;
esac
say ok
