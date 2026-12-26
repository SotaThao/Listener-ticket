from email.utils import formatdate
from unittest.mock import patch

from tests.test_nexora_delivery_worker import Scenario
from tests.test_nexora_delivery_intake import SHA
from tg_triage import delivery_files as files, nexora_proof as proof
from tg_triage.delivery_store import iso


class Release(Scenario):
    def setUp(self):
        super().setUp()
        self.pages = {}
        reader = patch.object(proof, 'page', self.page)
        reader.start()
        self.addCleanup(reader.stop)

    def page(self, repo, target):
        return self.pages[repo.key, target]

    def built(self, hub, target):
        repo = hub.repo
        version = hub.refs[target]
        rid = hub.run('push', version, target)
        run = hub.runs[-1]
        run.update(workflow_id=repo.workflow_id, path=repo.workflow_path,
                   name=proof.workflow_name(repo), head_repository=dict(full_name=repo.name, id=repo.id),
                   repository=dict(full_name=repo.name, id=repo.id), html_url=f'https://github.com/{repo.name}/actions/runs/{rid}')
        start = int(self.clock())
        self.clock.advance(7)
        jobs = [dict(id=rid*10 + i, name=name, status='completed', conclusion='success', run_id=rid, run_attempt=1,
                     head_sha=version, started_at=iso(start + i*3), completed_at=iso(start + i*3 + 3),
                     html_url=f"{run['html_url']}/job/{rid*10 + i}", steps=[])
                for i, name in enumerate((repo.build_job, repo.deploy_job))]
        if repo.rollout_step:
            jobs[1]['steps']=[dict(name=repo.rollout_step, conclusion='success', status='completed')]
        hub.jobs[rid, 1] = jobs
        run.update(run_started_at=jobs[0]['started_at'], updated_at=jobs[1]['completed_at'])
        self.pages[repo.key, target] = dict(status=200, content_type='text/plain' if repo.rollout_step else 'text/html',
                                           last_modified=formatdate(start + 1, usegmt=True))
        return jobs

    def samples(self):
        for _ in range(3):
            self.clock.advance(10)
            self.tick()

    def live_result(self, verdict='fixed', **extra):
        req = files.read_json(self.paths.fixes / 'live-101.json')
        value = {k:req[k] for k in ('schema', 'number', 'request_id', 'env', 'release_id')}
        value.update(state='done', verdict=verdict, note='Đã kiểm', evidence={'result':'đạt'}, at=int(self.clock()))
        self.env.write(self.env.review / 'live-101.json', dict(value, **extra))
        self.tick()
        return req

    def stage(self):
        self.drafts()
        self.approve()
        self.fe.merge(squash=True)
        self.built(self.fe, 'staging')
        self.samples()
        self.live_result()


class Proof(Release):
    def test_no_run_is_distinct(self):
        self.drafts()
        self.approve()
        self.fe.merge()
        self.tick()
        self.assertIn('Đã gộp · Chưa thấy lần dựng', self.view['reason'])
        self.assertEqual(self.view['prs'][0]['state'], 'deploy_wait')
        self.assertFalse(self.view['prs'][1]['actions'])

    def test_be_rollout_and_health(self):
        self.drafts(('be', 'fe'))
        self.approve(repo='be')
        self.be.merge()
        jobs = self.built(self.be, 'staging')
        jobs[1]['steps'][0]['conclusion'] = 'skipped'
        self.tick()
        self.assertFalse(any(p['actions'] for p in self.view['prs']))
        jobs[1]['steps'][0]['conclusion'] = 'success'
        self.pages['be', 'staging']['content_type']='text/html'
        self.tick()
        self.assertFalse(any(p['actions'] for p in self.view['prs']))
        self.pages['be', 'staging']['content_type']='text/plain'
        self.tick()
        self.assertEqual(self.view['prs'][0]['proofs']['served'], 'rollout')
        self.assertEqual(self.view['prs'][2]['actions'], ['approve_external'])

    def test_fe_three_reads_and_live_binding(self):
        self.drafts()
        self.approve()
        self.fe.merge(squash=True)
        self.built(self.fe, 'staging')
        self.tick()
        self.tick()
        self.clock.advance(10)
        self.tick()
        self.assertFalse((self.paths.fixes/'live-101.json').exists())
        self.clock.advance(10)
        self.tick()
        self.assertEqual(self.view['prs'][0]['proofs']['served'], 'page_time')
        self.live_result(release_id='0'*64)
        self.assertFalse(self.view['prs'][1]['actions'])
        self.live_result(evidence={})
        self.assertFalse(self.view['prs'][1]['actions'])
        self.live_result()
        self.assertEqual(self.view['prs'][1]['actions'], ['approve_external'])

    def test_page_outside_build(self):
        self.drafts()
        self.approve()
        self.fe.merge()
        self.built(self.fe, 'staging')
        self.pages['fe', 'staging']['last_modified']=formatdate(int(self.clock()) + 5, usegmt=True)
        self.samples()
        self.assertFalse((self.paths.fixes/'live-101.json').exists())
        self.assertIn('chưa chạy bản mới', self.view['reason'])

    def test_overlap_with_a_build_that_lacks_the_merge(self):
        self.drafts()
        self.approve()
        old = self.built(self.fe, 'staging')
        self.fe.merge()
        new = self.built(self.fe, 'staging')
        for job, other in zip(old, new):
            job.update(started_at=other['started_at'], completed_at=other['completed_at'])
        self.fe.runs[0].update(run_started_at=self.fe.runs[1]['run_started_at'], updated_at=self.fe.runs[1]['updated_at'])
        self.samples()
        self.assertFalse((self.paths.fixes/'live-101.json').exists())

    def test_missing_run_is_healed_by_the_next_build(self):
        self.drafts()
        self.approve()
        self.fe.merge()
        self.tick()
        self.assertIn('Chưa thấy lần dựng', self.view['reason'])
        self.fe.push('staging', other=b'x')
        self.built(self.fe, 'staging')
        self.samples()
        self.assertEqual(self.view['prs'][0]['state'], 'verified')

    def test_live_request_names_the_finished_report(self):
        self.drafts()
        self.approve()
        self.fe.merge()
        self.built(self.fe, 'staging')
        self.samples()
        request = files.read_json(self.paths.fixes / 'live-101.json')
        self.assertEqual(request['report_revision'], files.digest((self.env.review / 'issue-101.json').read_bytes()))
        self.live_result('unsure', state='failed')
        self.assertIn('recheck', self.view['actions'])

    def test_owner_may_confirm_what_the_agent_could_not_see(self):
        self.drafts()
        self.approve()
        self.fe.merge()
        self.built(self.fe, 'staging')
        self.samples()
        release = self.view['live']['staging']['release_id']
        self.command('confirm_live', env='staging', release_id=release)
        self.tick()
        self.assertFalse(self.view['prs'][1]['actions'])
        self.live_result('unsure')
        self.assertIn('confirm_live', self.view['actions'])
        self.command('confirm_live', env='staging', release_id='0' * 64)
        self.tick()
        self.assertFalse(self.view['prs'][1]['actions'])
        self.command('confirm_live', env='staging', release_id=release)
        self.tick()
        self.assertEqual(self.view['prs'][1]['actions'], ['approve_external'])
        self.assertIn('Chủ dự án', self.view['live']['staging']['note'])

    def test_network_error_takes_nothing_back(self):
        self.stage()
        self.fe.fail('GET', 'git/ref/heads/staging')
        self.tick()
        self.assertEqual(self.view['live']['staging']['verdict'], 'fixed')
        self.tick()
        self.assertIn('approve_external', self.view['prs'][1]['actions'])

    def test_staging_revert_voids_master(self):
        self.stage()
        self.assertIn('approve_external', self.view['prs'][1]['actions'])
        self.fe.refs['staging'] = SHA
        self.approve(target='master')
        self.assertNotIn('external_wait', [p['state'] for p in self.view['prs']])
        self.assertNotEqual(self.view['live'].get('staging', {}).get('verdict'), 'fixed')

    def test_later_work_leaves_the_result_unless_it_touches_the_files(self):
        self.stage()
        previous = self.view['live']['staging']['release_id']
        self.fe.push('staging', other=b'x')
        self.built(self.fe, 'staging')
        self.samples()
        self.assertEqual(self.view['live']['staging']['release_id'], previous)
        self.assertEqual(self.view['prs'][1]['actions'], ['approve_external'])
        self.fe.push('staging', approved=b'newer\n')
        self.tick()
        self.assertFalse(self.view['prs'][1]['actions'])
        self.assertNotIn('staging', self.view['live'])
        self.built(self.fe, 'staging')
        self.samples()
        self.live_result()
        self.assertNotEqual(self.view['live']['staging']['release_id'], previous)
        self.assertEqual(self.view['prs'][1]['actions'], ['approve_external'])

    def test_all_four_cells_staging_before_master(self):
        self.drafts(('be', 'fe'))
        for target, number in [('staging', 42), ('master', 43)]:
            for key in ('be', 'fe'):
                self.assertEqual([(p['repo'], p['target']) for p in self.view['prs'] if p['actions']], [(key, target)])
                self.approve(repo=key, target=target)
                self.gh[key].merge(number)
                self.built(self.gh[key], target)
                self.samples()
            request = files.read_json(self.paths.fixes / 'live-101.json')
            self.assertEqual(request['env'], target)
            self.assertEqual(request['versions'], {key:hub.refs[target] for key, hub in self.gh.items()})
            if target == 'staging':
                self.live_result()
            else:
                self.live_result('still')
                self.assertFalse(list(self.paths.outbox.iterdir()))
