from pathlib import Path
import sqlite3
import unittest

from tests.delivery_support import Install, GEN
from tg_triage import delivery_files as files, nexora_intake as intake
from tg_triage.delivery_profiles import profile, NEXORA
from tg_triage.nexora_store import Store

P = profile(NEXORA)
GROUP = -100001
OP = -100002
N = 101
SHA = 'b' * 40
REV = 'd' * 64
SITE = dict(actor=123, groups=[GROUP], ops_group=OP)
PATHS = dict(fe="src/demo.ts", be="backend/Demo.cs")
CHECKS = dict(fe=['install', 'typecheck', 'test', 'lint:tokens', 'build:staging'], be=['restore', 'build'])


def checks(repo):
    return [dict(name=name, ok=True, seconds=1) for name in CHECKS[repo]]


class Setup(unittest.TestCase):
    def setUp(self):
        self.env = e = Install()
        self.addCleanup(e.close)
        self.paths, self.clock = e.paths, e.clock
        self.db = e.listener.connection
        self.routes = dict(version=1, revision=GEN, legacy=None, projects=[])
        e.write(e.routes, self.routes)
        self.profile = Path(e.tmp) / 'profile.json'
        e.write(self.profile, SITE)
        self.start = dict(project_id=NEXORA, repo=P.repository('be').id, groups=[GROUP],
                          generation=GEN, floor=100, enabled_at=int(self.clock()) - 5)
        e.write(e.review / 'start.json', self.start)

    def source(self):
        self.env.gd1_ticket(N)
        for table in ('followup_roots', 'messages', 'cases', 'groups'):
            self.db.execute(f"UPDATE {table} SET chat_id=?", (GROUP,))
            if table != 'followup_roots':
                self.db.execute(f"UPDATE {table} SET issue_url=?", (intake.WEB + '/issues/101',))
        self.db.commit()

    def report(self, repos=('fe',), *, state='review-ready', revision=REV, digest=REV):
        patches, findings = {}, []
        for repo in repos:
            path = PATHS[repo]
            patch = f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-old\n+new\n".encode()
            self.env.write(self.env.review / f'issue-101-{repo}.patch', patch)
            patches[repo] = dict(changed=[path], base_sha=SHA, patch_sha=files.digest(patch), checks=checks(repo))
            findings.append(dict(repo=repo, path=path, observation='Lỗi bộ lọc'))
        data = dict(project_id=NEXORA, number=N, issue_id=1234, chat_id=GROUP, message=1010,
                    title='Bộ lọc', ticket_digest=digest, state=state, rev_sha=REV, plan_meta_sha=REV,
                    plan=dict(status='ready', findings=findings), models={}, bases={r: SHA for r in repos})
        if state == 'review-ready':
            data.update(decision=dict(action='approve', revision=revision), patches=patches,
                        reply='Đã sửa bộ lọc.', agent=dict(cause='Lỗi', change='Sửa', page='/', steps=[], evidence=[]))
        self.env.write(self.env.review / 'issue-101.json', data)
        return files.digest((self.env.review / 'issue-101.json').read_bytes())

    def export(self):
        return intake.run(self.paths, review_state=self.env.review, source_db=self.env.legacy,
                          now=int(self.clock()), profile_path=self.profile)


class Intake(Setup):
    def test_floor_unique_source_and_ownership(self):
        self.source()
        self.report(('be', 'fe'))
        self.assertEqual(self.export(), [N])
        item = files.read_json(self.paths.inbox / 'issue-101.json')
        self.assertEqual(set(item['report']['patches']), {'be', 'fe'})
        self.assertEqual(intake.source_rows(SITE, self.env.legacy, N), {})
        self.db.execute("INSERT INTO followup_roots(root_key,chat_id,source_message_id,group_key,"
                        "case_key,issue_number) VALUES('second',-5,11,'other','other',101)")
        self.db.commit()
        self.assertEqual(self.export(), [])
        self.db.execute("DELETE FROM followup_roots WHERE chat_id=-5")
        self.db.commit()
        other = dict(self.env.route, name='Project', token=None, groups=[GROUP], titles={str(GROUP): 'Group'},
                     since=1, ops_title='Ops')
        self.env.write(self.env.routes, dict(self.routes, projects=[other]))
        self.assertTrue(intake.admin_sources.sources(self.env.legacy)[1])
        self.assertEqual(self.export(), [])
        self.assertFalse(files.read_json(self.paths.inbox / 'route.json')['live'])

    def test_reject_wrong_digest_and_forbidden_scope(self):
        self.source()
        self.report()
        self.env.write(self.env.review / 'issue-101-fe.patch', b'changed')
        self.assertEqual(self.export(), [])
        for path in ('backend/a/Migrations/X.cs', 'backend/XModelSnapshot.cs', 'backend/../X.cs',
                     'backend/X.sql', 'backend/.env.cs', 'backend/X\u200b.cs', 'backend/X.Tests/Demo.cs'):
            self.assertFalse(intake.allowed('be', path), path)
        for path in ('src/latest.js', 'src/foo/[id]/index.tsx', 'src/(shop)/page.tsx'):
            self.assertTrue(intake.allowed('fe', path))
        self.assertFalse(intake.checked('fe', checks('fe')[:-1]))
        self.assertFalse(intake.checked('be', [dict(c, name='pnpm ' + c['name']) for c in checks('be')]))
        self.assertFalse(intake.checked('be', [dict(c, ok=False) for c in checks('be')]))
        # Faults the source already had are passed on, by the two programs that can tell them apart.
        with_known = lambda name, known: [dict(c, known=known) if c['name'] == name else c for c in checks('fe')]
        self.assertTrue(intake.checked('fe', with_known('typecheck', 14)))
        self.assertFalse(intake.checked('fe', with_known('typecheck', 0)))
        self.assertFalse(intake.checked('fe', with_known('typecheck', True)))
        self.assertFalse(intake.checked('fe', with_known('install', 2)))

    def test_no_other_profile_or_pre_activation_source(self):
        self.source()
        self.report()
        self.env.write(self.env.review / 'start.json', dict(self.start, enabled_at=int(self.clock()) + 1))
        self.assertEqual(self.export(), [])
        self.env.write(self.profile, dict(SITE, ops_group=GROUP))
        with self.assertRaises(ValueError):
            intake.read_profile(self.profile)

    def test_internal_numbers_and_release_keys(self):
        s = Store(self.paths.db / 'delivery.sqlite3', clock=self.clock)
        self.addCleanup(s.close)
        s.insert('activations', generation=GEN, floor=100, enabled_at=s.now())
        s.insert('tickets', number=N, activation_id=1, issue_id=1234, chat_id=GROUP, message_id=1010,
                 state='tracking', ticket_digest=REV, report='{}', created_at=s.now(), updated_at=s.now())
        for repo in ('be', 'fe'):
            for pr, target in enumerate(('staging', 'master'), 42):
                s.link(N, repo, target, pr, 'branch', SHA, SHA, [PATHS[repo]])
        rows = s.links(N)
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({r['number'] for r in rows}), 4)
        self.assertEqual([r['github_number'] for r in rows], [42, 43, 42, 43])
        with self.assertRaises(sqlite3.IntegrityError):
            s.link(N, 'be', 'staging', 44, 'branch', SHA, SHA, [])
        self.assertEqual(len(s.linked_tickets(rows[0]['number'])), 1)
        self.assertIn('release_id', {r['name'] for r in s.all('PRAGMA table_info(sends)')})

    def test_same_second_bad_report_cannot_reuse_inbox(self):
        self.source()
        self.report()
        self.assertEqual(self.export(), [N])
        self.env.write(self.env.review / 'issue-101-fe.patch', b'changed')
        self.assertEqual(self.export(), [])
        self.assertFalse((self.paths.inbox/'issue-101.json').exists())

    def test_no_schema_migration_hidden_in_change(self):
        for expression in ('db.Database.MigrateAsync();', 'new MigrationBuilder()', 'Database.EnsureCreated();',
                           'modelBuilder.Entity<Demo>().ToTable("Changed");', 'db.ExecuteSqlRaw(sql);'):
            patch = ('--- a/backend/Demo.cs\n+++ b/backend/Demo.cs\n@@ -1 +1 @@\n-x\n+' + expression + '\n').encode()
            item = dict(base_sha=SHA, patch_sha=files.digest(patch), changed=[PATHS['be']], checks=checks('be'))
            with self.assertRaises(ValueError, msg=expression):
                intake.validate_patch('be', item, dict(bases={'be':SHA}, scope={'be':[PATHS['be']]}), patch)
