from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tests.test_nexora_delivery_worker import Scenario
from tests.test_nexora_delivery_intake import GROUP, N, P
from tg_triage import delivery_cli, nexora_cli as cli
from tg_triage.__main__ import main


class Preflight(Scenario):
    def test_no_writes_all_four_rights(self):
        self.be.issues[N]=self.be.issue
        self.be.right=True
        def read(hub, path, original):
            if path.startswith('/issues?'):
                return [hub.issue]
            if path.startswith('/actions/workflows/'):
                return dict(id=hub.repo.workflow_id, path=hub.repo.workflow_path, state='active',
                            name=cli.proof.workflow_name(hub.repo))
            return original(path)
        for hub in self.gh.values():
            hub.get = lambda path, h=hub, orig=hub.get: read(h, path, orig)
        text = StringIO()
        with redirect_stdout(text), patch.object(cli.proof, 'page', side_effect=lambda r, t:
                dict(status=200, content_type='text/plain' if r.key == 'be' else 'text/html',
                     last_modified='Sun, 06 Nov 1994 08:49:37 GMT')):
            result = cli.preflight(self.gh, self.gates, profile_path=self.profile)
        self.assertFalse(result)
        self.assertFalse(self.be.writes() + self.fe.writes())
        lines = text.getvalue().splitlines()
        self.assertTrue(all('đạt' in l or 'thiếu' in l for l in lines))
        self.assertIn('123', text.getvalue())
        self.assertIn(str(GROUP), text.getvalue())
        for repo in P.repositories:
            for target in ('staging', 'master'):
                self.assertTrue(any(repo.key in l and target in l and 'quyền gộp' in l
                                    and ('đạt' if repo.key == 'be' else 'thiếu') in l for l in lines))
                self.assertIn(repo.site(target), text.getvalue())

    def test_review_accepts_the_public_profile_but_requires_root_ownership(self):
        from tools.microbig_review import nexora_review
        self.profile.chmod(0o644)
        with patch.object(nexora_review, 'P', config=self.profile.parent), patch.object(Path, 'stat') as stat:
            stat.return_value.st_mode = 0o100644
            stat.return_value.st_uid = 0
            self.assertEqual(nexora_review.config_for(self.env.legacy)['groups'], [GROUP])
            stat.return_value.st_uid = 1001
            with self.assertRaises(ValueError):
                nexora_review.config_for(self.env.legacy)

    def test_missing_and_odd_gates(self):
        path = self.profile.parent / 'gates.toml'
        for data in ('', 'github_write=true', 'allowed_issues=[true]', 'github_write=true\nother=1'):
            self.env.write(path, data.encode())
            cfg = cli.read_gates(path)
            self.assertFalse(cfg['github_write'])
            self.assertEqual(cfg['allowed_issues'], [])
        data = f'github_write=true\nmerge_staging=false\nmerge_master=false\nallowed_issues=[101]\n'
        self.env.write(path, data.encode())
        self.assertTrue(cli.read_gates(path)['github_write'])
        self.assertFalse(cli.read_gates(path)['merge_master'])

    def test_unknown_or_cross_project_is_rejected(self):
        with self.assertRaises(SystemExit):
            main(['delivery-worker', '--project', 'unknown'])
        for command in delivery_cli.RUNNERS:
            self.assertNotEqual(main([command, '--project', 'legacy', '--root', '/var/lib/microbig-delivery']), 0)
        with patch('tg_triage.nexora_worker.run') as run:
            self.assertNotEqual(main(['delivery-worker', '--project', 'legacy']), 0)
            run.assert_not_called()

    def test_default_project_may_not_open_nexora_root(self):
        with patch('tg_triage.delivery_worker.Worker') as microbig:
            self.assertNotEqual(main(['delivery-worker', '--root', str(P.delivery)]), 0)
            microbig.assert_not_called()

    def test_units_isolate_writer_and_inbox(self):
        units = Path(__file__).resolve().parents[2]/'systemd'
        worker = (units/'tg-triage-delivery-nexora.service').read_text()
        intake = (units/'tg-triage-delivery-nexora-intake.service').read_text()
        self.assertIn('User=nxdelivery', worker)
        self.assertIn('LoadCredential=nexora-github-token:', worker)
        self.assertIn('PrivateNetwork=yes', intake)
        self.assertNotIn('LoadCredential=', intake)
        self.assertIn('--project legacy', intake)
        self.assertIn('--project legacy', worker)
        self.assertIn('ReadWritePaths=/var/lib/nexora-delivery/inbox', intake)
