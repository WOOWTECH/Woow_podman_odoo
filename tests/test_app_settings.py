"""The settings page contract (protocol v2) of this package: config/settings.json, the vendored engine
scripts/lib/woow_app_settings.py and its stub scripts/settings.py (canonical copies: WOOWTECH/Woow_cockpit
app-settings/).

get, apply, action and doc run through scripts/settings.py the way the Cockpit helper runs them (python3 -I, as the
app's owner, HOME set), against a throw-away copy of the package: the installer and the maintenance scripts there are
fakes that only record how they were called, and systemctl, systemd-run and podman are PATH shims. Nothing here
touches the real systemd or Podman, and no container is created.

    python3 -m unittest discover -s tests -p 'test_app_settings.py' -v
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
# The engine release this package vendors: Woow_cockpit app-settings/VERSIONS. Upgrading the engine = copy
# woow_app_settings.py and settings-stub.py again and change these lines together.
ENGINE_VERSION = '2.0.8'
ENGINE_SHA256 = 'a5d934b949ca8d84c9e0505432fc815aba3e5bdd71a2852cb9dc7ac4fdaf5fe0'
STUB_SHA256 = '5c7bd0a37490c10aa7caccb4b031130f44470ad69c2fc964aa977aef7e020ee7'

MANIFEST = json.loads((REPO / 'config/settings.json').read_text(encoding='utf-8'))
_SPEC = importlib.util.spec_from_file_location('woow_app_settings_vendored', REPO / 'scripts/lib/woow_app_settings.py')
engine = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(engine)

# One fake for systemctl, systemd-run, podman and git (symlinked under each name). State: $SHIM_STATE (JSON); every
# call is appended to $SHIM_LOG. systemd-run runs the unit's command at once, as the transient unit would.
SHIM = r'''
import json, os, subprocess, sys
tool, args = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(os.environ['SHIM_STATE'], encoding='utf-8') as handle:
    state = json.load(handle)

def record(**extra):
    with open(os.environ['SHIM_LOG'], 'a', encoding='utf-8') as handle:
        handle.write(json.dumps({'tool': tool, 'argv': args, **extra}) + '\n')

def save():
    with open(os.environ['SHIM_STATE'], 'w', encoding='utf-8') as handle:
        json.dump(state, handle)

if tool == 'systemctl':
    words = [word for word in args if word != '--user']
    record()
    if words[0] == 'is-active':
        sys.exit(0 if words[-1] in state.get('active', []) else 3)
    if words[0] == 'show':
        if '--property=LoadState' in words and '--property=ActiveState' in words:
            if state.get('show_exit'):
                sys.exit(state['show_exit'])
            unit = words[1]
            active = unit in state.get('active', [])
            print('LoadState=' + ('loaded' if active else 'not-found'))
            print('ActiveState=' + ('active' if active else 'inactive'))
            sys.exit(0)
        prop = next(word.split('=', 1)[1] for word in words if word.startswith('--property='))
        unit = words[-1]
        if prop == 'LoadState':
            print('loaded' if unit in state.get('loaded', []) else 'not-found')
        else:
            print('inactive' if unit in state.get('inactive', []) else 'active')
        sys.exit(0)
    sys.exit(0)
if tool == 'systemd-run':
    record()
    with open(os.environ['SHIM_RUN_OUT'], 'a', encoding='utf-8') as out:
        subprocess.run(args[args.index('--') + 1:], stdin=subprocess.DEVNULL, stdout=out, stderr=out)
    sys.exit(0)
if tool == 'podman':
    secrets = state.setdefault('secrets', {})  # name -> labels
    if args[:2] == ['secret', 'create']:
        record(stdin=sys.stdin.read())
        secrets[args[-2]] = dict(args[i + 1].split('=', 1) for i, word in enumerate(args) if word == '--label')
        save()
        sys.exit(0)
    record()
    if args[:2] == ['secret', 'inspect']:
        if args[-1] not in secrets:
            print('Error: no secret with name or id: no such secret', file=sys.stderr)
            sys.exit(125)
        print(json.dumps([{'ID': 'f00d', 'Spec': {'Name': args[-1], 'Labels': secrets[args[-1]]}}]))
        sys.exit(0)
    sys.exit(0)
record()
if tool == 'git' and 'describe' in args:
    print('v0.0.0-1-gabcdef0')
    sys.exit(0)
sys.exit(1)
'''

FAKE_SCRIPT = '''#!/bin/bash
# A stand-in for {path}: records its arguments, working directory and WOOW_SETTINGS_CHANGES.
printf '%s|%s|%s\\n' "$*" "$PWD" "${{WOOW_SETTINGS_CHANGES-}}" >>"$HOME/fake-calls"
printf '{{"tool": "{path}", "argv": []}}\\n' >>"$SHIM_LOG"
exit 0
'''


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Package:
    """A copy of this package (stub, vendored engine, manifest, documents, version sources; fake scripts) and the
    owner's home after a first install (the env file made from the example, the quadlet-lib install manifest)."""

    def __init__(self, root, env_text=None):
        self.root = Path(root)
        self.pkg, self.home, self.bin = self.root / 'pkg', self.root / 'home', self.root / 'bin'
        keep = ['scripts/settings.py', 'scripts/lib/woow_app_settings.py', 'config/settings.json']
        keep += [MANIFEST['docs'][name] for name in ('guide', 'changelog') if name in MANIFEST.get('docs', {})]
        keep += [value for source in MANIFEST.get('version', []) for kind, value in source.items() if kind != 'git']
        for rel in keep:
            (self.pkg / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / rel, self.pkg / rel)
        scripts = [MANIFEST['install']['argv'][0]] if 'install' in MANIFEST else []
        scripts += [action['argv'][0] for action in MANIFEST.get('actions', [])]
        for rel in scripts:
            (self.pkg / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.pkg / rel).write_text(FAKE_SCRIPT.format(path=rel), encoding='utf-8')
            os.chmod(self.pkg / rel, 0o755)
        self.env_file = self.home / MANIFEST['env_file']
        self.env_file.parent.mkdir(parents=True, mode=0o700)
        self.env_file.write_text(ENV_EXAMPLE.read_text(encoding='utf-8') if env_text is None else env_text,
                                 encoding='utf-8')
        os.chmod(self.env_file, 0o600)
        quadlet = self.home / '.local/state/woow-quadlet' / MANIFEST.get('quadlet_app', MANIFEST['app'])
        quadlet.mkdir(parents=True)
        (quadlet / 'manifest').write_text('0000  /home/owner/.config/containers/systemd/x.container\n')
        self.state = self.home / '.local/state' / MANIFEST['app']
        self.bin.mkdir()
        shim = self.bin / 'shim.py'
        shim.write_text(f'#!{sys.executable} -I\n' + SHIM, encoding='utf-8')
        os.chmod(shim, 0o755)
        for tool in ('systemctl', 'systemd-run', 'podman', 'git'):
            os.symlink(shim, self.bin / tool)
        self.shim_state, self.shim_log = self.root / 'shim.json', self.root / 'shim.log'
        self.set_shim(loaded=list(MANIFEST.get('units', [])))
        self.env = {'HOME': str(self.home), 'PATH': f'{self.bin}:/usr/bin:/bin', 'LANG': 'C.UTF-8',
                    'SHIM_STATE': str(self.shim_state), 'SHIM_LOG': str(self.shim_log),
                    'SHIM_RUN_OUT': str(self.root / 'run.out')}

    def set_shim(self, **state):
        self.shim_state.write_text(json.dumps(state), encoding='utf-8')

    def calls(self, tool=None):
        if not self.shim_log.exists():
            return []
        entries = [json.loads(line) for line in self.shim_log.read_text(encoding='utf-8').splitlines()]
        return [entry for entry in entries if tool is None or entry['tool'] == tool]

    def restarts(self):
        return [c['argv'] for c in self.calls('systemctl') if {'restart', 'try-restart', 'start'} & set(c['argv'])]

    def script_calls(self):
        path = self.home / 'fake-calls'
        return path.read_text(encoding='utf-8').splitlines() if path.exists() else []

    def run(self, *argv, stdin=None):
        result = subprocess.run([sys.executable, '-I', str(self.pkg / 'scripts/settings.py'), *argv],
                                input=None if stdin is None else json.dumps(stdin),
                                stdin=subprocess.DEVNULL if stdin is None else None, capture_output=True, text=True,
                                env=self.env, timeout=60, cwd=str(self.root))
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        assert len(lines) == 1, f'expected one JSON line, got {result.stdout!r} {result.stderr!r}'
        data = json.loads(lines[0])
        assert result.returncode == (0 if data['ok'] else 1), (result.returncode, data)
        return data

    def apply(self, request):
        return self.run('apply', stdin=request)

    def env_value(self, key):
        """The value podman --env-file and quadlet-lib read: the last KEY= line."""
        value = None
        for line in self.env_file.read_text(encoding='utf-8').splitlines():
            if line.startswith(key + '='):
                value = line[len(key) + 1:]
        return value

    def status(self):
        return json.loads((self.state / 'settings-apply.json').read_text(encoding='utf-8'))


class PackageCase(unittest.TestCase):
    env_text = None

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.p = Package(self.temp.name, self.env_text)


def fields():
    return {field['key']: field for field in MANIFEST['fields']}


def validated():
    return engine.validate_manifest(json.loads(json.dumps(MANIFEST)))


def unit_source(unit):
    """The file of this repo that becomes `unit` (a Quadlet .container, or a plain unit under systemd/)."""
    name = unit[:-len('.service')]
    found = [p for p in REPO.glob('quadlet/**/*.container') if p.stem == name]
    found += [p for p in REPO.glob('systemd/**/*.service') if p.name == unit]
    return found[0] if len(found) == 1 else None


class Contract(PackageCase):
    """The same checks in every package that adopts the engine."""

    def test_engine_and_stub_are_the_pinned_canonical_copies(self):
        self.assertEqual(sha256(REPO / 'scripts/lib/woow_app_settings.py'), ENGINE_SHA256)
        self.assertEqual(engine.ENGINE_VERSION, ENGINE_VERSION)
        self.assertEqual(sha256(REPO / 'scripts/settings.py'), STUB_SHA256)
        self.assertTrue(os.access(REPO / 'scripts/settings.py', os.X_OK))

    def test_manifest_passes_the_engine_and_names_this_repo(self):
        manifest = validated()
        self.assertEqual(manifest['app'], APP)
        self.assertEqual(manifest['env_file'], f'.config/{CONFIG_DIR}/{ENV_EXAMPLE.name[:-len(".example")]}')
        for unit in manifest['units']:
            self.assertIsNotNone(unit_source(unit), f'{unit}: no quadlet/*.container or systemd/*.service for it')
        for name in ('guide', 'changelog'):
            self.assertTrue((REPO / manifest['docs'][name]).is_file(), name)
        self.assertEqual(manifest['docs']['homepage'], f'https://github.com/WOOWTECH/{REPO_NAME}')
        if manifest['install']:
            self.assertTrue((REPO / manifest['install']['argv'][0]).is_file())
        for action in manifest['actions']:
            self.assertTrue((REPO / action['argv'][0]).is_file(), action['id'])
            self.assertTrue(os.access(REPO / action['argv'][0], os.X_OK), action['id'])
        # Every field is exercised by the apply test below.
        self.assertEqual(sorted(SAMPLES), sorted(fields()))

    def test_runtime_fields_restart_only_units_that_read_their_value(self):
        for field in validated()['fields']:
            if field['apply'] != 'runtime':
                continue
            for unit in field['restart']:
                text = unit_source(unit).read_text(encoding='utf-8')
                with self.subTest(field=field['key'], unit=unit):
                    if field['storage']['kind'] == 'podman_secret':
                        self.assertRegex(text, rf'(?m)^Secret={re.escape(field["storage"]["name"])},')
                    else:
                        self.assertIn(f'\nEnvironmentFile=%h/{field["storage"]["file"]}\n', text)

    def test_get_on_a_fresh_install(self):
        data = self.p.run('get')
        self.assertEqual((data['ok'], data['schema'], data['engine'], data['app'], data['installed']),
                         (True, 2, ENGINE_VERSION, APP, True))
        self.assertNotIn('problems', data)  # the example env file holds only values the page accepts
        self.assertRegex(data['package_version'], r'^[0-9A-Za-z][0-9A-Za-z.+_~:-]*$')
        self.assertEqual(sorted(data['docs']), ['changelog', 'guide', 'homepage'])
        self.assertEqual([f['key'] for f in data['fields']], [f['key'] for f in MANIFEST['fields']])
        for field in validated()['fields']:
            value = data['values'][field['key']]
            if field['type'] == 'password':
                self.assertEqual(value, {'set': False}, field['key'])
            elif field['type'] != 'env_list':
                raw = engine.EnvFile.load(self.p.env_file, 'env').get(field['env'][0])
                self.assertEqual(value, engine.decode(field, raw)[0], field['key'])
        self.assertEqual(data['apply'], {'state': 'idle'})
        self.assertEqual(self.p.calls('systemd-run'), [])

    def test_documents(self):
        for name in ('guide', 'changelog'):
            data = self.p.run('doc', name)
            self.assertEqual((data['doc'], data['path'], data['truncated']), (name, MANIFEST['docs'][name], False))
            self.assertTrue(data['markdown'].strip())

    def test_each_field_applies_the_way_it_declares(self):
        for key, value in SAMPLES.items():
            with self.subTest(key):
                p = Package(tempfile.mkdtemp(dir=self.temp.name), self.env_text)
                field = next(f for f in validated()['fields'] if f['key'] == key)
                request = {'set': {key: value}}
                if 'confirm_change' in field:
                    self.assertEqual(p.apply(request)['code'], 'confirm-required')
                    request['confirm'] = [key]
                data = p.apply(request)
                self.assertTrue(data['ok'], data)
                self.assertEqual((data['changes'], data['started']), ([key], True))
                self.assertEqual(data['install'], field['apply'] == 'install')
                self.assertEqual(data['restart'], [u for u in MANIFEST['units'] if u in field['restart']])
                run = p.calls('systemd-run')[0]['argv']
                self.assertEqual(run[:4], ['--user', '--quiet', '--collect', f'--unit={APP}-settings-apply.service'])
                self.assertEqual(run[-3:], ['-I', str((p.pkg / 'scripts/lib/woow_app_settings.py').resolve()), 'run'])
                if field['apply'] == 'install':
                    self.assertEqual(p.script_calls(), [f'|{p.pkg.resolve()}|{key}'])
                else:
                    self.assertEqual(p.script_calls(), [])
                self.assertEqual(p.restarts(), [['--user', 'try-restart', *data['restart']]] if data['restart'] else [])
                if field['storage']['kind'] == 'podman_secret':
                    create = [c for c in p.calls('podman') if c['argv'][:2] == ['secret', 'create']]
                    # no secret yet: the engine (2.0.7 and later) leaves out --replace, which podman 4.9.3 refuses
                    # for a missing secret
                    self.assertEqual([(c['argv'], c['stdin']) for c in create],
                                     [(['secret', 'create', '--label', f'io.woowtech.app={APP}',
                                        field['storage']['name'], '-'], value)])
                    self.assertEqual(p.run('get')['values'][key], {'set': True})
                    for path in p.state.iterdir():
                        self.assertNotIn(value.encode(), path.read_bytes(), path.name)
                elif field['type'] == 'env_list':
                    text = p.env_file.read_text(encoding='utf-8')
                    block = text[text.index(f'# BEGIN woow-app-settings {key}\n'):]
                    for entry in value:
                        self.assertIn(f'\n{entry["name"]}={entry["value"]}\n', block)
                else:
                    text = engine.encode(field, engine.normalize(field, value, reserved=frozenset(),
                                                                 outside=frozenset()))
                    for env in field['env']:
                        self.assertEqual(p.env_value(env), text, env)
                self.assertEqual(stat.S_IMODE(p.env_file.stat().st_mode), 0o600)
                self.assertEqual(p.status()['state'], 'succeeded')
                self.assertEqual(p.run('get')['values'][key], {'set': True} if field['type'] == 'password' else
                                 (value if field['type'] != 'number' else int(value)))


# ======================================================================================================== the package
# Everything above this line is the same in every package; below are this package's names and checks.
ENV_EXAMPLE = REPO / 'config/odoo18.env.example'
APP, CONFIG_DIR, REPO_NAME = 'odoo18', 'odoo18', 'Woow_podman_odoo'
# A valid value for every field, different from the example env file. db_filter holds a '$', which the field allows
# (allow_chars): its value is rendered into the odoo.conf podman secret by scripts/odoo-helpers.sh, never into a Quadlet
# Environment= line, and the Odoo env file is read by the installer only (no container gets it with --env-file).
SAMPLE_PASSWORD = 'sample pass; with %$ and @ signs'
SAMPLES = {
    'timezone': 'Asia/Taipei', 'log_level': 'debug', 'email_from': 'odoo+notify@example.com',
    'smtp_server': 'smtp.example.com', 'smtp_port': 465, 'smtp_ssl': False, 'smtp_user': 'mailer@example.com',
    'smtp_password': SAMPLE_PASSWORD, 'workers': 3, 'max_cron_threads': 2, 'limit_time_cpu': 60, 'limit_time_real': 120,
    'limit_time_real_cron': '900', 'limit_request': 8192, 'list_db': True, 'db_filter': '^shop$',
}

# A podman stand-in for the installer's own shell code: secrets are files under $FAKE_PODMAN (labels next to them),
# every call is logged. It answers the three secret commands the installer uses.
FAKE_PODMAN = r"""#!/bin/bash
S=$FAKE_PODMAN
printf '%s\n' "$*" >>"$S/calls"
name=${!#}
case "$1 $2" in
  'secret exists') [[ -f $S/secrets/$name ]]; exit ;;
  'secret inspect')
    [[ -f $S/secrets/$name ]] || exit 125
    case "$*" in
      *--showsecret*) cat "$S/secrets/$name" ;;
      *io.woowtech.placeholder*) sed -n 's/^io.woowtech.placeholder=//p' "$S/labels/$name" ;;
    esac
    exit 0 ;;
  'secret create')
    shift 2
    labels=()
    while [[ $1 == --* ]]; do
      if [[ $1 == --label ]]; then labels+=("$2"); shift 2; else shift; fi
    done
    mkdir -p "$S/secrets" "$S/labels"
    cat >"$S/secrets/$1"
    printf '%s\n' "${labels[@]}" >"$S/labels/$1"
    exit 0 ;;
esac
exit 0
"""

# Runs one of the installer's real functions (scripts/odoo-helpers.sh, scripts/render-args.sh) with that podman.
DRIVER = r"""set -euo pipefail
REPO=$1
. "$REPO/scripts/lib/quadlet-lib.sh"
. "$REPO/scripts/common.sh"
. "$REPO/scripts/odoo-helpers.sh"
. "$REPO/scripts/render-args.sh"
case $2 in
  conf)
    ql_secret_ensure() { printf '%s' "$ODOO_CONF" >"$CONF_OUT"; }
    ql_env_load "$ENV_FILE"
    odoo_render_conf_secret ;;
  args)
    ql_env_load "$ENV_FILE"
    RENDER_ARGS=()
    render_args "$ENV_FILE"
    printf '%s\n' "${RENDER_ARGS[@]}" ;;
  placeholder) odoo_secret_placeholder odoo18-smtp-password ;;
  package-dir) odoo_record_package_dir ;;
esac
"""


class Installer(unittest.TestCase):
    """The installer's side of the settings page, run for real with a podman stand-in."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home, self.bin, self.podman = self.root / 'home', self.root / 'bin', self.root / 'podman'
        for path in (self.home, self.bin, self.podman):
            path.mkdir()
        (self.bin / 'podman').write_text(FAKE_PODMAN, encoding='utf-8')
        os.chmod(self.bin / 'podman', 0o755)
        (self.root / 'driver.sh').write_text(DRIVER, encoding='utf-8')
        self.env_file = self.home / '.config/odoo18/odoo18.env'
        self.env_file.parent.mkdir(parents=True, mode=0o700)

    def secret(self, name, value, placeholder=False):
        (self.podman / 'secrets').mkdir(exist_ok=True)
        (self.podman / 'labels').mkdir(exist_ok=True)
        (self.podman / 'secrets' / name).write_text(value, encoding='utf-8')
        labels = 'io.woowtech.app=odoo18\n' + ('io.woowtech.placeholder=true\n' if placeholder else '')
        (self.podman / 'labels' / name).write_text(labels, encoding='utf-8')

    def write_env(self, text):
        self.env_file.write_text(text, encoding='utf-8')
        os.chmod(self.env_file, 0o600)

    def run_driver(self, what, **env):
        environ = {'HOME': str(self.home), 'PATH': f'{self.bin}:/usr/bin:/bin', 'LANG': 'C.UTF-8',
                   'FAKE_PODMAN': str(self.podman), 'CONF_OUT': str(self.root / 'odoo.conf'), **env}
        return subprocess.run(['bash', str(self.root / 'driver.sh'), str(REPO), what], capture_output=True, text=True,
                              env=environ, timeout=60)

    def page_env(self):
        """The env file after the settings page stored every sample (the engine writes it; nothing else does)."""
        p = Package(tempfile.mkdtemp(dir=self.root))
        data = p.apply({'set': SAMPLES})
        self.assertTrue(data['ok'], data)
        return p.env_file.read_text(encoding='utf-8')

    def test_what_the_page_stores_the_installer_validates_and_renders(self):
        self.write_env(self.page_env())
        args = self.run_driver('args')
        self.assertEqual(args.returncode, 0, args.stderr)
        self.assertIn('ODOO_TZ=Asia/Taipei', args.stdout.splitlines())
        self.secret('odoo18-postgres-password', 'db-dummy')
        self.secret('odoo18-admin-password', 'admin-dummy')
        self.secret('odoo18-smtp-password', SAMPLE_PASSWORD)
        conf = self.run_driver('conf')
        self.assertEqual(conf.returncode, 0, conf.stderr)
        lines = (self.root / 'odoo.conf').read_text(encoding='utf-8').splitlines()
        for line in ('log_level = debug', 'workers = 3', 'max_cron_threads = 2', 'limit_time_cpu = 60',
                     'limit_time_real = 120', 'limit_time_real_cron = 900', 'limit_request = 8192', 'list_db = True',
                     'dbfilter = ^shop$', 'email_from = odoo+notify@example.com', 'smtp_server = smtp.example.com',
                     'smtp_port = 465', 'smtp_ssl = False', 'smtp_user = mailer@example.com',
                     f'smtp_password = {SAMPLE_PASSWORD}'):
            self.assertIn(line, lines)
        self.assertNotIn(SAMPLE_PASSWORD, conf.stdout + conf.stderr)

    def test_the_example_renders_the_values_used_before_the_settings_page(self):
        text = ENV_EXAMPLE.read_text(encoding='utf-8')
        # An env file written before WOOW_ODOO_LOG_LEVEL and WOOW_ODOO_TZ existed keeps log_level = info and UTC.
        old = '\n'.join(line for line in text.splitlines() if not line.startswith(('WOOW_ODOO_LOG_LEVEL=', 'WOOW_ODOO_TZ=')))
        for env in (text, old + '\n'):
            self.write_env(env)
            args = self.run_driver('args')
            self.assertEqual(args.returncode, 0, args.stderr)
            self.assertIn('ODOO_TZ=UTC', args.stdout.splitlines())
            self.secret('odoo18-postgres-password', 'db-dummy')
            self.secret('odoo18-admin-password', 'admin-dummy')
            self.assertEqual(self.run_driver('conf').returncode, 0)
            conf = (self.root / 'odoo.conf').read_text(encoding='utf-8').splitlines()
            self.assertIn('log_level = info', conf)
            self.assertFalse([line for line in conf if line.startswith(('smtp_', 'email_from'))])

    def test_a_placeholder_smtp_password_is_never_rendered(self):
        self.write_env(self.page_env())
        self.secret('odoo18-postgres-password', 'db-dummy')
        self.secret('odoo18-admin-password', 'admin-dummy')
        self.secret('odoo18-smtp-password', 'placeholder-value-0123456789', placeholder=True)
        conf = self.run_driver('conf')
        self.assertNotEqual(conf.returncode, 0)
        self.assertIn('set it on the settings page', conf.stderr)
        self.assertNotIn('placeholder-value-0123456789', conf.stdout + conf.stderr)
        self.assertFalse((self.root / 'odoo.conf').exists())
        # Without an SMTP login the password is not needed: the server lines render, no password line.
        self.write_env(self.page_env().replace('WOOW_ODOO_SMTP_USER=mailer@example.com', 'WOOW_ODOO_SMTP_USER='))
        conf = self.run_driver('conf')
        self.assertEqual(conf.returncode, 0, conf.stderr)
        lines = (self.root / 'odoo.conf').read_text(encoding='utf-8').splitlines()
        self.assertIn('smtp_server = smtp.example.com', lines)
        self.assertFalse([line for line in lines if line.startswith(('smtp_user', 'smtp_password'))])

    def test_install_creates_a_labelled_placeholder_once_and_records_it(self):
        self.assertEqual(self.run_driver('placeholder', QL_DRY_RUN='1').returncode, 0)
        self.assertFalse((self.podman / 'secrets').exists())  # --dry-run creates nothing
        result = self.run_driver('placeholder')
        self.assertEqual(result.returncode, 0, result.stderr)
        value = (self.podman / 'secrets/odoo18-smtp-password').read_bytes()
        self.assertRegex(value, rb'\A[A-Za-z0-9+/]{43}=\Z')  # 32 random bytes, base64, no newline
        self.assertEqual((self.podman / 'labels/odoo18-smtp-password').read_text(encoding='utf-8').split(),
                         ['io.woowtech.app=odoo18', 'io.woowtech.placeholder=true'])
        recorded = self.home / '.local/state/woow-quadlet/odoo18/secrets'
        self.assertIn('odoo18-smtp-password', recorded.read_text(encoding='utf-8').split())
        self.assertNotIn(value.decode(), result.stdout + result.stderr)
        # An existing secret (a placeholder or a value set on the page) is kept.
        self.secret('odoo18-smtp-password', SAMPLE_PASSWORD)
        self.assertEqual(self.run_driver('placeholder').returncode, 0)
        self.assertEqual((self.podman / 'secrets/odoo18-smtp-password').read_text(encoding='utf-8'), SAMPLE_PASSWORD)
        creates = [c for c in (self.podman / 'calls').read_text(encoding='utf-8').splitlines() if c.startswith('secret create')]
        self.assertEqual(creates, ['secret create --label io.woowtech.app=odoo18 --label io.woowtech.placeholder=true '
                                   'odoo18-smtp-password -'])

    def test_install_records_the_package_directory_for_the_page(self):
        record = self.env_file.parent / 'package-dir'
        self.assertEqual(self.run_driver('package-dir', QL_DRY_RUN='1').returncode, 0)
        self.assertFalse(record.exists())
        result = self.run_driver('package-dir')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(record.read_text(encoding='utf-8'), f'{REPO}\n')
        self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in self.env_file.parent.iterdir()), ['package-dir'])

    def test_install_sh_calls_them_in_order(self):
        text = (REPO / 'scripts/install.sh').read_text(encoding='utf-8')
        self.assertLess(text.index('ql_env_ensure "$ENV_EXAMPLE" "$ENV_FILE"'), text.index('\nodoo_record_package_dir\n'))
        self.assertLess(text.index('\nodoo_secret_placeholder odoo18-smtp-password\n'),
                        text.index('\n  odoo_render_conf_secret\n'))


class Wiring(unittest.TestCase):
    def test_every_field_is_a_key_of_the_example_that_the_installer_reads(self):
        example = ENV_EXAMPLE.read_text(encoding='utf-8')
        code = ''.join((REPO / name).read_text(encoding='utf-8')
                       for name in ('scripts/render-args.sh', 'scripts/odoo-helpers.sh'))
        for field in validated()['fields']:
            for env in field['env']:
                with self.subTest(env):
                    self.assertRegex(example, rf'(?m)^{env}=')
                    self.assertIn(f'ql_env_get {env}', code)

    def test_the_time_zone_reaches_only_the_odoo_container(self):
        self.assertIn('\nEnvironment=TZ=@@ODOO_TZ@@\n', (REPO / 'quadlet/odoo.container').read_text(encoding='utf-8'))
        self.assertNotIn('TZ', (REPO / 'quadlet/odoo-db.container').read_text(encoding='utf-8'))
        self.assertIn('\nlog_level = @@WOOW_ODOO_LOG_LEVEL@@\n',
                      (REPO / 'config/odoo.conf.template').read_text(encoding='utf-8'))

    def test_password_field_refuses_what_the_conf_renderer_cannot_carry(self):
        field = fields()['smtp_password']
        manifest = validated()
        smtp = next(f for f in manifest['fields'] if f['key'] == 'smtp_password')
        self.assertEqual(smtp['storage'], {'kind': 'podman_secret', 'name': 'odoo18-smtp-password',
                                           'file': '.config/odoo18/odoo18.env'})
        self.assertTrue(field['clearable'])
        with self.assertRaises(engine.Refusal) as caught:
            engine.normalize(smtp, 'a@@b', reserved=frozenset(), outside=frozenset())
        self.assertEqual(caught.exception.code, 'pattern')  # ql_render refuses '@@' in a value
