"""Exercise the actual install/upgrade and snapshot code in a disposable home."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]

# Keep the lock, env, package-dir writer, snapshots and upgrade orchestration real.
# The installer sees the same web image before and after, and no databases.
STUBS = r'''
ql_preflight() { :; }
ql_enable_linger() { :; }
app_guard_containers() { :; }
odoo_tenant_guard_legacy_volume() { :; }
odoo_addons_check() { :; }
ql_render() { :; }
ql_dryrun() { :; }
ql_unit_for() { :; }
ql_pull_images() { :; }
odoo_check_image_account() { :; }
odoo_check_db_volume_major() { :; }
ql_secret_ensure() { :; }
odoo_secret_placeholder() { :; }
odoo_render_conf_secret() { QL_SECRET_CHANGED=0; }
odoo_check_db_password() { :; }
odoo_reconcile_resources() { :; }
odoo_fetch_public_addons() { :; }
odoo_ensure_first_database() { :; }
ql_apply_units() { :; }
ql_wait_http() { :; }
ql_wait_container_healthy() { :; }
app_wait_healthy() { [[ $1 != odoo18-web || $FAIL != health ]]; }
ql_install_files() {
  [[ ${QL_DRY_RUN:-0} == 1 ]] || echo new >"$HOME/web.container"
}
mktemp() {
  [[ $FAIL != create || $* != *package-dir* ]] || return 1
  command mktemp "$@"
}
podman() {
  case "$*" in
    inspect*|"image inspect"*) echo same-image ;;
    "secret exists "*) return 1 ;;
    *) exit 90 ;;
  esac
}
systemctl() {
  case "$2" in
    is-active) return 3 ;;
    daemon-reload) [[ $FAIL != reload ]] ;;
    restart) echo restart >>"$HOME/events" ;;
    *) exit 91 ;;
  esac
}
'''


class Checkout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.repo = self.home / 'new checkout'
        self.config = self.home / '.config/odoo18'
        self.config.mkdir(parents=True)
        self.record = self.config / 'package-dir'
        self.record.write_text('/old checkout\n')
        self.env = self.config / 'odoo18.env'
        example = 'config/odoo18.env.example'
        for path in ('scripts/install.sh', 'scripts/upgrade.sh', 'scripts/lib/quadlet-lib.sh',
                     'scripts/common.sh', 'scripts/odoo-helpers.sh', example):
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / path, self.repo / path)
        shutil.copytree(REPO / 'quadlet', self.repo / 'quadlet')
        shutil.copyfile(self.repo / example, self.env)
        self.env.chmod(0o600)
        with (self.repo / 'scripts/odoo-helpers.sh').open('a') as f:
            f.write(STUBS)
        (self.repo / 'scripts/render-args.sh').write_text('render_args() { :; }\n')
        self.script('scripts/backup.sh', '''
echo backup >>"$HOME/events"
[[ $FAIL != backup ]] || exit 1
echo "$HOME/snapshot"
''')
        self.script('tests/smoke.sh', '''
if [[ ${1:-} == --quick ]]; then echo quick >>"$HOME/events"; exit 0; fi
echo smoke >>"$HOME/events"
cp "$HOME/.config/odoo18/package-dir" "$HOME/observed" 2>/dev/null || :
[[ $FAIL != smoke ]]
''')
        self.unit = self.home / 'web.container'
        self.unit.write_text('old\n')
        state = self.home / '.local/state/woow-quadlet/odoo18'
        state.mkdir(parents=True)
        (state / 'manifest').write_text(f'0000  {self.unit}\n')
        self.events = self.home / 'events'
        self.events.touch()

    def script(self, path, code):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('#!/bin/bash\nset -eu\n' + code)
        target.chmod(0o700)


class PackageDir(Checkout):
    def invoke(self, name, *args, fail='', success=True):
        result = subprocess.run([self.repo / f'scripts/{name}.sh', *args],
                                env={'PATH': '/usr/bin:/bin', 'HOME': str(self.home),
                                     'TMPDIR': str(self.home), 'FAIL': fail},
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertFalse(list(self.config.glob('*package-dir.*')))
        if success and '--dry-run' not in args:
            self.assertEqual(self.record.read_text(), f'{self.repo}\n')
            self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)

    def test_upgrade_switches_only_after_outer_smoke(self):
        self.invoke('upgrade')
        self.assertEqual(self.events.read_text(), 'backup\nsmoke\n')
        self.assertEqual((self.home / 'observed').read_text(), '/old checkout\n')

    def test_failed_smoke_restores_units_and_keeps_source(self):
        self.invoke('upgrade', fail='smoke', success=False)
        self.assertEqual(self.events.read_text(), 'backup\nsmoke\nrestart\nquick\n')
        self.assertEqual(self.unit.read_text(), 'old\n')
        self.assertEqual(self.record.read_text(), '/old checkout\n')

    def test_failed_health_restores_units_without_creating_source(self):
        self.record.unlink()
        self.invoke('upgrade', fail='health', success=False)
        self.assertEqual(self.events.read_text(), 'backup\nrestart\nquick\n')
        self.assertEqual(self.unit.read_text(), 'old\n')
        self.assertFalse(self.record.exists())

    def test_failed_write_rolls_back_units(self):
        self.record.unlink()
        self.record.mkdir()
        self.invoke('upgrade', success=False)
        self.assertEqual(self.events.read_text(), 'backup\nsmoke\nrestart\nquick\n')
        self.assertEqual(self.unit.read_text(), 'old\n')
        self.assertEqual(list(self.record.iterdir()), [])

    def test_failed_temp_creation_restores_units_and_keeps_old_checkout(self):
        self.invoke('upgrade', fail='create', success=False)
        self.assertEqual(self.events.read_text(), 'backup\nsmoke\nrestart\nquick\n')
        self.assertEqual(self.unit.read_text(), 'old\n')
        self.assertEqual(self.record.read_text(), '/old checkout\n')

    def test_standalone_write_failure_is_not_success(self):
        self.invoke('install', '--no-start', fail='create', success=False)
        self.assertEqual(self.record.read_text(), '/old checkout\n')

    def test_backup_failure_does_not_install(self):
        self.invoke('upgrade', fail='backup', success=False)
        self.assertEqual(self.events.read_text(), 'backup\n')
        self.assertEqual(self.unit.read_text(), 'old\n')
        self.assertEqual(self.record.read_text(), '/old checkout\n')

    def test_standalone_failure_and_dry_run(self):
        self.invoke('install', '--dry-run')
        self.assertEqual(self.record.read_text(), '/old checkout\n')
        self.invoke('install', fail='smoke', success=False)
        self.assertEqual(self.events.read_text(), 'smoke\n')
        self.assertEqual(self.record.read_text(), '/old checkout\n')

    def test_no_start_requires_reload(self):
        self.invoke('install', '--no-start', fail='reload', success=False)
        self.assertEqual(self.record.read_text(), '/old checkout\n')
        self.invoke('install', '--no-start')
        self.assertEqual(self.events.read_text(), '')

    def test_standalone_no_smoke_is_a_complete_install(self):
        self.invoke('install', '--no-smoke')
        self.assertEqual(self.events.read_text(), '')

    def test_first_install_registers_checkout_for_review(self):
        self.env.unlink()
        self.record.unlink()
        self.invoke('install')
        self.assertTrue(self.env.is_file())
        self.assertEqual(self.unit.read_text(), 'old\n')
