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
        hub.files_at(version)[repo.workflow_path] = hub.workflow_blob
        start = int(self.clock())
        self.clock.advance(7)
        jobs = [dict(id=rid*10 + i, name=name, status='completed', conclusion='success', run_id=rid, run_attempt=1,
                     head_sha=version, started_at=iso(start + i*3), completed_at=iso(start + i*3 + 3),
                     html_url=f"{run['html_url']}/job/{rid*10 + i}", steps=[])
                for i, name in enumerate((repo.build_job, repo.deploy_job))]
        if repo.rollout_step:
            jobs[1]['steps']=[dict(name=repo.rollout_step, conclusion='success', status='completed')]
        hub.jobs[rid, 1] = jobs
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

    def test_fe_three_reads_pinned_workflow_and_live_binding(self):
        self.drafts()
        self.approve()
        self.fe.merge(squash=True)
        self.built(self.fe, 'staging')
        self.gates['workflow_blob']['fe']['staging'] = SHA
        self.samples()
        self.assertFalse((self.paths.fixes/'live-101.json').exists())
        self.gates['workflow_blob']['fe']['staging'] = self.fe.workflow_blob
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

    def test_overlap_and_page_outside_build(self):
        self.drafts()
        self.approve()
        self.fe.merge()
        jobs = self.built(self.fe, 'staging')
        self.pages['fe', 'staging']['last_modified']=formatdate(int(self.clock()) + 5, usegmt=True)
        self.samples()
        self.assertFalse((self.paths.fixes/'live-101.json').exists())
        jobs2 = self.built(self.fe, 'staging')
        jobs[0].update(started_at=jobs2[0]['started_at'], completed_at=jobs2[0]['completed_at'])
        self.samples()
        self.assertFalse((self.paths.fixes/'live-101.json').exists())

    def test_staging_revert_voids_master(self):
        self.stage()
        self.assertIn('approve_external', self.view['prs'][1]['actions'])
        self.fe.refs['staging'] = SHA
        self.approve(target='master')
        self.assertNotIn('external_wait', [p['state'] for p in self.view['prs']])
        self.assertNotEqual(self.view['live'].get('staging', {}).get('verdict'), 'fixed')

    def test_same_sha_rebuilt_needs_another_live_check(self):
        self.stage()
        previous = self.view['live']['staging']['release_id']
        self.built(self.fe, 'staging')
        self.samples()
        self.assertNotEqual(self.view['live']['staging']['release_id'], previous)
        self.assertFalse(self.view['prs'][1]['actions'])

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
