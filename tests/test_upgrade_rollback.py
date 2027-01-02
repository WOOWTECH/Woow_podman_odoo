"""What upgrade.sh and restore.sh do with the databases when an upgrade fails after the module update.

The scripts and the health wait of quadlet-lib.sh are the real ones; podman and systemctl are functions
that keep the state of a small fake host in $HOME."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_package_dir import REPO, STUBS, Checkout

HOST = r'''
QL_POLL_INTERVAL=0.1
say() { echo "$*" >>"$HOME/events"; }
# The state of odoo18-db: every restart starts with a few answers of "starting".
db_state() {
  local n; n=$(cat "$HOME/starting" 2>/dev/null || echo 0)
  if [[ $FAIL == unhealthy ]]; then echo unhealthy; return; fi
  if ((n > 0)); then echo $((n - 1)) >"$HOME/starting"; echo starting; else echo healthy; fi
}
podman() {
  case "$*" in
    *'.State.Health.Status}}{{end}}|'*' odoo18-db') echo "running|hc|$(db_state)|x" ;;
    *'.State.Health.Status}}{{end}}|'*' odoo18-web') echo 'running|hc|healthy|x' ;;
    'healthcheck run '*) return 1 ;;
    "inspect --format {{.State.Health.Status}} odoo18-db") [[ $FAIL != absent ]] && db_state ;;
    inspect*|"image inspect"*) echo same-image ;;
    "secret exists "*) return 1 ;;
    *'SELECT datname'*) printf 'odoo\nshop\nnotes\n' ;;
    *'-d notes '*to_regclass*) echo f ;;
    *to_regclass*) echo t ;;
    *pg_extension*) ;;
    *' -u all '*) all="$*" all=${all##* -d }; say "update ${all%% *}"; [[ $FAIL != update ]] ;;
    'unshare rm '*) shift; "$@" ;;
    *) echo "unexpected podman $*" >&2; exit 90 ;;
  esac
}
systemctl() {
  case "$2" in
    is-active) return 3 ;;
    daemon-reload) ;;
    restart|start|stop) say "$2 ${*:3}"; [[ $* != *restart*odoo-db* ]] || echo 5 >"$HOME/starting" ;;
    *) exit 91 ;;
  esac
}
curl() { [[ $* == *"db=${CLOSED:-none}" ]] && echo 'Internal Server Error' || echo '<input name="login"/><input name="password"/>'; }
'''
# Without the stub, so that the real wait of quadlet-lib.sh runs.
STUBS = STUBS.replace('ql_wait_container_healthy() { :; }\n', '')


class Host(Checkout):
    def setUp(self):
        super().setUp()
        helpers = self.repo / 'scripts/odoo-helpers.sh'
        shutil.copy2(REPO / 'scripts/odoo-helpers.sh', helpers)
        with helpers.open('a') as f:
            f.write(STUBS + HOST)
        text = self.env.read_text().replace('WOOW_ODOO_DB_FILTER=^odoo$', 'WOOW_ODOO_DB_FILTER=')
        self.env.write_text(text)

    def call(self, name, *args, fail='', closed=''):
        return subprocess.run([self.repo / f'scripts/{name}.sh', *args],
                              env={'PATH': '/usr/bin:/bin', 'HOME': str(self.home), 'CLOSED': closed,
                                   'TMPDIR': str(self.home), 'FAIL': fail, 'QL_HEALTH_ACTIVE': '0'},
                              text=True, capture_output=True, timeout=30)


class UpgradeRollback(Host):
    def setUp(self):
        super().setUp()
        self.script('scripts/restore.sh', '''
echo "restore starting=$(cat "$HOME/starting") $*" >>"$HOME/events"
[[ $FAIL != restore ]] || exit 1
''')

    def upgrade(self, *args, fail='', closed=''):
        result = self.call('upgrade', '--update-modules', *args, fail=fail, closed=closed)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.unit.read_text(), 'old\n')
        self.assertEqual(self.record.read_text(), '/old checkout\n')
        return result.stderr.strip().splitlines()[-1]

    def lines(self):
        return self.events.read_text().splitlines()

    def restored(self):
        return f'restore starting=0 --archive {self.home}/snapshot --confirm-restore odoo18'

    def test_failed_update_waits_for_the_database_then_restores(self):
        last = self.upgrade(fail='update')
        self.assertEqual(self.lines(), ['backup', 'update odoo', 'restart odoo-db.service odoo.service',
                                        self.restored(), 'quick'])
        self.assertTrue(last.endswith('upgrade failed and was rolled back; the previous version is running again'))

    def test_failed_smoke_after_the_update_restores_too(self):
        self.upgrade(fail='smoke')
        self.assertEqual(self.lines(), ['backup', 'update odoo', 'update shop', 'update notes',
                                        'restart odoo.service', 'smoke',
                                        'restart odoo-db.service odoo.service', self.restored(), 'quick'])

    def test_failed_restore_is_not_called_a_rollback(self):
        self.script('scripts/restore.sh', 'exit 1\n')
        last = self.upgrade(fail='update')
        self.assertIn('the databases were not', last)
        self.assertIn(f'--archive {self.home}/snapshot', last)
        self.assertNotIn('quick', self.lines())

    def test_without_a_backup_the_pages_are_checked_and_the_databases_reported(self):
        last = self.upgrade('--no-backup', fail='update')
        self.assertEqual(self.lines(), ['update odoo', 'restart odoo-db.service odoo.service', 'quick'])
        self.assertIn('the login pages open', last)
        self.assertIn('databases were NOT put back', last)
        self.assertNotIn('rolled back', last)

    def test_a_database_that_does_not_open_after_the_rollback_is_named(self):
        for args in ((), ('--no-backup',)):
            with self.subTest(args=args):
                last = self.upgrade(*args, fail='update', closed='shop')
                self.assertIn('login page of these databases does not open: shop.', last)
                self.assertEqual('NOT put back' in last, bool(args))

    def test_served_databases_follow_the_filter_and_skip_other_databases(self):
        code = '. "$1/scripts/odoo-helpers.sh"; ql_env_get() { [[ $1 != *FILTER ]] || printf %s "$F"; }; odoo_served_databases'
        for value, want in (('', 'odoo\nshop\n'), ('^shop$', 'shop\n'), ('^gone$', '')):
            out = subprocess.run(['bash', '-c', code, '-', str(self.repo)], text=True, capture_output=True,
                                 env={'PATH': '/usr/bin:/bin', 'HOME': str(self.home), 'F': value, 'FAIL': ''})
            self.assertEqual(out.stdout, want, out.stderr)


class RestoreWait(Host):
    """The real restore.sh up to its pre-restore backup, which fails here: nothing is changed."""

    def setUp(self):
        super().setUp()
        shutil.copy2(REPO / 'scripts/restore.sh', self.repo / 'scripts/restore.sh')
        (self.repo / 'scripts/validate-backup.py').write_text(
            'import os, sys\nos.makedirs(sys.argv[3] + "/databases")\n')
        (self.home / '.local/share/woow-backups/odoo18').mkdir(parents=True)
        self.archive = self.home / 'a.tar'
        self.archive.touch()

    def restore(self, fail):
        result = self.call('restore', '--archive', str(self.archive), '--confirm-restore', 'odoo18', fail=fail)
        self.assertEqual(result.returncode, 1, result.stderr)
        return result.stderr

    def test_a_database_that_is_starting_is_waited_for(self):
        (self.home / 'starting').write_text('5')
        self.assertIn('the pre-restore backup failed; nothing was changed', self.restore('backup'))
        self.assertIn('backup', self.events.read_text().splitlines())

    def test_unhealthy_and_absent_are_refused_at_once(self):
        for state in ('unhealthy', 'absent'):
            with self.subTest(state=state):
                self.assertIn('odoo18-db is not healthy; refusing to restore', self.restore(state))
                self.assertNotIn('backup', self.events.read_text())


if __name__ == '__main__':
    unittest.main()
