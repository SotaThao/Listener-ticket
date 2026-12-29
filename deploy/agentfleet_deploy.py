"""Deploy one AgentFleet service; guard and rollback never operate on the other unit."""
import argparse
import ast
import csv
import importlib.metadata
import importlib.util
import io
import json
import os
import platform
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import time
import tomllib
import uuid
import zipfile
from dataclasses import dataclass, field
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

try:
    from .build_wheel import SERVICES, sha256, verify_stage
except ImportError:
    from build_wheel import SERVICES, sha256, verify_stage


DEFAULTS = {
    'listener': dict(code_dir=Path('/opt/agentfleet/listener'), config=Path('/etc/tg-triage/listener.toml'),
                     state_dir=Path('/var/lib/agentfleet/tg'), unit='tg-triage', other_unit='tg-nailhub'),
    'nailhub': dict(code_dir=Path('/opt/agentfleet/nailhub'), config=Path('/etc/nailhub/nailhub.toml'),
                    state_dir=Path('/var/lib/agentfleet/nailhub'), unit='tg-nailhub', other_unit='tg-triage'),
}
LISTENER_ADMIN = 'tg-triage-admin.service'
LISTENER_HELPER = 'tg-triage-secretd.service'
LISTENER_WEB_UNITS = (LISTENER_ADMIN, LISTENER_HELPER)
LISTENER_HELPER_SOURCE = 'tg_triage/secretd.py'
LISTENER_HELPER_STAGE = 'listener/src/' + LISTENER_HELPER_SOURCE
LISTENER_STORE_SOURCE = 'tg_triage/secrets_store.py'
LISTENER_STORE_STAGE = 'listener/src/' + LISTENER_STORE_SOURCE
LISTENER_SYNC_SOURCE = 'tg_triage/code_sync_service.py'
LISTENER_SYNC_STAGE = 'listener/src/' + LISTENER_SYNC_SOURCE
LISTENER_SYNC_STATUS_SOURCE = 'tg_triage/code_sync_status.py'
LISTENER_SYNC_STATUS_STAGE = 'listener/src/' + LISTENER_SYNC_STATUS_SOURCE
LISTENER_SYNC_SERVICE = 'tg-triage-code-sync.service'
LISTENER_SYNC_TIMER = 'tg-triage-code-sync.timer'
LISTENER_SYNC_UNITS = (LISTENER_SYNC_SERVICE, LISTENER_SYNC_TIMER)
LISTENER_SYNC_UNIT_DIR = Path('/etc/systemd/system')
LISTENER_SYNC_WAIT_S = 275
# Codex App Server transport for Code Repro. Installed only when the staged
# wheel carries the wiring module, and installed inert: the operator enables it.
LISTENER_APP_SOURCE = 'tg_triage/repro_app_server.py'
LISTENER_APP_STAGE = 'listener/src/' + LISTENER_APP_SOURCE
LISTENER_APP_SOCKET = 'tg-triage-codex-app.socket'
LISTENER_APP_SERVICE = 'tg-triage-codex-app@.service'
LISTENER_APP_UNITS = (LISTENER_APP_SOCKET, LISTENER_APP_SERVICE)
LISTENER_APP_INSTANCES = 'tg-triage-codex-app@*.service'
LISTENER_APP_USER = 'codexapp'
LISTENER_APP_VERSION = '0.169.1'
LISTENER_APP_ROOT = Path('/opt/codex-app')
LISTENER_APP_PACKAGE = LISTENER_APP_ROOT / 'node_modules/@openai/codex/package.json'
LISTENER_APP_CLI = LISTENER_APP_ROOT / 'node_modules/.bin/codex'
LISTENER_APP_SOCKET_DIR = Path('/run/tg-triage-codex-app')
# Group of the socket and of its directory. No one is a member in /etc/group: only
# tg-triage.service receives it (through its drop-in, SupplementaryGroups=), so the admin UI and code sync cannot connect.
LISTENER_APP_CLIENT_GROUP = 'tgcodex'
# The bot unit names no tgcodex at all: `codex-app enable` adds the group and the socket directory
# through this drop-in, after it has checked that the group exists. A unit that names a missing
# group does not start (status 216/GROUP), so the drop-in is the only place that may name it.
LISTENER_APP_DROPIN = Path('/etc/systemd/system/tg-triage.service.d/codex-app.conf')
LISTENER_APP_DROPIN_SOURCE = Path(__file__).resolve().parents[1] / 'systemd/tg-triage.service.d/codex-app.conf'
LISTENER_APP_DROPIN_LINES = ('[Service]', 'SupplementaryGroups=' + LISTENER_APP_CLIENT_GROUP,
                             'ReadWritePaths=-' + LISTENER_APP_SOCKET_DIR.as_posix())
# The relay runs as codexapp from the Listener venv, so codexapp must be able to read it.
LISTENER_APP_RELAY_PYTHON = Path('/opt/agentfleet/listener/.venv/bin/python')
LISTENER_APP_RELAY_SOURCE = 'tg_triage/codex_app_relay.py'
LISTENER_APP_HOME = Path('/var/lib/tg-triage-codex')
LISTENER_APP_WORKSPACE = Path('/var/lib/tg-triage-codex-workspace')
LISTENER_AUDIT = Path('/var/lib/tg-triage-audit/secrets-audit.log')
LISTENER_LEGACY_AUDIT = Path('/var/log/tg-triage/secrets-audit.log')
LISTENER_AUDIT_MARK = '.audit-var-lib'
SECRET_JOBS = Path('/var/lib/tg-triage-secretd/jobs.sqlite3')


class DeploymentError(RuntimeError):
    pass


class GuardError(DeploymentError):
    pass


def listener_secrets_dir(config):
    try:
        secrets = tomllib.loads(config.read_text(encoding='utf-8')).get('secrets', {})
        path = Path(secrets.get('dir', '/etc/tg-triage/secrets'))
    except (OSError, ValueError, TypeError, AttributeError):
        raise DeploymentError('Cannot resolve Listener secrets directory') from None
    if not path.is_absolute() or '..' in path.parts or path.as_posix().startswith('//'):
        raise DeploymentError('Listener secrets directory must be canonical and absolute')
    return path


def _configured_listener_audit(config):
    try:
        value = tomllib.loads(config.read_text(encoding='utf-8')).get('secrets', {}).get('audit_log')
        path = None if value is None else Path(value.strip())
    except (OSError, ValueError, TypeError, AttributeError):
        raise DeploymentError('Cannot resolve Listener audit path') from None
    if path is not None and (not path.is_absolute() or '..' in path.parts or path.as_posix().startswith('//')):
        raise DeploymentError('Listener audit path must be canonical and absolute')
    return path


def _uses_var_lib_audit(source):
    if source is None:
        return False
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        raise DeploymentError('Cannot verify Listener audit default from target code') from None
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'DEFAULT_AUDIT_LOG'
                                                      for target in statement.targets):
            value = statement.value
            return (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == 'Path'
                    and len(value.args) == 1 and isinstance(value.args[0], ast.Constant)
                    and isinstance(value.args[0].value, str) and Path(value.args[0].value) == LISTENER_AUDIT)
    return False


def listener_audit_path(config, store_source):
    configured = _configured_listener_audit(config)
    if configured in (None, LISTENER_LEGACY_AUDIT):
        return LISTENER_AUDIT if _uses_var_lib_audit(store_source()) else LISTENER_LEGACY_AUDIT
    return configured


def check_listener_audit_target(config, target_config, store_source, *, allow_change=False):
    """Called under the shared writer lock. A release swap must not revive the archived writer."""
    try:
        target = listener_audit_path(target_config, store_source)
        for path in (listener_secrets_dir(config) / LISTENER_AUDIT_MARK, LISTENER_AUDIT):
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            break
        else:
            return target, False  # New audit dir is not a preflight dependency.
        current = _configured_listener_audit(config)
        if current in (None, LISTENER_LEGACY_AUDIT):
            current = LISTENER_AUDIT
    except OSError:
        raise DeploymentError('Cannot verify Listener audit path for deploy/rollback') from None
    if target != current and not allow_change:
        raise DeploymentError('Target would change the active Listener audit path after cutover')
    return target, target != current


def has_listener_audit_fingerprint(config):
    marker = listener_secrets_dir(config) / LISTENER_AUDIT_MARK
    try:
        info = marker.lstat()
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size < 512:
            return False
        record = json.loads(marker.read_bytes())
        fingerprint = record['legacy']
        digest = record['legacy_sha256']
        return record['version'] == 1 and ((fingerprint is None and digest is None) or (
            isinstance(fingerprint, list) and len(fingerprint) == 4
            and all(type(value) is int for value in fingerprint) and min(fingerprint[:3]) >= 0
            and isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest) is not None))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


@contextmanager
def listener_writer_lock(config, *, test_paths=False):
    """Use the existing secrets.store writer inode. Open safely even against a GĐ1 wheel."""
    if sys.platform != 'linux':
        raise DeploymentError('Listener deploy requires a Linux secrets writer lock')
    import fcntl

    directory = listener_secrets_dir(config)
    owner = os.geteuid() if test_paths else 0
    fd = lock = None
    try:
        if directory.resolve(strict=True) != directory:
            raise DeploymentError('Listener secrets directory is not canonical')
        if not test_paths:
            for parent in directory.parents:
                info = parent.stat(follow_symlinks=False)
                if (info.st_uid != 0 or info.st_mode & 0o022
                        or not stat.S_ISDIR(info.st_mode)):
                    raise DeploymentError('Listener secrets directory has an unsafe parent')
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        metadata = os.fstat(fd)
        if metadata.st_uid != owner or metadata.st_mode & 0o022:
            raise DeploymentError('Listener secrets directory is not protected')
        lock = os.open('.lock', os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
                       | os.O_NONBLOCK, 0o600, dir_fd=fd)
        metadata = os.fstat(lock)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != owner
                or stat.S_IMODE(metadata.st_mode) != 0o600):
            raise DeploymentError('Listener secrets writer lock is not protected')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DeploymentError('Listener secrets writer busy; retry after the rotation finishes') from None
        yield directory
    finally:
        if lock is not None:
            os.close(lock)
        if fd is not None:
            os.close(fd)


def check_secret_recovery(path=None, *, owner=0):
    """Refuse to replace the helper while a durably admitted job needs recovery."""
    path = SECRET_JOBS if path is None else path
    try:
        info = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return  # GĐ1 has no job database.
    if (not stat.S_ISREG(info.st_mode)
            or (os.name == 'posix' and (info.st_uid != owner or stat.S_IMODE(info.st_mode) != 0o600))):
        raise DeploymentError('Listener secret job ledger is not protected')
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            unresolved = db.execute(
                "SELECT id, recovery FROM jobs WHERE phase != 'done' OR recovery = 1 ORDER BY id").fetchall()
        latched = [job_id for job_id, recovery in unresolved if recovery == 1]
        for job_id in latched:
            parsed = uuid.UUID(job_id)
            if parsed.version != 4 or str(parsed) != job_id:
                raise ValueError()
    except (sqlite3.Error, ValueError, TypeError, AttributeError):
        raise DeploymentError('Cannot read Listener secret job ledger safely') from None
    if unresolved:
        message = 'Listener secret job requires reconciliation before deploy/rollback'
        if latched:
            message += '; latched recovery IDs: ' + ', '.join(latched)
        raise DeploymentError(message)


def check_listener_web_accounts():
    """Check the identities required by GĐ2 before any service or code changes."""
    try:
        import grp
        import pwd
    except ImportError:
        raise DeploymentError('Listener GĐ2 provisioning requires Linux account lookups') from None
    try:
        ipc = grp.getgrnam('tg-triage-admin-ipc')
    except KeyError:
        raise DeploymentError('Missing Listener GĐ2 group tg-triage-admin-ipc; provision it before deploy') from None
    try:
        probe_group = grp.getgrnam('tg-triage-probe')
    except KeyError:
        raise DeploymentError('Missing Listener GĐ2 group tg-triage-probe; provision it before deploy') from None
    try:
        probe = pwd.getpwnam('tg-triage-probe')
    except KeyError:
        raise DeploymentError('Missing Listener GĐ2 user tg-triage-probe; provision it before deploy') from None
    try:
        listener = pwd.getpwnam('tglistener')
        listener_group = grp.getgrnam('tglistener')
    except KeyError:
        raise DeploymentError('Missing Listener service identity tglistener') from None
    if (ipc.gr_gid in (0, listener.pw_gid, listener_group.gr_gid)
            or 'tglistener' in ipc.gr_mem or 'tg-triage-probe' in ipc.gr_mem):
        raise DeploymentError('Unsafe Listener GĐ2 group tg-triage-admin-ipc configuration')
    if (probe.pw_uid in (0, listener.pw_uid) or probe.pw_gid != probe_group.gr_gid
            or probe_group.gr_gid in (0, ipc.gr_gid, listener.pw_gid, listener_group.gr_gid)
            or Path(probe.pw_shell).name != 'nologin'):
        raise DeploymentError('Unsafe Listener GĐ2 user tg-triage-probe configuration')


def check_codex_app_account():
    """Stop before any change when the App Server identity is missing. Never creates it."""
    try:
        import grp
        import pwd
    except ImportError:
        raise DeploymentError('Codex App Server provisioning requires Linux account lookups') from None
    hint = ('; provision it first: sudo useradd --system --user-group --no-create-home '
            '--home-dir /nonexistent --shell /usr/sbin/nologin ' + LISTENER_APP_USER)
    try:
        app = pwd.getpwnam(LISTENER_APP_USER)
        app_group = grp.getgrnam(LISTENER_APP_USER)
    except KeyError:
        raise DeploymentError('Missing Codex App Server user ' + LISTENER_APP_USER + hint) from None
    try:
        listener = pwd.getpwnam('tglistener')
        listener_group = grp.getgrnam('tglistener')
    except KeyError:
        raise DeploymentError('Missing Listener service identity tglistener') from None
    if (app.pw_uid == 0 or app.pw_uid == listener.pw_uid or app.pw_gid != app_group.gr_gid
            or app_group.gr_gid in (0, listener.pw_gid, listener_group.gr_gid)
            or 'tglistener' in app_group.gr_mem or Path(app.pw_shell).name != 'nologin'):
        raise DeploymentError('Unsafe Codex App Server user ' + LISTENER_APP_USER
                              + ' configuration (needs its own non-root UID/GID, nologin shell, '
                              'and tglistener must not be in its group)')
    try:
        client_group = grp.getgrnam(LISTENER_APP_CLIENT_GROUP)
    except KeyError:
        raise DeploymentError('Missing Codex App Server client group ' + LISTENER_APP_CLIENT_GROUP
                              + '; provision it first (no members): sudo groupadd --system '
                              + LISTENER_APP_CLIENT_GROUP) from None
    # Whoever is in this group can talk to the App Server, so it must have no member at all: not in
    # /etc/group, and not as the primary group of any account. Only tg-triage.service receives it.
    if (client_group.gr_gid in (0, listener.pw_gid, listener_group.gr_gid, app_group.gr_gid)
            or client_group.gr_mem or any(entry.pw_gid == client_group.gr_gid for entry in pwd.getpwall())):
        raise DeploymentError('Unsafe Codex App Server client group ' + LISTENER_APP_CLIENT_GROUP
                              + ' configuration (needs its own non-root GID, no members in /etc/group '
                              'and no account with it as primary group)')
    return app, app_group, client_group


def check_codex_app_relay(python=LISTENER_APP_RELAY_PYTHON, *, stat_fn=os.stat, modules=None, owner=0,
                          realpath=os.path.realpath, pth_files=None):
    """The relay runs as codexapp from the Listener venv: it must be able to import it, and nobody
    but root may be able to change what it imports.

    Reachability: codexapp shares no group with the venv owner, so 'other' needs search on every
    directory down to the interpreter and on every directory of the real import path (venv, lib,
    pythonX.Y, site-packages, tg_triage), read and execute on the interpreter, and read on the
    installed relay module, the package `__init__.py` and every `*.pth` file.

    Integrity: each of these belongs to root and is not writable by group or other, or any account
    able to write there could run its own code as codexapp (which holds the OpenAI token): the relay
    file and its directories up to the venv root, the interpreter (and the file a symlink resolves
    to), the `bin` directory, `tg_triage/__init__.py`, every `*.pth` in site-packages (they run code
    at start-up), and the directory that holds the venv."""
    venv = python.parent.parent
    if modules is None:
        modules = sorted(venv.glob('lib/python3*/site-packages/' + LISTENER_APP_RELAY_SOURCE))
    if pth_files is None:
        pth_files = sorted({pth for module in modules for pth in module.parent.parent.glob('*.pth')})
    needs = [(parent, 0o001) for parent in python.parents if parent != parent.parent]
    needs.append((python, 0o005))
    guarded = [python, Path(realpath(python)), python.parent, venv.parent]
    for module in modules:
        inside = [parent for parent in module.parents if parent == venv or venv in parent.parents]
        init = module.parent / '__init__.py'
        needs.extend((parent, 0o001) for parent in inside)
        needs.extend((path, 0o004) for path in (module, init))
        guarded.extend([module, init, *inside])
    needs.extend((pth, 0o004) for pth in pth_files)
    guarded.extend(pth_files)
    try:
        refused = [path for path, bits in needs if stat_fn(path).st_mode & bits != bits]
        unsafe = [path for path in dict.fromkeys(guarded)
                  if stat_fn(path).st_uid != owner or stat_fn(path).st_mode & 0o022]
    except OSError:
        raise DeploymentError('Cannot read the Listener venv at ' + str(venv) + '; the relay needs it') from None
    if not modules or refused:
        raise DeploymentError(
            'codexapp cannot run the relay from ' + str(python) + ': '
            + ('the wheel with ' + LISTENER_APP_RELAY_SOURCE + ' is not installed in the venv'
               if not modules else 'no world read/search permission on ' + str(refused[0]))
            + '; the Listener venv must be readable by other users')
    if unsafe:
        raise DeploymentError(
            'Unsafe Codex App Server relay installation: ' + str(unsafe[0]) + ' must be owned by uid '
            + str(owner) + ' and not writable by group or other, because codexapp imports the relay from it')


def read_codex_app_dropin(source=None):
    """The reviewed drop-in text, accepted only when its settings are exactly the expected ones
    (comments aside). The installed copy is this text with LF line ends."""
    source = LISTENER_APP_DROPIN_SOURCE if source is None else source
    try:
        if not source.is_file() or source.stat().st_size > 4096:
            raise ValueError()
        text = source.read_text(encoding='utf-8')
    except (OSError, ValueError, UnicodeError):
        raise DeploymentError('Cannot read the Codex App Server drop-in ' + str(source)) from None
    lines = text.splitlines()
    settings = tuple(line.strip() for line in lines if line.strip() and not line.lstrip().startswith('#'))
    if settings != LISTENER_APP_DROPIN_LINES:
        raise DeploymentError('Unexpected Codex App Server drop-in settings in ' + str(source)
                              + '; expected exactly ' + ', '.join(LISTENER_APP_DROPIN_LINES))
    return '\n'.join(lines) + '\n'


def install_codex_app_dropin(text, target=None):
    """Atomic write of the drop-in. Refuses a symlink or non-file in the way."""
    target = LISTENER_APP_DROPIN if target is None else target
    if (target.parent.is_symlink() or target.is_symlink()
            or (target.exists() and not target.is_file())):
        raise DeploymentError('Cannot replace a symlink or non-file for the Codex App Server drop-in')
    target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.codex-app-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text.encode('utf-8'))
        temporary.chmod(0o644)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def remove_codex_app_dropin(target=None):
    target = LISTENER_APP_DROPIN if target is None else target
    if target.is_dir() and not target.is_symlink():
        raise DeploymentError('Cannot remove a directory in place of the Codex App Server drop-in')
    target.unlink(missing_ok=True)


def codex_app_group_exists(name):
    try:
        import grp
    except ImportError:
        raise DeploymentError('The Codex App Server drop-in check requires Linux group lookups') from None
    try:
        grp.getgrnam(name)
    except KeyError:
        return False
    return True


def check_codex_app_dropin(path=None, *, group_exists=None):
    """Stop before the bot is stopped when the installed drop-in names a group that is gone.
    systemd would refuse to start the bot afterwards (216/GROUP). No drop-in, nothing to check."""
    path = LISTENER_APP_DROPIN if path is None else path
    group_exists = codex_app_group_exists if group_exists is None else group_exists
    if os.path.lexists(path) and not group_exists(LISTENER_APP_CLIENT_GROUP):
        raise DeploymentError('Codex App Server drop-in ' + str(path) + ' gives tg-triage the group '
                              + LISTENER_APP_CLIENT_GROUP + ', which does not exist, so the bot would '
                              'not start; recreate it (sudo groupadd --system ' + LISTENER_APP_CLIENT_GROUP
                              + ') or run codex-app disable first')


def check_codex_app_cli(package=LISTENER_APP_PACKAGE, cli=LISTENER_APP_CLI, *, owner=0):
    """Read the pinned version from the installed package. Nothing is executed or installed."""
    try:
        info = package.stat()
        launcher = cli.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_size > 65536
                or (os.name == 'posix' and (info.st_uid != owner or info.st_mode & 0o022))):
            raise ValueError()
        record = json.loads(package.read_text(encoding='utf-8'))
        name, version = record['name'], record['version']
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        raise DeploymentError('Codex CLI ' + LISTENER_APP_VERSION + ' is not installed under '
                              + str(LISTENER_APP_ROOT) + '; install it as root first (see deploy/README.md)') from None
    if os.name == 'posix' and (launcher.st_uid != owner or launcher.st_mode & 0o022):
        raise DeploymentError('Codex CLI launcher must be root-owned and not group/world writable')
    if name != '@openai/codex' or version != LISTENER_APP_VERSION:
        raise DeploymentError('Codex CLI version mismatch: found ' + str(version)[:32] + ', required '
                              + LISTENER_APP_VERSION + '; the deploy never installs or upgrades it')


def check_codex_app_directories(app, app_group, client_group, *, lstat=os.lstat, listdir=os.listdir):
    """Contract 5-bis of the App Server wiring: socket dir (root-owned, group tgcodex), CODEX_HOME and
    the empty workspace."""
    expected = ((LISTENER_APP_SOCKET_DIR, 0o750, 0, client_group.gr_gid),
                (LISTENER_APP_HOME, 0o700, app.pw_uid, app_group.gr_gid),
                (LISTENER_APP_WORKSPACE, 0o555, 0, 0))
    for path, mode, uid, gid in expected:
        try:
            info = lstat(path)
        except OSError:
            raise DeploymentError('Missing ' + str(path) + '; install tmpfiles and run '
                                  'systemd-tmpfiles --create /etc/tmpfiles.d/agentfleet.conf') from None
        if (not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != mode
                or info.st_uid != uid or info.st_gid != gid):
            raise DeploymentError('Unexpected owner/mode on ' + str(path) + '; expected '
                                  + format(mode, '04o') + ' uid ' + str(uid) + ' gid ' + str(gid))
    try:
        entries = listdir(LISTENER_APP_WORKSPACE)
    except OSError:
        raise DeploymentError('Cannot list ' + str(LISTENER_APP_WORKSPACE)) from None
    if entries:
        raise DeploymentError('Codex App Server workspace must stay empty: ' + str(LISTENER_APP_WORKSPACE))


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def requirement(value):
    match = re.match(r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[([^]]+)\])?', value)
    if match is None:
        raise GuardError('Invalid declared requirement: ' + value)
    return normalize(match[1]), frozenset(x.strip() for x in (match[2] or '').split(',') if x.strip())


def marker_matches(value, extras):
    if ';' not in value:
        return True
    expression = value.split(';', 1)[1].strip()
    environment = {'python_version': platform.python_version_tuple()[0] + '.' + platform.python_version_tuple()[1],
                   'python_full_version': platform.python_version(), 'sys_platform': sys.platform,
                   'os_name': os.name, 'platform_machine': platform.machine(),
                   'platform_system': platform.system(), 'platform_release': platform.release(),
                   'platform_version': platform.version(), 'platform_python_implementation': platform.python_implementation(),
                   'implementation_name': sys.implementation.name, 'implementation_version': platform.python_version()}
    versions = {'python_version', 'python_full_version', 'implementation_version'}
    try:
        tree = ast.parse(expression, mode='eval')
        def evaluate(node, extra):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
            if isinstance(node, ast.Name):
                return extra if node.id == 'extra' else environment[node.id]
            if isinstance(node, ast.BoolOp):
                values = [bool(evaluate(child, extra)) for child in node.values]
                if isinstance(node.op, ast.And):
                    return all(values)
                if isinstance(node.op, ast.Or):
                    return any(values)
            if isinstance(node, ast.Compare) and len(node.ops) == 1:
                left, right = evaluate(node.left, extra), evaluate(node.comparators[0], extra)
                op = node.ops[0]
                if isinstance(op, ast.In): return left in right
                if isinstance(op, ast.NotIn): return left not in right
                if any(isinstance(n, ast.Name) and n.id in versions for n in (node.left, node.comparators[0])):
                    left, right = tuple(int(x) for x in left.split('.')), tuple(int(x) for x in right.split('.'))
                if isinstance(op, ast.Eq): return left == right
                if isinstance(op, ast.NotEq): return left != right
                if isinstance(op, ast.Lt): return left < right
                if isinstance(op, ast.LtE): return left <= right
                if isinstance(op, ast.Gt): return left > right
                if isinstance(op, ast.GtE): return left >= right
            raise ValueError('Unsupported marker')
        return any(evaluate(tree.body, extra) for extra in ('', *extras))
    except (SyntaxError, KeyError, ValueError, TypeError):
        raise GuardError('Cannot safely evaluate dependency marker: ' + expression) from None


def guard_environment(site_paths, package, declared, *, new_wheel=None, prefix=None, allow_removed=()):
    """Inspect RECORD ownership and active transitive requirements, without importing packages."""
    sites = [Path(p) for p in site_paths]
    distributions = {}
    for dist in importlib.metadata.distributions(path=[str(p) for p in sites]):
        name = normalize(dist.metadata['Name'])
        if name in distributions:
            raise GuardError('Duplicate installed distribution: ' + name)
        distributions[name] = dist
    primary = normalize(package)
    allowed = {primary, 'pip', 'setuptools'}
    pending = [requirement(value) for value in declared if marker_matches(value, ())]
    visited = set()
    while pending:
        name, extras = pending.pop()
        if (name, extras) in visited:
            continue
        visited.add((name, extras))
        if name not in distributions:
            raise GuardError('Missing declared dependency: ' + name)
        allowed.add(name)
        pending += [requirement(value) for value in distributions[name].requires or () if marker_matches(value, extras)]
    records = set()
    primary_records = set()
    allowed_top = set()
    for name, dist in distributions.items():
        if name not in allowed:
            continue
        if dist.files is None:
            raise GuardError('Installed distribution has no RECORD: ' + name)
        for relative in dist.files:
            candidate = Path(dist.locate_file(relative)).resolve()
            records.add(candidate)
            if name == primary:
                primary_records.add(candidate)
            for site in sites:
                if candidate.is_relative_to(site.resolve()):
                    parts = candidate.relative_to(site.resolve()).parts
                    if parts:
                        allowed_top.add(parts[0])
    findings = []
    allowed_removed = []
    removal_allowlist = frozenset(allow_removed)  # Exact RECORD paths; no globs or directory prefixes.
    if new_wheel is not None and primary in distributions:
        if prefix is None:
            raise GuardError('Target prefix required to compare installed RECORD with new wheel')
        expected = set()
        info_files = set()
        with zipfile.ZipFile(new_wheel) as wheel:
            for name in wheel.namelist():
                parts = PurePosixPath(name).parts
                if parts[0].endswith('.data'):
                    if parts[1] != 'data':
                        raise GuardError('Unsupported wheel data scheme')
                    expected.add(Path(prefix).joinpath(*parts[2:]).resolve())
                elif parts[0].endswith('.dist-info'):
                    info_files.add(PurePosixPath(*parts[1:]).as_posix())
                else:
                    expected.update(site.joinpath(*parts).resolve() for site in sites)
        dist = distributions[primary]
        allowed_sources = {Path(dist.locate_file(value)).resolve() for value in removal_allowlist
                           if PurePosixPath(value).suffix == '.py'}
        for relative in dist.files:
            parts = PurePosixPath(str(relative).replace('\\', '/')).parts
            candidate = Path(dist.locate_file(relative)).resolve()
            if parts[0].endswith('.dist-info'):
                name = PurePosixPath(*parts[1:]).as_posix()
                # pip owns these installation receipts, not the wheel payload.
                if name in info_files or name in ('INSTALLER', 'REQUESTED', 'direct_url.json'):
                    continue
            if candidate in expected:
                continue
            if candidate.suffix == '.pyc':
                try:
                    source = Path(importlib.util.source_from_cache(str(candidate)))
                except ValueError:
                    source = candidate.with_suffix('.py')
                if source.resolve() in expected:
                    continue  # pip regenerates bytecode for a retained source file.
                if source.resolve() in allowed_sources:
                    allowed_removed.append(str(relative))
                    continue
            if str(relative) in removal_allowlist:
                allowed_removed.append(str(relative))
            else:
                findings.append('recorded file absent from new wheel: ' + str(relative))
    for site in sites:
        package_dir = site / package
        if package_dir.is_symlink():
            findings.append('symlinked package root: ' + str(package_dir))
        if package_dir.exists():
            for item in package_dir.rglob('*'):
                if item.is_symlink() or (item.is_file() and item.resolve() not in primary_records):
                    findings.append('unrecorded package file: ' + str(item))
                elif item.is_dir() and not any(p.is_relative_to(item.resolve()) for p in primary_records):
                    findings.append('unrecorded package directory: ' + str(item))
        for item in site.iterdir():
            name = item.name
            if name == '__pycache__' or name.endswith(('.dist-info', '.egg-info', '.data')):
                continue
            importable = ((item.is_dir() and name.isidentifier()) or
                          (item.is_file() and item.suffix in ('.py', '.pyw', '.so', '.pyd') and name.split('.')[0].isidentifier()))
            # A .pth file can load arbitrary code at interpreter startup too.
            if item.is_symlink() and (name.isidentifier() or importable):
                findings.append('symlinked top-level importable: ' + str(item))
            if (importable or item.suffix == '.pth') and name not in allowed_top:
                findings.append('unknown top-level importable: ' + str(item))
    if findings:
        raise GuardError('Venv guard refused deployment:\n' + '\n'.join(sorted(set(findings))))
    return {'distributions': sorted(name for name in distributions if name in allowed), 'findings': [],
            'allowed_removed': sorted(set(allowed_removed))}


@dataclass(frozen=True)
class Settings:
    service: str
    stage: Path
    code_dir: Path
    config: Path
    state_dir: Path
    backup_root: Path
    python: str
    site_paths: tuple
    prefix: Path
    unit: str
    other_unit: str
    db_path: Path | None = None
    systemctl: str = 'systemctl'
    journalctl: str = 'journalctl'
    health_wait: float = 30
    ready_timeout: float = 60
    ready_poll: float = 1
    test_paths: bool = False
    allow_removed: tuple[str, ...] = ()

    @property
    def package(self):
        return SERVICES[self.service]

    def database(self):
        if self.db_path is not None:
            return self.db_path
        if self.service == 'listener':
            return self.state_dir / 'triage.sqlite3'
        data = tomllib.loads(self.config.read_text(encoding='utf-8'))
        return Path(data['worker']['db_path'])

    def validate(self):
        if not self.test_paths:
            for name,value in DEFAULTS[self.service].items():
                if getattr(self,name) != value:
                    raise DeploymentError('Unit/path overrides require --test-paths: ' + name)
            if self.prefix != self.code_dir / '.venv' or self.db_path is not None:
                raise DeploymentError('Venv/database overrides require --test-paths')
            if self.backup_root != Path('/var/backups/agentfleet') or self.systemctl != 'systemctl' or self.journalctl != 'journalctl':
                raise DeploymentError('Command/backup overrides require --test-paths')
            if self.health_wait < 30 or self.ready_timeout != 60:
                raise DeploymentError('Production health wait must be >=30s and readiness timeout 60s')
        if self.unit == self.other_unit:
            raise DeploymentError('Target and other unit must differ')
        if self.code_dir.resolve() == Path(self.code_dir.anchor):
            raise DeploymentError('Target code cannot be a filesystem root')
        if not self.code_dir.is_absolute() or self.code_dir.is_symlink() or not self.code_dir.is_dir():
            raise DeploymentError('Existing absolute target code directory required')
        if self.state_dir.is_symlink() or not self.state_dir.is_dir():
            raise DeploymentError('Existing non-symlink service state directory required')
        if self.state_dir.resolve().is_relative_to(self.code_dir.resolve()) or self.code_dir.resolve().is_relative_to(self.state_dir.resolve()):
            raise DeploymentError('State and code trees must be separate for safe code-only rollback')
        if not self.config.is_file() or self.config.is_symlink():
            raise DeploymentError('Existing regular target configuration required')
        if self.stage.resolve().is_relative_to(self.code_dir.resolve()) or self.backup_root.resolve().is_relative_to(self.code_dir.resolve()):
            raise DeploymentError('Stage/backups must be outside the code being backed up')
        if self.code_dir.resolve().is_relative_to(self.backup_root.resolve()):
            raise DeploymentError('Code must be outside the backup tree')
        if not self.prefix.resolve().is_relative_to(self.code_dir.resolve()):
            raise DeploymentError('Target venv must be inside target code directory')
        for site in self.site_paths:
            if not Path(site).resolve().is_relative_to(self.prefix.resolve()):
                raise DeploymentError('Site-packages must belong to target venv')
        if self.health_wait < 0 or self.ready_timeout <= 0 or self.ready_poll <= 0:
            raise DeploymentError('Invalid health wait')


def command(args, *, cwd=None, env=None, timeout=None):
    return subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True, timeout=timeout)


def owner_info(path):
    info = path.stat()
    return {'uid': info.st_uid, 'gid': info.st_gid, 'mode': info.st_mode & 0o777}


def restore_owner(path, info):
    path.chmod(info['mode'])
    if os.name == 'posix':
        os.chown(path, info['uid'], info['gid'])


@dataclass
class WebResume:
    # Record only previously active units whose stop was attempted. A failed
    # stop has an uncertain outcome and needs a fresh state read before start.
    units: dict[str, bool] = field(default_factory=dict)
    code_ready: bool = True
    audit_path: Path | None = None
    defer_on_success: bool = False
    rollback_report: dict | None = None


class Deployment:
    def __init__(self, settings, *, runner=command, sleep=time.sleep, clock=time.monotonic,
                 writer_lock=None, recovery_check=None, provisioning_check=None, app_account_check=None,
                 app_dropin_check=None):
        self.settings = settings
        self.runner = runner
        self.sleep = sleep
        self.clock = clock
        self.writer_lock = listener_writer_lock if writer_lock is None else writer_lock
        self.recovery_check = check_secret_recovery if recovery_check is None else recovery_check
        self.provisioning_check = (check_listener_web_accounts if provisioning_check is None
                                   else provisioning_check)
        self.app_account_check = check_codex_app_account if app_account_check is None else app_account_check
        self.app_dropin_check = check_codex_app_dropin if app_dropin_check is None else app_dropin_check

    def system(self, verb):
        return self.runner([self.settings.systemctl, verb, self.settings.unit])

    def listener_sync_unit_bytes(self, commit, unit):
        # The wheel stage excludes these root-level units. Read each blob
        # from the verified stage commit, not from the checkout worktree.
        if not re.fullmatch(r'[0-9a-f]{40}', commit):
            raise DeploymentError('Cannot identify the staged Listener sync units')
        source = 'systemd/' + unit
        repo = Path(__file__).resolve().parents[1]
        git = ['git', '--no-pager', '--no-replace-objects', '-C', str(repo),
               '-c', 'safe.directory=' + str(repo)]
        try:
            entry = self.runner([*git, 'ls-tree', '--full-tree', commit, '--', source],
                                timeout=15).stdout.rstrip('\n')
            if not re.fullmatch(r'100644 blob [0-9a-f]{40}\t' + re.escape(source), entry):
                raise ValueError()
            return self.runner([*git, 'cat-file', 'blob', commit + ':' + source],
                               timeout=15).stdout.encode('utf-8')
        except (OSError, subprocess.SubprocessError, ValueError):
            raise DeploymentError('Cannot read Listener sync unit from the verified stage commit: ' + unit) from None

    def listener_sync_state(self, unit):
        args = [self.settings.systemctl, 'show', unit,
                '--property=LoadState', '--property=ActiveState', '--property=UnitFileState']
        try:
            result = self.runner(args, timeout=15)
        except subprocess.CalledProcessError as error:
            result = error
        except (OSError, subprocess.TimeoutExpired):
            raise DeploymentError('Cannot read Listener sync unit state: ' + unit) from None
        state = dict(line.split('=', 1) for line in (result.stdout or '').splitlines() if '=' in line)
        if state.get('LoadState') == 'not-found' and not state.get('UnitFileState', '').startswith('masked'):
            return None
        if self.sync_masked(state):
            return state
        if (isinstance(result, subprocess.CalledProcessError)
                or not state.get('LoadState') or not state.get('ActiveState') or 'UnitFileState' not in state):
            raise DeploymentError('Cannot confirm Listener sync unit state: ' + unit)
        return state

    @staticmethod
    def sync_masked(state):
        return state is not None and any(state.get(key, '').startswith('masked')
                                         for key in ('LoadState', 'UnitFileState'))

    @staticmethod
    def check_sync_unit_paths():
        for unit in LISTENER_SYNC_UNITS:
            path = LISTENER_SYNC_UNIT_DIR / unit
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise DeploymentError('Cannot replace a symlink, mask or non-file for Listener sync: ' + unit)

    @staticmethod
    def check_app_unit_paths():
        for unit in LISTENER_APP_UNITS:
            path = LISTENER_SYNC_UNIT_DIR / unit
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise DeploymentError('Cannot replace a symlink, mask or non-file for Codex App Server: ' + unit)

    def app_module_installed(self):
        return any((Path(site) / LISTENER_APP_SOURCE).is_file() for site in self.settings.site_paths)

    def codex_app_required(self):
        """Only a host that uses the App Server needs its user and group: one whose installed config
        says `transport = "app_server"`, or whose socket unit is enabled or running. A host on the
        router transport is never blocked by them."""
        try:
            table = tomllib.loads(self.settings.config.read_text(encoding='utf-8')).get('code_repro', {})
            if table.get('transport') == 'app_server':
                return True
        except (OSError, ValueError, AttributeError):
            return True  # An unreadable config cannot prove the host is off the App Server.
        state = self.listener_sync_state(LISTENER_APP_SOCKET)
        return state is not None and (state.get('UnitFileState', '').startswith('enabled')
                                      or state.get('ActiveState') == 'active')

    def disable_codex_app(self):
        """Stop accepting connections and end live ones. Unit files stay installed."""
        socket = self.listener_sync_state(LISTENER_APP_SOCKET)
        if socket is None:
            return
        self.listener_sync_system('stop', LISTENER_APP_SOCKET)
        if not self.sync_masked(socket):
            options = ('--runtime',) if socket['UnitFileState'] == 'enabled-runtime' else ()
            self.listener_sync_system('disable', LISTENER_APP_SOCKET, *options)
        try:
            self.runner([self.settings.systemctl, 'stop', LISTENER_APP_INSTANCES], timeout=60)
        except subprocess.CalledProcessError:
            pass  # No live instance matched; the socket is already stopped.
        except (OSError, subprocess.SubprocessError):
            raise DeploymentError('Cannot stop Codex App Server instances') from None

    def listener_sync_system(self, verb, unit, *options):
        try:
            self.runner([self.settings.systemctl, verb, *options, unit], timeout=60)
        except (OSError, subprocess.SubprocessError):
            raise DeploymentError('Cannot apply Listener sync unit action: ' + verb + ' ' + unit) from None

    def wait_listener_sync_idle(self, state):
        deadline = self.clock() + LISTENER_SYNC_WAIT_S
        while state is not None and state.get('ActiveState') not in ('inactive', 'failed'):
            remaining = deadline - self.clock()
            if remaining <= 0:
                raise DeploymentError('Listener code sync is still running; retry after the oneshot finishes')
            self.sleep(min(1, remaining))
            state = self.listener_sync_state(LISTENER_SYNC_SERVICE)

    def disable_listener_sync(self, timer, service):
        if timer is not None:
            self.listener_sync_system('stop', LISTENER_SYNC_TIMER)
            if not self.sync_masked(timer):
                options = ('--runtime',) if timer['UnitFileState'] == 'enabled-runtime' else ()
                self.listener_sync_system('disable', LISTENER_SYNC_TIMER, *options)
        if service is not None:
            self.listener_sync_system('stop', LISTENER_SYNC_SERVICE)

    def restore_listener_sync_timer(self, before):
        if before is None or self.sync_masked(before):
            return
        enabled_states = ('enabled', 'enabled-runtime')
        wanted_enablement = before['UnitFileState'] if before['UnitFileState'] in enabled_states else None
        wanted_active = before['ActiveState'] == 'active'
        current = self.listener_sync_state(LISTENER_SYNC_TIMER)
        if current is None or self.sync_masked(current):
            if wanted_enablement or wanted_active:
                raise DeploymentError('Cannot restore the previous Listener sync timer state')
            return
        current_enablement = current['UnitFileState'] if current['UnitFileState'] in enabled_states else None
        if current_enablement != wanted_enablement:
            if current_enablement:
                options = ('--runtime',) if current_enablement == 'enabled-runtime' else ()
                self.listener_sync_system('disable', LISTENER_SYNC_TIMER, *options)
            if wanted_enablement:
                options = ('--runtime',) if wanted_enablement == 'enabled-runtime' else ()
                self.listener_sync_system('enable', LISTENER_SYNC_TIMER, *options)
        if wanted_active != (current['ActiveState'] == 'active'):
            self.listener_sync_system('start' if wanted_active else 'stop', LISTENER_SYNC_TIMER)

    def install_listener_sync_units(self, units):
        self.check_sync_unit_paths()
        try:
            for unit, content in units.items():
                path = LISTENER_SYNC_UNIT_DIR / unit
                temporary = None
                try:
                    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.code-sync-', delete=False) as stream:
                        temporary = Path(stream.name)
                        stream.write(content)
                    temporary.chmod(0o644)
                    os.replace(temporary, path)
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
            self.runner([self.settings.systemctl, 'daemon-reload'], timeout=60)
        except (OSError, subprocess.SubprocessError):
            raise DeploymentError('Cannot install or reload the Listener sync units') from None

    @contextmanager
    def release_lock(self):
        if self.settings.service != 'listener':
            yield
            return
        with self.writer_lock(self.settings.config, test_paths=self.settings.test_paths):
            self.recovery_check()
            yield

    def web_state(self, unit):
        def parse(output):
            return dict(line.split('=', 1) for line in (output or '').splitlines() if '=' in line)

        try:
            result = self.runner([self.settings.systemctl, 'show', unit, '--property=LoadState',
                                  '--property=ActiveState'], timeout=15)
        except subprocess.CalledProcessError as error:
            if parse(error.stdout).get('LoadState') == 'not-found':
                return None
            raise DeploymentError('Cannot read Listener web unit state: ' + unit) from None
        except (subprocess.TimeoutExpired, OSError):
            raise DeploymentError('Cannot read Listener web unit state: ' + unit) from None
        state = parse(result.stdout)
        if state.get('LoadState') == 'not-found':
            return None
        if state.get('LoadState') != 'loaded' or state.get('ActiveState') not in ('active', 'inactive', 'failed'):
            raise DeploymentError('Cannot confirm Listener web unit state: ' + unit)
        return state['ActiveState']

    def check_helper_audit_mount(self, audit_path):
        try:
            result = self.runner([self.settings.systemctl, 'show', LISTENER_HELPER,
                                  '--property=LoadState', '--property=ReadWritePaths'], timeout=15)
            properties = dict(line.split('=', 1) for line in (result.stdout or '').splitlines() if '=' in line)
            if properties.get('LoadState') != 'loaded':
                raise ValueError()
            mounts = [Path(entry.removeprefix('-')) for entry in shlex.split(properties['ReadWritePaths'])]
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            raise DeploymentError('Cannot verify Listener helper ReadWritePaths') from None
        if not any(path.is_absolute() and '..' not in path.parts and audit_path.parent.is_relative_to(path)
                   for path in mounts):
            raise DeploymentError('Listener helper ReadWritePaths does not cover the selected audit directory')

    @staticmethod
    def helper_audit_ancestors_safe(audit_path):
        try:
            for parent in audit_path.parents:
                info = parent.stat(follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                    return False
        except OSError:
            return False
        return True

    def rollback_helper_block(self, audit_path):
        try:
            self.check_helper_audit_mount(audit_path)
        except DeploymentError:
            return 'audit_mount_unavailable'
        if not self.helper_audit_ancestors_safe(audit_path):
            return 'audit_path_unsafe'
        return None

    @staticmethod
    def defer_rollback_helper(resume, reason):
        resume.units.pop(LISTENER_HELPER, None)
        if resume.rollback_report is not None:
            resume.rollback_report['helper_restart_deferred'] = reason
        print('WARNING: Listener helper kept stopped after rollback (' + reason + ')', file=sys.stderr)

    def live_listener_store(self):
        for site in self.settings.site_paths:
            try:
                return (Path(site) / LISTENER_STORE_SOURCE).read_bytes()
            except FileNotFoundError:
                continue
        return None

    def stop_web_units(self, resume):
        if self.settings.service != 'listener':
            return
        # Read both states before stopping either. A failed read must not
        # leave a previously active service stopped.
        before = {unit: self.web_state(unit) for unit in LISTENER_WEB_UNITS}
        for unit, state in before.items():
            if state is None:
                continue
            if state == 'active':
                resume.units[unit] = False
            try:
                # TimeoutStopSec of the helper is 500s. No wheel replacement until
                # systemd confirms the deliberate stop, even if our client timed out.
                self.runner([self.settings.systemctl, 'stop', unit], timeout=510)
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError):
                raise DeploymentError('Cannot confirm Listener web unit stopped: ' + unit) from None
            if state == 'active':
                resume.units[unit] = True

    def installed_listener_helper(self):
        """Look at the verified current venv after install/restore, not at the stage."""
        installed = False
        for site in set(map(Path, self.settings.site_paths)):
            source = site / LISTENER_HELPER_SOURCE
            try:
                info = source.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue  # bafedbf has no helper entry point.
            if installed or not stat.S_ISREG(info.st_mode) or source.resolve() != source:
                raise DeploymentError('Cannot verify installed Listener helper module')
            if not self.settings.test_paths:
                for path in (source, *source.parents):
                    item = path.stat(follow_symlinks=False)
                    if item.st_uid != 0 or item.st_mode & 0o022:
                        raise DeploymentError('Cannot verify installed Listener helper module')
            installed = True
        return installed

    def backup_listener_module(self, members, module):
        paths = {
            (PurePosixPath('code') / Path(site).resolve().relative_to(self.settings.code_dir.resolve()).as_posix()
             / module).as_posix()
            for site in self.settings.site_paths
        }
        matches = [member for member in members if member.name in paths]
        if len(matches) > 1 or any(not member.isfile() for member in matches):
            raise DeploymentError('Cannot verify Listener module in backup')
        return matches[0] if matches else None

    def start_web_units(self, resume):
        if not resume.units:
            return []
        if not resume.code_ready:
            return ['Listener web units were not resumed because the installed code is unverified']
        failures = []
        helper_ready = False
        for unit in reversed(LISTENER_WEB_UNITS):  # Helper first, then Admin.
            if unit not in resume.units:
                continue
            try:
                if unit == LISTENER_HELPER and not self.installed_listener_helper():
                    continue
                if not resume.units[unit]:
                    # Failing or timing out during stop does not imply stopped.
                    state = self.web_state(unit)
                    if state is None:
                        raise DeploymentError('Listener web unit is missing')
                    if state == 'active':
                        # An outstanding stop could still take effect. Do
                        # not give Admin permission to pull the helper in.
                        continue
                if unit == LISTENER_HELPER and resume.audit_path is not None:
                    if resume.rollback_report is None:
                        self.check_helper_audit_mount(resume.audit_path)
                    else:
                        reason = self.rollback_helper_block(resume.audit_path)
                        if reason:
                            self.defer_rollback_helper(resume, reason)
                            continue
                args = [self.settings.systemctl, 'start', unit]
                if unit == LISTENER_ADMIN and not helper_ready:
                    # GĐ2 Admin Wants the helper. Starting Admin must not pull
                    # in a previously inactive helper, or one the wheel lacks.
                    args.append('--job-mode=ignore-dependencies')
                self.runner(args, timeout=120)
                helper_ready = unit == LISTENER_HELPER or helper_ready
            except DeploymentError as error:
                failures.append(str(error))
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError):
                failures.append('Cannot resume Listener web unit: ' + unit)
        return failures

    @contextmanager
    def release_and_resume(self):
        resume = WebResume()
        try:
            with self.release_lock():
                yield resume
        except BaseException:
            for failure in self.start_web_units(resume):
                print('WARNING: ' + failure, file=sys.stderr)
            raise  # Preserve the original deploy/rollback/stop error.
        else:
            failures = [] if resume.defer_on_success else self.start_web_units(resume)
            if failures:
                raise DeploymentError('Code operation completed; ' + '; '.join(failures))

    def start_allowed(self, before, *, deploying=False):
        if self.settings.service != 'listener':
            return deploying or before['ActiveState'] == 'active'
        state = before['ActiveState']
        if state not in ('active', 'inactive', 'failed'):
            raise DeploymentError('Listener is changing state; retry once systemd settles')
        return state == 'active'

    def snapshot(self, unit):
        result = self.runner([self.settings.systemctl, 'show', unit, '--property=MainPID',
                              '--property=NRestarts', '--property=ActiveState'])
        properties = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
        try:
            return {'MainPID': int(properties['MainPID']), 'NRestarts': int(properties['NRestarts']),
                    'ActiveState': properties['ActiveState']}
        except (KeyError, ValueError):
            raise DeploymentError('Invalid systemctl show result for ' + unit) from None

    def test_package(self):
        env = os.environ.copy()
        env['PYTHONPATH'] = 'src'
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        service_root = self.settings.stage / 'source' / self.settings.service
        tests_dir = service_root / 'tests'
        if not tests_dir.is_dir() or not any(tests_dir.glob('test_*.py')):
            package = 'tg_triage' if self.settings.service == 'listener' else self.settings.service
            smoke = (
                "import ast, pathlib; "
                "[ast.parse(p.read_text(encoding='utf-8'), str(p)) for p in sorted(pathlib.Path('src').rglob('*.py'))]; "
                f"import {package}"
            )
            self.runner([self.settings.python, '-c', smoke], cwd=service_root, env=env)
            return {'passed': True, 'mode': 'compile_smoke', 'tail': ['tests absent; ast syntax + import smoke OK']}
        with tempfile.TemporaryDirectory(prefix='agentfleet-deploy-tests-') as directory:
            env['AGENTFLEET_LOCK_DIR'] = directory
            result = self.runner([self.settings.python, '-m', 'unittest', 'discover', '-s', 'tests', '-t', '.'],
                                 cwd=service_root, env=env)
        return {'passed': True, 'tail': (result.stderr or result.stdout).strip().splitlines()[-3:]}

    def backup(self, *, sync_timer_before=None, app_socket_before=False):
        settings = self.settings
        if self.snapshot(settings.unit)['ActiveState'] not in ('inactive', 'failed'):
            raise DeploymentError('Stop the target unit before taking its SQLite backup')
        database = settings.database()
        if not database.is_absolute() or not database.resolve().is_relative_to(settings.state_dir.resolve()):
            raise DeploymentError('SQLite path must belong to this service state directory')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
        destination = settings.backup_root / (settings.service + '-' + stamp)
        destination.mkdir(parents=True, mode=0o700)
        destination.chmod(0o700)
        metadata = {'service': settings.service, 'code_dir': str(settings.code_dir.resolve()),
                    'config_path': str(settings.config.resolve()), 'config_sha256': sha256(settings.config.read_bytes()),
                    'config': owner_info(settings.config), 'database': str(database), 'database_present': database.exists()}
        if settings.service == 'listener':
            metadata['code_sync_timer_before'] = sync_timer_before
            if app_socket_before is not False:
                metadata['codex_app_socket_before'] = app_socket_before
        with tarfile.open(destination / 'code.tar', 'w') as archive:
            archive.add(settings.code_dir, arcname='code', recursive=True)
        shutil.copy2(settings.config, destination / 'config.toml')
        (destination / 'config.toml').chmod(0o600)
        if database.exists():
            metadata['database_owner'] = owner_info(database)
            with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as source:
                with closing(sqlite3.connect(destination / 'sqlite.backup')) as target:
                    source.backup(target)
                    if target.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                        raise DeploymentError('SQLite backup integrity_check failed')
            (destination / 'sqlite.backup').chmod(0o600)
            metadata['database_sha256'] = sha256((destination / 'sqlite.backup').read_bytes())
        metadata['code_sha256'] = sha256((destination / 'code.tar').read_bytes())
        (destination / 'backup.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
        return destination

    def verify_installed(self, manifest):
        settings = self.settings
        wheel = settings.stage / manifest['wheel']
        with zipfile.ZipFile(wheel) as archive:
            for name in archive.namelist():
                if name.endswith('.dist-info/RECORD'):
                    continue  # pip rewrites RECORD with installed paths and generated bytecode.
                parts = PurePosixPath(name).parts
                if '.data' in parts[0]:
                    if len(parts) < 3 or parts[1] != 'data':
                        raise DeploymentError('Unsupported wheel data scheme')
                    installed = settings.prefix.joinpath(*parts[2:])
                else:
                    matches = [Path(site).joinpath(*parts) for site in settings.site_paths if Path(site).joinpath(*parts).is_file()]
                    if len(matches) != 1:
                        raise DeploymentError('Installed file missing/ambiguous: ' + name)
                    installed = matches[0]
                if installed.is_symlink() or not installed.is_file() or installed.read_bytes() != archive.read(name):
                    raise DeploymentError('Installed bytes differ from staged wheel: ' + name)
        return {'bytes_match': True}

    def rollback(self, backup, before=None, *, restore_db=False, allow_audit_path_change=False):
        self.settings.validate()
        if allow_audit_path_change and self.settings.service != 'listener':
            raise DeploymentError('--allow-audit-path-change is only for manual Listener rollback')
        if self.settings.service == 'listener':
            self.app_dropin_check()  # Before any unit is stopped: a bot with a missing group cannot restart.
        with self.release_and_resume() as web:
            if self.settings.service == 'listener':
                # Manual rollback must not boot a Listener that was stopped at
                # entry, even if the caller passed an older snapshot.
                before = self.snapshot(self.settings.unit)
            elif before is None:
                before = {'ActiveState': 'active'}
            return self._rollback(backup, before, restore_db=restore_db, web=web,
                                  allow_audit_path_change=allow_audit_path_change)

    def _rollback(self, backup, before, *, restore_db=False, web, web_stopped=False,
                  allow_audit_path_change=False, restore_sync_timer=False):
        settings = self.settings
        start_allowed = self.start_allowed(before)
        metadata = json.loads((backup / 'backup.json').read_text(encoding='utf-8'))
        if metadata['service'] != settings.service or metadata['code_dir'] != str(settings.code_dir.resolve()) or metadata['config_path'] != str(settings.config.resolve()):
            raise DeploymentError('Backup belongs to a different service or target paths')
        database = Path(metadata['database'])
        if not database.resolve().is_relative_to(settings.state_dir.resolve()):
            raise DeploymentError('Backup SQLite belongs to a different state directory')
        if sha256((backup / 'config.toml').read_bytes()) != metadata['config_sha256']:
            raise DeploymentError('Backup configuration checksum mismatch')
        if (settings.service == 'listener'
                and listener_secrets_dir(backup / 'config.toml') != listener_secrets_dir(settings.config)):
            raise DeploymentError('Backup changes Listener secrets directory; reconcile before rollback')
        if restore_db and metadata['database_present'] and sha256((backup / 'sqlite.backup').read_bytes()) != metadata['database_sha256']:
            raise DeploymentError('Backup SQLite checksum mismatch')
        archive_bytes = (backup / 'code.tar').read_bytes()
        if sha256(archive_bytes) != metadata['code_sha256']:
            raise DeploymentError('Backup archive checksum mismatch')
        with tarfile.open(fileobj=io.BytesIO(archive_bytes)) as archive:
            members = archive.getmembers()
            for member in members:
                parts = PurePosixPath(member.name).parts
                if not parts or parts[0] != 'code' or '..' in parts or PurePosixPath(member.name).is_absolute():
                    raise DeploymentError('Unsafe backup archive')
                if member.islnk() and (PurePosixPath(member.linkname).is_absolute() or '..' in PurePosixPath(member.linkname).parts):
                    raise DeploymentError('Unsafe backup hardlink')
            target_audit, audit_changed, helper_deferred, has_sync = None, False, None, False
            if settings.service == 'listener':
                def audit_store():
                    member = self.backup_listener_module(members, LISTENER_STORE_SOURCE)
                    if member is None:
                        return None
                    with archive.extractfile(member) as stream:
                        return stream.read()

                target_audit, audit_changed = check_listener_audit_target(
                    settings.config, backup / 'config.toml', audit_store, allow_change=allow_audit_path_change)
                has_helper = self.backup_listener_module(members, LISTENER_HELPER_SOURCE) is not None
                resuming_helper = (LISTENER_HELPER in web.units if web_stopped
                                   else self.web_state(LISTENER_HELPER) == 'active')
                if resuming_helper:
                    helper_deferred = self.rollback_helper_block(target_audit) if has_helper else 'target_has_no_helper'
                if has_helper:
                    if not web_stopped:
                        self.provisioning_check()
                if audit_changed:
                    print('WARNING: --allow-audit-path-change accepted for Listener rollback. '
                          'Reconcile legacy audit changes before the next cutover.', file=sys.stderr)
                has_sync = all(self.backup_listener_module(members, source) is not None
                               for source in (LISTENER_SYNC_SOURCE, LISTENER_SYNC_STATUS_SOURCE))
                sync_service = self.listener_sync_state(LISTENER_SYNC_SERVICE)
                if has_sync:
                    self.wait_listener_sync_idle(sync_service)
                else:
                    self.disable_listener_sync(self.listener_sync_state(LISTENER_SYNC_TIMER), sync_service)
                if (self.backup_listener_module(members, LISTENER_APP_SOURCE) is None
                        and self.app_module_installed()):
                    # The restored build cannot use the socket. Closing it before the swap
                    # keeps a live App Server off a build that has no wiring for it.
                    self.disable_codex_app()
            if not web_stopped:
                self.stop_web_units(web)
            self.system('stop')  # Never replace a running process's state.
            with tempfile.TemporaryDirectory(prefix='agentfleet-restore-', dir=settings.code_dir.parent) as directory:
                # This hash-checked local backup must retain venv symlinks to /usr/bin/python.
                archive.extractall(directory, members=members, filter='fully_trusted')
                failed = settings.code_dir.with_name(settings.code_dir.name + '.failed-' + uuid.uuid4().hex)
                web.code_ready = False
                settings.code_dir.rename(failed)
                (Path(directory) / 'code').rename(settings.code_dir)
        shutil.copy2(backup / 'config.toml', settings.config)
        restore_owner(settings.config, metadata['config'])
        web.code_ready = True
        web.audit_path = target_audit
        if helper_deferred:
            self.defer_rollback_helper(web, helper_deferred)
        if restore_db:
            database = Path(metadata['database'])
            for suffix in ('', '-wal', '-shm'):
                current = Path(str(database) + suffix)
                if current.exists():
                    current.rename(current.with_name(current.name + '.failed-' + uuid.uuid4().hex))
            if metadata['database_present']:
                shutil.copy2(backup / 'sqlite.backup', database)
                restore_owner(database, metadata['database_owner'])
                with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as restored:
                    if restored.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                        raise DeploymentError('Restored SQLite integrity_check failed')
        if start_allowed:
            self.system('start')
            if self.snapshot(settings.unit)['ActiveState'] != 'active':
                raise DeploymentError('Rollback unit is not active')
        if has_sync and restore_sync_timer:
            self.restore_listener_sync_timer(metadata.get('code_sync_timer_before'))
        result = {'restored': True, 'database_restored': restore_db,
                  'failed_code_preserved': str(failed)}
        if settings.service == 'listener':
            result['listener_started'] = start_allowed
            result['allow_audit_path_change'] = allow_audit_path_change
            result['audit_path_changed'] = audit_changed
            result['helper_restart_deferred'] = helper_deferred
            web.rollback_report = result
        return result

    def save_result(self, result, backup):
        text = json.dumps(result, indent=2, sort_keys=True) + '\n'
        for directory in (self.settings.stage, backup):
            if directory is not None:
                (directory / 'deployment.json').write_text(text, encoding='utf-8')

    def journal_since(self, started):
        return self.runner([self.settings.journalctl,'-u',self.settings.unit,'--since',started,
                            '--no-pager','--output=cat']).stdout.splitlines()

    def check_journal(self, lines, result):
        # Python stderr logging is not mapped to journald PRIORITY; inspect formatted severity.
        errors=[line for line in lines if ' ERROR ' in line or 'Traceback' in line]
        result['journal_error_lines']=len(errors)
        if errors:
            raise DeploymentError('Target unit has error journal lines since start')
        return any('NailHub ready owner_verified=1' in line for line in lines)

    def report_other(self, result):
        try:
            after=self.snapshot(self.settings.other_unit)
        except Exception as error:
            after={'query_error': type(error).__name__}
        result['other_after']=after
        if after != result['other_before']:
            warning='Other unit MainPID/NRestarts/ActiveState changed; target is not rolled back for this warning'
            result.setdefault('warnings',[]).append(warning)
            print('WARNING: '+warning)

    def deploy(self):
        settings=self.settings
        settings.validate()
        if settings.service == 'listener':
            self.app_dropin_check()  # Before any unit is stopped: a bot with a missing group cannot restart.
        manifest=verify_stage(settings.stage,settings.service)
        sync_units = {}
        if (settings.service == 'listener'
                and {LISTENER_SYNC_STAGE, LISTENER_SYNC_STATUS_STAGE} <= set(manifest['source_files'])):
            sync_units = {unit: self.listener_sync_unit_bytes(manifest['commit'], unit)
                          for unit in LISTENER_SYNC_UNITS}
        app_units = {}
        if settings.service == 'listener' and LISTENER_APP_STAGE in manifest['source_files']:
            app_units = {unit: self.listener_sync_unit_bytes(manifest['commit'], unit)
                         for unit in LISTENER_APP_UNITS}
        if settings.service == 'listener' and LISTENER_HELPER_STAGE in manifest['source_files']:
            self.provisioning_check()
        if app_units and self.codex_app_required():
            self.app_account_check()
        source=settings.stage/'source'/settings.service
        declared=tomllib.loads((source/'pyproject.toml').read_text(encoding='utf-8'))['project']['dependencies']
        tests=self.test_package()
        guard=guard_environment(settings.site_paths,settings.package,declared,
                                new_wheel=settings.stage/manifest['wheel'],prefix=settings.prefix,allow_removed=settings.allow_removed)
        for relative in guard['allowed_removed']:
            print('ALLOW-REMOVED: ' + relative)
        with self.release_and_resume() as web:
            target_audit, defer_web = None, False
            if settings.service == 'listener':
                target_audit, _ = check_listener_audit_target(
                    settings.config, settings.config,
                    lambda: (settings.stage / 'source' / LISTENER_STORE_STAGE).read_bytes()
                    if LISTENER_STORE_STAGE in manifest['source_files'] else None)
                defer_web = target_audit == LISTENER_AUDIT and (
                    not has_listener_audit_fingerprint(settings.config)
                    or not _uses_var_lib_audit(self.live_listener_store()))
                if (not defer_web and LISTENER_HELPER_STAGE in manifest['source_files']
                        and self.web_state(LISTENER_HELPER) == 'active'):
                    self.check_helper_audit_mount(target_audit)
            return self._deploy_locked(manifest, tests, guard, declared, web, target_audit, defer_web, sync_units,
                                       app_units)

    def _deploy_locked(self, manifest, tests, guard, declared, web, target_audit, defer_web, sync_units,
                       app_units=None):
        app_units = app_units or {}
        settings = self.settings
        before=self.snapshot(settings.unit)
        start_allowed=self.start_allowed(before,deploying=True)
        other_before=self.snapshot(settings.other_unit)
        database=settings.database()
        if not database.is_absolute() or not database.resolve().is_relative_to(settings.state_dir.resolve()):
            raise DeploymentError('SQLite path must belong to this service state directory')
        result={'service':settings.service,'commit':manifest['commit'],'wheel_sha256':manifest['wheel_sha256'],
                'backup_path':None,'tests':tests,'guard':guard,'before':before,'other_before':other_before,
                'warnings':[],'success':False,'start_issued':False,'allowed_removed':guard['allowed_removed']}
        backup=None
        stopped=False

        def finish():
            if defer_web:
                result['web_start_deferred'] = 'Owner must run secrets migrate-audit before starting Listener web units'
            self.save_result(result, backup)
            web.audit_path = target_audit
            web.defer_on_success = defer_web
            return result

        try:
            timer_before = None
            app_socket_before = False
            if app_units:
                app_socket_before = self.listener_sync_state(LISTENER_APP_SOCKET)
                result['codex_app_socket_before'] = app_socket_before
                if self.sync_masked(app_socket_before):
                    raise DeploymentError('Refusing install because the Codex App Server socket is masked')
                self.check_app_unit_paths()
            if settings.service == 'listener':
                timer_before = self.listener_sync_state(LISTENER_SYNC_TIMER)
                sync_service_before = self.listener_sync_state(LISTENER_SYNC_SERVICE)
                result['code_sync_timer_before'] = timer_before
                if sync_units:
                    for unit, state in ((LISTENER_SYNC_TIMER, timer_before),
                                        (LISTENER_SYNC_SERVICE, sync_service_before)):
                        if self.sync_masked(state):
                            raise DeploymentError('Refusing install because Listener code sync is masked: ' + unit)
                    self.check_sync_unit_paths()
                    self.wait_listener_sync_idle(sync_service_before)
            self.stop_web_units(web)
            self.system('stop')
            stopped=True
            backup=self.backup(sync_timer_before=timer_before,
                               app_socket_before=app_socket_before)  # SQLite is consistent after stop.
            result['backup_path']=str(backup)
            if settings.service == 'listener':
                sync_service = self.listener_sync_state(LISTENER_SYNC_SERVICE)
                if sync_units:
                    self.wait_listener_sync_idle(sync_service)
                else:
                    self.disable_listener_sync(self.listener_sync_state(LISTENER_SYNC_TIMER), sync_service)
            web.code_ready = False
            previous_umask=os.umask(0o022)
            try:
                self.runner([settings.python,'-m','pip','install','--no-index','--no-deps','--force-reinstall',
                             str(settings.stage/manifest['wheel'])])
            finally:
                os.umask(previous_umask)
            result['installed']=self.verify_installed(manifest)
            result['installed_guard']=guard_environment(settings.site_paths,settings.package,declared,
                                    new_wheel=settings.stage/manifest['wheel'],prefix=settings.prefix)
            web.code_ready = True
            if sync_units or app_units:
                self.install_listener_sync_units({**sync_units, **app_units})
                if sync_units:
                    result['code_sync_units_installed'] = list(sync_units)
                if app_units:
                    result['codex_app_units_installed'] = list(app_units)
            if not start_allowed:
                result['after']=self.snapshot(settings.unit)
                if result['after']['ActiveState'] not in ('inactive', 'failed'):
                    raise DeploymentError('Halted Listener was started during deployment')
                result['health_skipped']='listener was stopped and was not started'
                self.report_other(result)
                result['success']=True  # Installed and verified, not runtime healthy.
                return finish()
            started=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f UTC')
            deadline=self.clock()+settings.ready_timeout
            result['start_issued']=True  # Even a failed start request may have launched a writer.
            self.system('start')
            self.sleep(settings.health_wait)
            if settings.service=='nailhub':
                while True:
                    if self.check_journal(self.journal_since(started),result):
                        result['owner_ready']=True
                        break
                    remaining=deadline-self.clock()
                    if remaining<=0:
                        raise DeploymentError('NailHub ready owner_verified=1 missing within 60s')
                    self.sleep(min(settings.ready_poll,remaining))
            self.check_journal(self.journal_since(started),result)
            result['after']=self.snapshot(settings.unit)
            own=result['after']
            if own['ActiveState']!='active' or own['MainPID']<=0 or own['NRestarts']!=0:
                raise DeploymentError('Target unit inactive or NRestarts changed (must be 0 after manual start)')
            self.report_other(result)
            result['success']=True
            return finish()
        except Exception as error:
            result['success']=False
            result['error']=type(error).__name__+': '+str(error)
            try:
                if backup is not None:
                    result['rollback']=self._rollback(backup,before,restore_db=not result['start_issued'],
                                                       web=web,web_stopped=True,restore_sync_timer=True)
                elif stopped and before['ActiveState']=='active':
                    self.system('start')  # Backup failed before any installation; original files are intact.
                    result['rollback']={'restored':True,'original_install_unchanged':True,'database_restored':False}
            except Exception as rollback_error:
                result['rollback']={'restored':False,'error':type(rollback_error).__name__+': '+str(rollback_error)}
            self.report_other(result)
            self.save_result(result,backup)
            raise DeploymentError(json.dumps(result,indent=2,sort_keys=True)) from error


def codex_app_main(argv, *, runner=command, account_check=None, cli_check=None, directory_check=None,
                   relay_check=None, dropin_source=None, dropin_target=None):
    """Owner-run gate for the Code Repro App Server socket: check, enable, disable.

    `enable` also installs the bot's drop-in (group tgcodex and the socket directory), once every
    check has passed, and `disable` removes it. Neither restarts the bot: a running process keeps the
    groups it started with, so the Owner restarts it as a separate, deliberate step."""
    parser = argparse.ArgumentParser(prog='agentfleet_deploy.py codex-app',
                                     description='Check or switch the Codex App Server socket (Listener only).')
    parser.add_argument('action', choices=('check', 'enable', 'disable'))
    args = parser.parse_args(argv)
    injected = account_check or cli_check or directory_check or relay_check or dropin_source or dropin_target
    if not injected and (os.name != 'posix' or os.geteuid() != 0):
        parser.error('Run as root on the gateway')
    try:
        if args.action == 'disable':
            # Closing the door needs no prerequisite: it must work with a broken CLI or a missing user, and a
            # failed step must not leave the drop-in behind. Every step runs; the failures are reported at the end.
            failed = []

            def step(label, action):
                try:
                    action()
                except (DeploymentError, OSError, subprocess.SubprocessError):
                    failed.append(label)

            step('disable and stop the socket',
                 lambda: runner(['systemctl', 'disable', '--now', LISTENER_APP_SOCKET], timeout=60))

            def stop_instances():
                try:
                    runner(['systemctl', 'stop', LISTENER_APP_INSTANCES], timeout=60)
                except subprocess.CalledProcessError:
                    pass  # No live instance matched.

            step('stop the connection instances', stop_instances)
            step('remove the bot drop-in', lambda: remove_codex_app_dropin(dropin_target))
            step('daemon-reload', lambda: runner(['systemctl', 'daemon-reload'], timeout=60))
            if failed:
                print('Codex App Server disable incomplete; failed steps: ' + ', '.join(failed)
                      + '. The other steps were still applied; fix the cause and run disable again',
                      file=sys.stderr)
                return 1
            print('Codex App Server socket disabled and stopped, bot drop-in removed; the running bot '
                  'keeps its groups until its next restart')
            return 0
        identity = (account_check or check_codex_app_account)()
        (cli_check or check_codex_app_cli)()
        (directory_check or check_codex_app_directories)(*identity)
        (relay_check or check_codex_app_relay)()
        dropin = read_codex_app_dropin(dropin_source)
        if args.action == 'check':
            print('Codex App Server prerequisites OK: user ' + LISTENER_APP_USER + ', group '
                  + LISTENER_APP_CLIENT_GROUP + ', CLI ' + LISTENER_APP_VERSION + ', directories, relay venv, '
                  'bot drop-in source')
            return 0
        install_codex_app_dropin(dropin, dropin_target)
        runner(['systemctl', 'daemon-reload'], timeout=60)
        runner(['systemctl', 'enable', '--now', LISTENER_APP_SOCKET], timeout=60)
        print('Codex App Server socket enabled and bot drop-in installed; restart tg-triage so the bot '
              'receives group ' + LISTENER_APP_CLIENT_GROUP + ' (not done here), and set '
              'code_repro.transport = "app_server" separately')
        return 0
    except (DeploymentError, OSError, subprocess.SubprocessError) as error:
        print(str(error) if isinstance(error, DeploymentError) else 'Cannot apply ' + args.action
              + ' to the Codex App Server socket', file=sys.stderr)
        return 1


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ['codex-app']:
        return codex_app_main(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--service', required=True, choices=SERVICES)
    parser.add_argument('--stage', required=True, type=Path)
    parser.add_argument('--allow-removed', action='append', default=[], metavar='RECORD_PATH',
                        help='Permit exactly this installed RECORD path to be absent from the wheel (repeatable)')
    parser.add_argument('--restore-db', action='store_true', help='Explicitly restore DB with a manual rollback')
    parser.add_argument('--test-paths', action='store_true', help='Allow TEMP paths/units and short health waits for tests only')
    parser.add_argument('--rollback', type=Path, help='Restore this service from a validated deploy backup')
    parser.add_argument('--allow-audit-path-change', action='store_true',
                        help='Explicitly allow and record an audit path change on manual Listener rollback')
    parser.add_argument('--code-dir', type=Path)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--state-dir', type=Path)
    parser.add_argument('--db-path', type=Path)
    parser.add_argument('--backup-root', type=Path, default=Path('/var/backups/agentfleet'))
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--site-packages', action='append', type=Path)
    parser.add_argument('--prefix', type=Path, default=Path(sys.prefix))
    parser.add_argument('--unit')
    parser.add_argument('--other-unit')
    parser.add_argument('--systemctl', default='systemctl')
    parser.add_argument('--journalctl', default='journalctl')
    parser.add_argument('--health-wait', type=float, default=30)
    args = parser.parse_args(argv)
    if args.restore_db and args.rollback is None:
        parser.error('--restore-db requires --rollback')
    if args.allow_audit_path_change and (args.service != 'listener' or args.rollback is None):
        parser.error('--allow-audit-path-change requires --service listener and --rollback')
    if not args.test_paths:
        defaults=DEFAULTS[args.service]
        for field in ('unit','other_unit','code_dir','config','state_dir'):
            value=getattr(args,field)
            if value is not None and value!=defaults[field]:
                parser.error('Overriding '+field+' requires --test-paths')
        if args.db_path is not None or args.systemctl!='systemctl' or args.journalctl!='journalctl':
            parser.error('Database/command overrides require --test-paths')
        if args.health_wait<30:
            parser.error('Production health wait must be >=30s')
    if os.name != 'posix' or os.geteuid() != 0:
        parser.error('Run as root on THINKPAD with the target venv python')
    if Path(args.python).absolute() != Path(sys.executable).absolute():
        parser.error('--python must be the interpreter running this command')
    if args.prefix.resolve() != Path(sys.prefix).resolve():
        parser.error('--prefix must be the running target interpreter prefix')
    actual_sites = {Path(sysconfig.get_path('purelib')).resolve(), Path(sysconfig.get_path('platlib')).resolve()}
    if args.site_packages and {site.resolve() for site in args.site_packages} != actual_sites:
        parser.error('--site-packages must match the running target interpreter')
    service = args.service
    config = Path('/etc/tg-triage/listener.toml' if service == 'listener' else '/etc/nailhub/nailhub.toml')
    site_paths = args.site_packages or sorted({Path(sysconfig.get_path('purelib')), Path(sysconfig.get_path('platlib'))})
    settings = Settings(service, args.stage.resolve(), args.code_dir or Path('/opt/agentfleet') / service,
                        args.config or config, args.state_dir or Path('/var/lib/agentfleet') / ('tg' if service == 'listener' else 'nailhub'),
                        args.backup_root, args.python, tuple(site_paths), args.prefix,
                        args.unit or ('tg-triage' if service == 'listener' else 'tg-nailhub'),
                        args.other_unit or ('tg-nailhub' if service == 'listener' else 'tg-triage'),
                        args.db_path, args.systemctl, args.journalctl, args.health_wait, test_paths=args.test_paths, allow_removed=tuple(args.allow_removed))
    os.umask(0o077)
    try:
        deployer = Deployment(settings)
        if args.rollback is not None:
            settings.validate()
            other_before = deployer.snapshot(settings.other_unit)
            restored = deployer.rollback(args.rollback.resolve(), restore_db=args.restore_db,
                                         allow_audit_path_change=args.allow_audit_path_change)
            other_after = deployer.snapshot(settings.other_unit)
            result = {'service': service, 'rollback': restored, 'other_before': other_before, 'other_after': other_after}
            if service == 'listener':
                result['allow_audit_path_change'] = args.allow_audit_path_change
            if other_after != other_before:
                result['warning']='Other unit changed during manual rollback'
                print('WARNING: '+result['warning'])
            (args.rollback / 'rollback.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        else:
            result = deployer.deploy()
    except (DeploymentError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
