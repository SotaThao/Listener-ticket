"""Exact source fixture allowlists for the commit-bound package stage."""

import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from . import build_wheel


LISTENER_FIXTURES = (
    'systemd/tg-triage-code-sync.service',
    'systemd/tg-triage-code-sync.timer',
    'systemd/tg-triage-admin.service',
    'systemd/tg-triage-secretd.service',
    'systemd/tg-triage-codex-app.socket',
    'systemd/tg-triage-codex-app@.service',
    'systemd/tg-triage.service.d/codex-app.conf',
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
