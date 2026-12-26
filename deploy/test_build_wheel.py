"""Exact source fixture allowlists for the commit-bound package stage."""

import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

from . import agentfleet_deploy, build_wheel


LISTENER_FIXTURES = (
    'systemd/tg-triage-code-sync.service',
    'systemd/tg-triage-code-sync.timer',
    'systemd/tg-triage-admin.service',
    'systemd/tg-triage-secretd.service',
    'systemd/tg-triage-codex-app.socket',
    'systemd/tg-triage-codex-app@.service',
    'systemd/tg-triage.service.d/codex-app.conf',
    # Loaded from the stage root by the assistant tests (smoke, replay, eval, and what they import).
    'scripts/app-server-smoke.py',
    'scripts/replay-assistant-decide.py',
    'scripts/eval-assistant-p8.py',
    'scripts/pr2-assistant-acceptance.py',
    'scripts/router_usage.py',
    'scripts/probe-prompt-cache.py',
    'scripts/export-published-evidence.py',
)
UNRELATED_SCRIPT = 'scripts/unrelated.py'


class StageRootFixtureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git('init', '--quiet')
        for service, distribution in (('listener', 'tg-triage'), ('nailhub', 'nailhub')):
            self.file(f'{service}/pyproject.toml',
                      f'[project]\nname = "{distribution}"\nversion = "1.0.0"\nrequires-python = ">=3.11"\n')
            package = distribution.replace('-', '_')
            self.file(f'{service}/src/{package}/__init__.py', '# package fixture\n')
            for name in build_wheel.TEST_ROOT_FILES[service]:
                self.file(name, 'required fixture\n')
        self.old_commit = self.commit()

    def git(self, *args):
        return subprocess.run(
            ['git', '-C', str(self.repo), '-c', 'user.name=Archive Fixture',
             '-c', 'user.email=archive-fixture@example.invalid', '-c', 'core.hooksPath=',
             *args],
            check=True, capture_output=True,
        ).stdout

    def file(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline='\n')

    def commit(self):
        self.git('add', '--all')
        self.git('commit', '--quiet', '--no-gpg-sign', '-m', 'Synthetic stage fixture')
        return self.git('rev-parse', 'HEAD').decode('ascii').strip()

    def test_listener_archives_only_exact_tracked_fixture_paths(self):
        for name in (*LISTENER_FIXTURES, UNRELATED_SCRIPT):
            self.file(name, 'committed fixture\n')
        commit = self.commit()
        self.file(LISTENER_FIXTURES[-1], 'uncommitted edit\n')

        old_stage = self.root / 'old-stage'
        historical = build_wheel.build_stage('listener', old_stage, repo=self.repo, commit=self.old_commit)
        self.assertTrue(set(LISTENER_FIXTURES).isdisjoint(historical['source_files']))
        self.assertEqual(build_wheel.verify_stage(old_stage, 'listener'), historical)

        stage = self.root / 'stage'
        manifest = build_wheel.build_stage('listener', stage, repo=self.repo, commit=commit)
        self.assertEqual(build_wheel.verify_stage(stage, 'listener'), manifest)
        for name in LISTENER_FIXTURES:
            self.assertIn(name, manifest['source_files'])
            self.assertEqual((stage / 'source' / name).read_bytes(), b'committed fixture\n')
        self.assertNotIn(UNRELATED_SCRIPT, manifest['source_files'])
        with zipfile.ZipFile(stage / manifest['wheel']) as wheel:
            self.assertTrue(set(LISTENER_FIXTURES).isdisjoint(wheel.namelist()))

        (stage / 'source' / LISTENER_FIXTURES[-1]).write_bytes(b'drift\n')
        with self.assertRaisesRegex(ValueError, 'Staged source differs'):
            build_wheel.verify_stage(stage, 'listener')

        archive = self.git('archive', '--format=tar', commit, 'listener', UNRELATED_SCRIPT)
        with self.assertRaisesRegex(ValueError, 'Unexpected source archive path'):
            build_wheel.archive_sources(archive, 'listener', commit)

        nailhub_stage = self.root / 'nailhub-stage'
        nailhub = build_wheel.build_stage('nailhub', nailhub_stage, repo=self.repo, commit=commit)
        self.assertTrue(set(LISTENER_FIXTURES).isdisjoint(nailhub['source_files']))
        self.assertEqual(build_wheel.verify_stage(nailhub_stage, 'nailhub'), nailhub)
        archive = self.git('archive', '--format=tar', commit, 'nailhub', LISTENER_FIXTURES[-1])
        with self.assertRaisesRegex(ValueError, 'Unexpected source archive path'):
            build_wheel.archive_sources(archive, 'nailhub', commit)

    def test_every_nexora_unit_reaches_the_staged_tests(self):
        # The deploy tool runs the package tests from the stage, where a unit missing from the list does not exist.
        systemd = Path(__file__).resolve().parents[1] / 'systemd'
        units = {'systemd/' + path.relative_to(systemd).as_posix() for path in systemd.rglob('*')
                 if path.is_file() and 'nexora' in path.relative_to(systemd).as_posix()}
        self.assertTrue(units)
        self.assertEqual(units - set(build_wheel.OPTIONAL_TEST_ROOT_FILES['listener']), set())

    def test_the_assistant_scripts_are_optional_listener_only_fixtures(self):
        listener = set(build_wheel.OPTIONAL_TEST_ROOT_FILES['listener'])
        self.assertTrue(set(LISTENER_FIXTURES) <= listener)
        self.assertTrue(listener.isdisjoint(build_wheel.TEST_ROOT_FILES['listener']))  # never required
        self.assertTrue(set(build_wheel.OPTIONAL_TEST_ROOT_FILES['nailhub']).isdisjoint(LISTENER_FIXTURES))
        # A commit that has only some of them (an older release) still stages and verifies.
        self.file('scripts/app-server-smoke.py', 'only one script\n')
        commit = self.commit()
        stage = self.root / 'partial-stage'
        manifest = build_wheel.build_stage('listener', stage, repo=self.repo, commit=commit)
        self.assertEqual(build_wheel.verify_stage(stage, 'listener'), manifest)
        self.assertIn('scripts/app-server-smoke.py', manifest['source_files'])
        self.assertNotIn('scripts/replay-assistant-decide.py', manifest['source_files'])

    def test_driver_discovers_tests_that_read_exact_stage_root_fixtures(self):
        for name in LISTENER_FIXTURES:
            self.file(name, 'staged fixture\n')
        self.file(UNRELATED_SCRIPT, 'not needed by the Listener stage\n')
        self.file('listener/tests/__init__.py', '')
        paths = repr(LISTENER_FIXTURES)
        self.file('listener/tests/test_root_files.py',
                  f'import unittest\nfrom pathlib import Path\n'
                  f'class TestStage(unittest.TestCase):\n'
                  f'    def test_fixtures(self):\n'
                  f'        root = Path(__file__).resolve().parents[2]\n'
                  f'        for name in {paths}:\n'
                  f'            self.assertEqual((root / name).read_text(), "staged fixture\\n")\n'
                  f'        self.assertFalse((root / {UNRELATED_SCRIPT!r}).exists())\n')
        stage = self.root / 'stage'
        manifest = build_wheel.build_stage('listener', stage, repo=self.repo, commit=self.commit())
        self.assertEqual(build_wheel.verify_stage(stage, 'listener'), manifest)
        settings = SimpleNamespace(stage=stage, service='listener', python=sys.executable)
        result = agentfleet_deploy.Deployment(settings).test_package()
        self.assertTrue(result['passed'])
        self.assertTrue(any('Ran 1 test' in line for line in result['tail']))
