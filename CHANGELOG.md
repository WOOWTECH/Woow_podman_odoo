# Changelog

## 2.2.5 — 2026-12-30

- Live Chat AI (`im_livechat_ai`) 18.0.2.4.2. While no operator is online, visitors still see the chat button and the
  AI receives them; a visitor who asks for a person is asked for contact details, every internal operator of the
  channel joins the conversation and is notified, and the AI keeps answering. This is on for every channel whose AI
  is on and can answer, so AI usage outside office hours goes up; untick "Answer When No Operator Is Online" on the
  channel's "AI Assistant" tab to keep the old behaviour. When several visitors ask for a person at almost the same
  time, every conversation now notifies the operators. On a woowtechbot / MausBot connection, empty "Human Handoff
  Keywords" now mean the built-in list: such messages are handed over without asking the bot.
- **Databases that already have Live Chat AI installed must be upgraded with `scripts/upgrade.sh --update-modules`.**
  Do not run plain `scripts/upgrade.sh` first and do not plan to press Upgrade in Apps afterwards. The new version needs
  new database columns; until the module is upgraded, not only Live Chat but, with Website installed, every website
  page and the login page may fail, and the final check of `scripts/upgrade.sh` can then fail and roll the upgrade
  back. `--update-modules` updates every module of every database and takes minutes per database. It overwrites this
  module's translations you edited yourself (export them first), and default texts you did not change are put in the
  site's language. The tenant-cloud profile updates its modules by itself. Databases without Live Chat AI are not
  affected.
- `tests/smoke.sh`, which `scripts/upgrade.sh` runs at the end, no longer leaves its pgvector probe database behind. On
  a host without any database that made Odoo answer 500 to every request after an upgrade. A probe database that
  cannot be dropped is now reported as a failure.
- `scripts/upgrade.sh --update-modules` really goes back when the module update or the final check fails: it puts the
  previous units back, waits for the restarted database and then restores the databases and files from the pre-upgrade
  backup. Before, a failed module update left the new version running on half-updated databases, and the restore
  command it printed undid itself; a failed final check put only the units back and still said the previous version was
  running. **Going back also takes back what people entered after the upgrade began**; it is kept only in the extra
  backup made at that moment. The two backups need disk space: see Upgrade in the README.
- With `--no-backup` a failed upgrade now says that the databases were not put back, and whether the login pages open.
- The final check opens the login page of every database the host serves, also when it serves several. Before, such a
  host could report "upgrade complete" while every website and login page answered 500. **One old database that is
  already broken therefore stops every upgrade**: repair it, or back it up and delete it, before you upgrade.
- `scripts/restore.sh` waits up to three minutes for a database that has only just started, instead of refusing at once.
  An unhealthy or stopped database is still refused. Restored databases keep the C collation they were created with.

## 2.2.4 — 2026-12-29

- The WoowTech AI modules are downloaded as well, the same set as a Woow PaaS Odoo has: Live Chat AI (`im_livechat_ai`
  18.0.2.3.0), Discuss AI (`woow_ai_contact` 18.0.2.6.0), Project Task AI (`woow_ai_task` 18.0.1.4.0) and their
  add-ons for CRM, Document Management, Portal Discussions, notifications and Snailmail. Each of the three can answer
  through LiteLLM, n8n or a woowtechbot / MausBot bot. They wait in *Apps*; existing databases are not changed.
- Settings engine 2.0.8 (byte-identical to Woow_cockpit `app-settings/`, SHA-256 pinned by the tests): after a settings
  change's `try-restart` reports success, the units are watched for 15 seconds; a unit that stops, fails or is
  restarted again and again by systemd in that time (new settings that make the app exit right after it starts)
  now counts as a failed run and is rolled back (2.0.7 could not see it). A run that restarts units therefore takes
  about 15 seconds longer. The settings page no longer lists units this host does not have, or oneshot jobs a
  timer runs, as "waiting for a restart". Coming from 2.0.4, this also brings 2.0.5-2.0.7: custom env names are compared in their canonical form
  too (2.0.5), first-install fields stay protected when the install markers cannot be confirmed (2.0.6),
  `podman secret create` leaves out `--replace` for a missing secret (podman 4.9.3 refuses it), and a failed
  settings run puts the changed env keys back and applies them again (page: 已回退) (2.0.7). Requires a Cockpit that binds replays for engine 2.0.8
  (`BOUND_REPLAY_ENGINES`): update Cockpit first.

## 2.2.3 — 2026-12-25

- LiveChat LINE Integration 18.0.2.0.10: the notices it posts for the staff where nobody is logged in
  (scheduled jobs, LINE webhook) stay in Traditional Chinese on a zh_TW site. With 18.0.2.0.9 of 2.2.2 they
  were English there. Notices shown to a staff member who is sending were not affected.

## 2.2.2 — 2026-12-25

- The downloaded WoowTech modules are updated: Document Management has an app icon (the app menu and
  *Apps* no longer show the placeholder box); Notification Enhancement, Portal Notification Centre, Portal
  Discussions and LiveChat LINE Integration have a Traditional Chinese name and description; LiveChat LINE
  Integration has a new icon and writes its notices for the staff in the user's language.
- In a database `scripts/install.sh` creates, *Apps* lists the downloaded modules by their Traditional
  Chinese name and summary before they are installed (when the module provides the translation).
- On an existing host the new versions are downloaded by `scripts/upgrade.sh` (or `scripts/install.sh`).
  Modules that are already installed in a database keep their old screens until you upgrade them from
  *Apps*.

## 2.2.1 — 2026-12-25

- The database `scripts/install.sh` creates on a new host now starts as Odoo 18 itself does: only the base
  modules are installed, and the app menu shows *Apps* and *Settings*. Mail and the ten WoowTech modules are
  no longer installed for you. The modules are still downloaded and mounted, and are installed from *Apps*
  when wanted.
- **Existing databases are not changed**: nothing is uninstalled and nothing is added.

## 2.2.0 — 2026-12-24

- A new host opens on the login page of a finished database. When there is no database, `scripts/install.sh`
  creates `odoo` before Odoo starts, with what a new Woow PaaS Odoo has: mail and the ten WoowTech modules
  pinned in `config/woow-addons.lock.json`, Traditional Chinese, Asia/Taipei, Taiwan, TWD, no demo data. The
  administrator is `admin` (`WOOW_ODOO_ADMIN_LOGIN`); the password is generated into the Podman secret
  `odoo18-odoo-admin-password`, and the installer prints the command that shows it.
- New settings files default to `WOOW_ODOO_DEFAULT_DB=odoo`, `WOOW_ODOO_ADMIN_LOGIN=admin`,
  `WOOW_ODOO_LIST_DB=False` and `WOOW_ODOO_DB_FILTER=^odoo$`. **Existing settings files and databases are not
  changed**: an upgraded host keeps its database manager and gets no new database or installed module.
- The database is built under another name and renamed when complete, so an interrupted install starts over
  instead of leaving a partial database. The installer never adds a database beside existing ones.
- Creating the first database no longer needs loopback binding or an open database manager.
- The WoowTech modules are downloaded from GitHub (this needs `git`) and mounted read-only as the last
  addons path. The first install after this update restarts Odoo once for that mount. The tenant profile
  keeps using the modules of its image.
- `scripts/restore.sh` warns when `WOOW_ODOO_DB_FILTER` hides a restored database.
- CI runs the installer on a real host: first install, interrupted install, repeated install, and an
  upgrade from 2.1.0 with existing data.

## 2.1.0 — 2026-12-15

This is the Podman package version. The application remains Odoo 18 and the bundled
Cockpit settings engine remains 2.0.4, pinned by SHA-256 in `tests/test_app_settings.py`.

- Run `scripts/upgrade.sh` from a separate checkout and keep the previous directory.
  Cockpit switches to the new checkout only after the final smoke test succeeds.
  If publishing `package-dir` fails, the upgrade restores the unit snapshot. This does
  not undo database changes. Standalone installs publish on success, including
  `--no-smoke` and `--no-start` after daemon reload. First-run configuration remains
  available before startup.
- The settings engine refuses changes, actions and retries when it cannot confirm systemd
  state. Bound retries check the observed run ID under the settings lock. New run IDs include
  random entropy. Legacy unbound retries remain available to old clients.
- The settings page uses app settings protocol v2, `config/settings.json`, `scripts/settings.py`
  and `scripts/lib/woow_app_settings.py`. The Cockpit page *Tools → Applications → Odoo →
  Settings* shows the time zone, log level and outbound mail (sender, SMTP server, port, STARTTLS, login,
  password), and under *Advanced* the workers, cron threads, time and request limits, the database list
  and the database filter, aligned with the Home Assistant add-on and PaaS. Saving writes
  `~/.config/odoo18/odoo18.env` and runs `scripts/install.sh` in the background; editing the file by hand
  works as before.
- The engine rejects numbers beyond 2^53. If Podman cannot determine whether a secret exists,
  the page reports `secret-unknown` and refuses to clear it. Apply validates the full request
  and affected env files before writing any secrets. A later failure reports the saved changes
  as `partial`. 重新套用 asks for confirmation again (`{"confirm": true}`) before applying them.
- New `WOOW_ODOO_LOG_LEVEL` (default `info`) is rendered into `odoo.conf`, and new `WOOW_ODOO_TZ` (default
  `UTC`) becomes `TZ` of the Odoo container. Odoo itself always runs in UTC and shows each user's own time
  zone. An env file without the two keys keeps the earlier values; the first install after this update
  restarts Odoo once because `odoo.container` gains the `TZ` line.
- `scripts/install.sh` records the checkout in `~/.config/odoo18/package-dir` for the settings page and
  creates the optional `odoo18-smtp-password` secret as a random placeholder labelled
  `io.woowtech.placeholder=true` when it does not exist; a placeholder is never rendered as the SMTP
  password. `WOOW_ODOO_EMAIL_FROM` accepts every address character the page's e-mail field accepts.
- Documentation: `WOOW_ODOO_SMTP_SSL=True` is Odoo's server-level `smtp_ssl`, which means STARTTLS
  (usually port 587); SSL on port 465 is set up in Odoo's Outgoing Mail Servers.
- Reconcile missing Podman network and volumes when their generated systemd oneshot units still
  report active after a Podman reset. The installer now recovers those resources before starting Odoo.
- Accept an optional digest-pinned Odoo image for curated HA/PaaS module builds; include its
  `/opt/woow/addons` path alongside the read-only host addons, and record the deployed image in
  backup metadata.
- Suppress werkzeug INFO request lines, which can contain password-reset URL tokens.
- Add a local XML-RPC database initializer with a generated first-admin password in a Podman secret.
- Optionally bootstrap a named database during installation; repeat installs verify its base/web
  state and never re-initialize it.
- Replay roles dumps with SQL rather than `\gexec`, so PostgreSQL's restricted dump mode permits
  restores. A real partner and filestore attachment survived a backup, mutation and restore test.

## 2.0.0 — 2026-09-12 (BREAKING)

Quadlet + systemd is now the only deployment in this repo, built on the hardened variant that ran on
the openclaw host and never reached GitHub (recovered in this release).

- **Security, do this first:** the plaintext `POSTGRES_PASSWORD` that `docs/DEPLOYMENT_RECORD.md`
  published in February and the `admin_passwd = admin` in `config/odoo.conf` are gone from HEAD. The
  leaked value has been public for seven months: treat it as compromised and rotate any cluster that
  used it (`scripts/rotate-secrets.sh --db`). `tests/leaked-value-scan.py` (CI) fails if the value
  ever comes back; it stores only the sha256.
- **Quadlet units** `odoo.service` and `odoo-db.service` (deliberately not `odoo18.service`, which a
  hand-written unit of the compose era would shadow). Both start at boot through linger and restart
  on failure. The oneshot `odoo18.service` wrapper and the `odoo18-health.timer` that fired every 10
  seconds are gone: podman's own health checks run under Quadlet.
- **Generated credentials in podman secrets:** `odoo18-postgres-password` (mounted, read through
  `POSTGRES_PASSWORD_FILE`), `odoo18-admin-password`, and `odoo18-odoo-conf`, the rendered
  `/etc/odoo/odoo.conf` mounted read-only as uid 100, mode 0400. No plaintext `.runtime/` files any
  more, and no password in env, argv or `podman inspect`.
- **Images:** `odoo:18.0-20260817` and `pgvector/pgvector:0.8.0-pg16`, both pinned by digest. The
  local `postgres/Dockerfile` build of pgvector 0.7.4 is removed. `install.sh` still probes each
  image fail-closed for the accounts the mounts depend on (postgres 999:999, odoo 100:101).
- **Loopback by default:** Odoo publishes `127.0.0.1:18069` (`WOOW_ODOO_BIND` / `WOOW_ODOO_PORT`),
  and the database publishes no host port at all.
- **Addons** come from a host directory (`WOOW_ODOO_ADDONS_DIR`, default
  `~/.local/share/odoo18/addons`) mounted read-only. `install.sh` checks that Odoo can read them and
  prints the `chmod -R o+rX` fix. The old `sudo chown -R 101:101` advice was wrong and is gone.
- **Backup and restore** now cover **every** Odoo database (the compose variant dumped only the
  `postgres` maintenance database), plus roles, the filestore and image metadata, with the harvested
  archive validator and the transactional restore with full rollback.
- **New scripts:** `install.sh`, `upgrade.sh` (unit snapshot rollback, `ALTER EXTENSION vector
  UPDATE`, optional `-u all`), `uninstall.sh` (`--purge` is the only way to delete data),
  `backup.sh`, `restore.sh`, `rotate-secrets.sh`.
- **Tests and CI:** `tests/dryrun.sh` (Quadlet 4.9.3 dry-run and `systemd-analyze verify`),
  `tests/smoke.sh`, `tests/run.sh` (validator, roles preparer, conf template), `tests/lint-repo.sh`,
  and two GitHub workflows.
- **Removed:** `docker-compose.yml`, `.env.example`, `postgres/Dockerfile`, `config/odoo.conf`, the
  compose lifecycle scripts (`deploy.sh`, `service.sh`, `install-systemd.sh`, `verify.sh`,
  `remove.sh`, `render-config.sh`, `healthcheck.sh`, `odoo-healthcheck.py`), the tailnet remote-gate
  helper and the Portainer instructions. Docker users stay on the `compose-final` tag.

Container, volume and network names are unchanged (`odoo18-web`, `odoo18-db`, `odoo18-db-data`,
`odoo18-web-data`, `odoo18-network`), so an existing host adopts its data in place. See the README
section "Migrating an existing deployment".
