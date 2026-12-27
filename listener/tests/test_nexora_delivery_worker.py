"""Use real gate files, intake, SQLite, git apply and two independent GitHub object graphs."""
import re
from unittest.mock import patch

from tests.delivery_support import FakeGitHub
from tests.test_nexora_delivery_intake import GROUP, N, P, PATHS, SHA, SITE, Setup, checks
from tg_triage import delivery_files as files, delivery_gate as gate, nexora_worker as worker
from tg_triage.delivery_github import GitHubError
from tg_triage.delivery_worker import issue_digest
from tg_triage.nexora_flow import CELL_KEYS


class Hub(FakeGitHub):
    def __init__(self, repo, clock):
        super().__init__(clock)
        self.repo = P.repository(repo)
        self.right, self.scopes, self.conflict, self.truncated = False, {'repo'}, False, False
        self.lazy = False
        self.path = PATHS[repo]
        self.refs = dict(master=SHA, main=SHA)
        self.commits[SHA] = dict(tree=self.tree({self.path: self.blob(b'old\n')}), parents=[])
        # staging lacks one production commit.
        self.refs['staging'] = self.commit(self.commits[SHA]['tree'], [])
        self.issue = self.add_issue(N, body=f'<!-- tg:{GROUP}:1010 -->\nLỗi', labels=['bug', 'triage', 'source:telegram'])
        self.issue.update(id=1234, user=dict(id=SITE['actor']), created_at=clock.iso(),
                          html_url='https://github.com/' + P.repository('be').name + '/issues/101')
        self.issues.clear()

    def push(self, target, **changes):
        """Somebody else's merge into a target branch."""
        files_now = dict(self.files_at(target))
        for name, data in changes.items():
            files_now[self.path if name == 'approved' else name] = self.blob(data)
        self.refs[target] = self.commit(self.tree(files_now), [self.refs[target]])
        return self.refs[target]

    def combined(self, head, tip):
        """Three-way merge by file; None on a conflict."""
        ours, theirs = self.files_at(tip), self.files_at(head)
        base = self.files_at(self.commits[head]['parents'][0])
        result = dict(ours)
        for name in theirs:
            if theirs[name] != base.get(name):
                if ours.get(name) not in (base.get(name), theirs[name]):
                    return None
                result[name] = theirs[name]
        return self.tree(result)

    def refresh(self, pr):
        """As GitHub does it: base.sha never moves, the first read after a push only starts the computation."""
        tip, head = self.refs[pr['base']['ref']], pr['head']['sha']
        if pr['state'] != 'open' or self.commits[pr['merge_commit_sha']]['parents'][0] == tip:
            return
        if self.lazy and pr.get('mergeable') is not None:
            pr.update(mergeable=None, mergeable_state='unknown')
            return
        tree = self.combined(head, tip)
        pr.update(mergeable=tree is not None, mergeable_state='clean' if tree else 'dirty')
        if tree:
            pr['merge_commit_sha'] = self.commit(tree, [tip, head])

    def get(self, path):
        path = path.removesuffix('?per_page=1&page=2')
        if match := re.match(r'/actions/workflows/\d+/runs\?branch=(\w+)&per_page=50$', path):
            self.calls.append(('GET', path))
            return dict(workflow_runs=[dict(r) for r in self.runs if r['head_branch'] == match[1]])
        if match := re.fullmatch(r'/pulls/(\d+)', path):
            self.refresh(self.pulls[int(match[1])])
        if path == '':
            self.calls.append(('GET', path))
            return dict(id=self.repo.id, full_name=self.repo.name, permissions=dict(push=True),
                        allow_merge_commit=True, allow_squash_merge=True, delete_branch_on_merge=False)
        if path.startswith('/branches/'):
            if path.endswith('/protection'):
                return dict(restrictions=None, required_status_checks=None, required_pull_request_reviews=None,
                            required_linear_history=dict(enabled=False))
            return dict(protected=True)
        if path.startswith('/rulesets/'):
            return dict(id=1, enforcement='active', current_user_can_bypass='never',
                        rules=self.pages('/rules/branches/staging'))
        if path.startswith('/git/trees/'):
            key = path.split('/')[-1]
            folders, tree = {}, []
            for name, value in self.trees[key].items():
                folder, sep, rest = name.partition('/')
                if sep:
                    folders.setdefault(folder, {})[rest] = value
                else:
                    tree.append(dict(path=name, type='blob', mode='100644', sha=value))
            tree += [dict(path=name, type='tree', mode='040000', sha=self.tree(value)) for name, value in folders.items()]
            return dict(tree=tree, truncated=self.truncated)
        if path.startswith('/pulls/') and self.conflict:
            return dict(super().get(path), mergeable=False)
        return super().get(path)

    def pages(self, path, key=None):
        if path.startswith('/rules/branches/'):
            rule = dict(type='pull_request', ruleset_id=1, parameters=dict(required_approving_review_count=0,
                        require_code_owner_review=False, required_review_thread_resolution=False,
                        allowed_merge_methods=['merge', 'squash']))
            return [rule] if self.right else [rule, dict(type='update', ruleset_id=1)]
        if path.startswith('/rulesets?'):
            return [dict(id=1, enforcement='active')]
        return super().pages(path, key)

    def post(self, path, body):
        if path == '/git/trees':
            body = dict(body, tree=[dict(t, sha=self.blob(t['content'].encode())) for t in body['tree']])
        if path != '/pulls':
            return super().post(path, body)
        failure = self._enter('POST', path)
        if failure and not failure['applied']:
            self._raise(failure)
        assert body['draft'] is True and 'Refs vlink-group/vlink-nexora#10' in body['body']
        number = len(self.pulls) + 42
        branch, target = body['head'], body['base']
        head, base = self.refs[branch], self.refs[target]
        pr = self.add_pull(number, branch, head, target, self.repo.name)
        pr['head']['repo']['id'] = self.repo.id
        pr['base'].update(sha=base, repo=dict(full_name=self.repo.name, id=self.repo.id))
        pr.update(draft=True, node_id=f'node{number}', body=body['body'],
                  merge_commit_sha=self.commit(self.commits[head]['tree'], [base, head]))
        before = self.files_at(self.commits[head]['parents'][0])
        self.pr_files[number] = [dict(filename=name, status='modified', sha=value)
                                 for name, value in self.files_at(head).items() if before[name] != value]
        if failure:
            self._raise(failure)
        return dict(number=number)

    def ready(self, node_id):
        self._enter('POST', '/graphql')
        self.pulls[int(node_id[4:])]['draft'] = False
        return dict(id=node_id, isDraft=False)

    def merge(self, number=42, *, squash=False, tree=None):
        p = self.pulls[number]
        head, tip = p['head']['sha'], self.refs[p['base']['ref']]
        sha = self.commit(tree or self.combined(head, tip), [tip] + ([] if squash else [head]))
        p.update(draft=False, state='closed', merged=True, merged_at=self.clock.iso(), merge_commit_sha=sha)
        self.refs[p['base']['ref']] = sha
        return sha

    def put(self, path, body):
        failure = self._enter('PUT', path)
        n = int(path.split('/')[2])
        assert body == dict(sha=self.pulls[n]['head']['sha'], merge_method='merge')
        assert not self.pulls[n]['draft']
        result = dict(sha=self.merge(n), merged=True)
        if failure:
            self._raise(failure)
        return result

    def patch(self, path, body):
        assert path == '/issues/101' and body == {'state':'closed'}
        self._enter('PATCH', path)
        self.issue['state'] = 'closed'
        return self.issue


class Scenario(Setup):
    def setUp(self):
        super().setUp()
        self.gh = {repo: Hub(repo, self.clock) for repo in ('be', 'fe')}
        self.be, self.fe = self.gh.values()
        self.env.admin.profile = P
        self.gates = dict(allowed_issues=[N], github_write=True, merge_staging=True, merge_master=True,
                          telegram_send=True)
        gate.write_ledger(self.paths, gate.new_ledger(self.clock()))

    def tick(self):
        self.export()
        worker.run(self.paths, self.gh, gates=lambda: dict(self.gates), clock=self.clock, monotonic=self.clock,
                   profile_path=self.profile)
        self.overview = files.read_json(self.paths.view / 'overview.json')
        path = self.paths.tickets / '101.json'
        self.view = files.read_json(path) if path.exists() else None

    def command(self, action, ticket=N, **payload):
        ledger = gate.read_ledger(self.paths)
        snapshot = {k:ledger[k] for k in ('ledger_id', *gate.COUNTERS)}
        snapshot['tickets'] = {} if ticket is None else {str(N):dict(
            ticket=gate.ticket_counter(ledger, N), reply=gate.ticket_counter(ledger, N, 'reply'))}
        revision = (self.overview['policy'] if ticket is None else self.view)['revision']
        store = self.overview['store_id']
        key = files.digest('|'.join((store, action, str(ticket), str(revision), files.canonical(payload).decode())))
        files.write_json(self.paths.commands / (key + '.json'), dict(schema=1, command_id=key, action=action,
                         payload=payload, ticket=ticket, revision=revision, store=store, actor='admin-ui.000000000000', ledger=snapshot,
                         at=int(self.clock())))

    def enable(self):
        self.tick()
        self.command('set_policy', None, key='enabled', value=True)
        self.tick()
        self.assertTrue(self.overview['policy']['enabled'])
        self.clock.advance(2)

    def propose(self, repos=('fe',)):
        self.enable()
        self.source()
        self.be.issue.update(created_at=self.clock.iso())
        self.be.issues[N] = self.be.issue
        self.digest = issue_digest(self.be.issue)
        self.rev = self.report(repos, state='awaiting-approval', digest=self.digest)
        self.tick()
        self.assertIn('execute', self.view['actions'])
        self.command('execute', report_revision=self.rev)
        self.tick()
        self.assertEqual(files.read_json(self.paths.fixes / 'execute-101.json')['report_revision'], self.rev)
        self.report(repos, revision=self.rev, digest=self.digest)

    def drafts(self, repos=('fe',)):
        self.propose(repos)
        self.tick()

    def approve(self, action='approve_external', repo='fe', target='staging'):
        p = next(p for p in self.view['prs'] if p['repo'] == repo and p['target'] == target)
        payload = {k:p[k] for k in CELL_KEYS if k != 'staging_release_id'}
        self.command(action, **payload, staging_release_id=None if target == 'staging'
                     else self.view['live']['staging']['release_id'])
        self.tick()


class Worker(Scenario):
    def test_two_repos_same_pr_numbers_and_order(self):
        self.drafts(('be', 'fe'))
        self.assertEqual(len(self.view['prs']), 4, self.view)
        for hub in self.gh.values():
            self.assertEqual(len(hub.writes('^/git/commits')), 1)
            self.assertEqual(len(hub.writes('^/git/refs')), 1)
            self.assertEqual(set(hub.pulls), {42, 43})
            self.assertEqual(hub.pulls[42]['head'], hub.pulls[43]['head'])
        self.assertEqual([p['repo'] for p in self.view['prs'] if p['actions']], ['be'])
        self.assertEqual(self.view['prs'][0]['carried'], 1)
        self.approve(repo='fe')
        self.assertNotIn('external_wait', [p['state'] for p in self.view['prs']])
        self.approve(repo='be')
        self.assertEqual(self.view['prs'][0]['state'], 'external_wait')
        self.assertFalse(self.be.writes('merge|graphql'))

    def test_unapproved_manual_merge_and_conflict(self):
        self.fe.conflict = True
        self.drafts()
        self.assertFalse(any(p['actions'] for p in self.view['prs']))
        self.fe.merge(43)
        self.tick()
        self.assertTrue(self.view['cancel_reason'])
        self.assertFalse(any(p['actions'] for p in self.view['prs']))

    def test_no_right_never_attempts_ready_or_merge(self):
        self.drafts()
        self.assertEqual(self.view['prs'][0]['actions'], ['approve_external'])
        self.approve('merge')
        self.assertFalse(self.fe.writes('graphql|merge'))

    def test_lost_merge_read_back_once(self):
        self.fe.right = True
        self.drafts()
        self.assertIn('merge', self.view['prs'][0]['actions'])
        self.fe.fail('PUT', 'merge', applied=True)
        self.approve('merge')
        self.tick()
        self.tick()
        self.assertEqual(len(self.fe.writes('merge')), 1)
        self.assertEqual(len(self.fe.writes('graphql')), 1)
        self.assertEqual(self.view['prs'][0]['merge_sha'], self.fe.refs['staging'])

    def test_lost_pr_read_back_then_only_missing_draft(self):
        self.fe.fail('POST', '^/pulls$', applied=True)
        self.drafts()
        self.tick()
        self.tick()
        self.assertEqual(len(self.fe.writes('^/pulls$')), 2)
        self.assertEqual(len(self.view['prs']), 2)

    def test_lost_pr_response_then_team_merge_recovers_the_pair(self):
        self.fe.fail('POST', '^/pulls$', applied=True)
        self.drafts()
        self.fe.merge()
        self.tick()
        self.assertEqual(len(self.view['prs']), 2)
        self.assertEqual(self.view['prs'][0]['state'], 'merge_unknown')
        self.assertEqual(self.view['prs'][0]['actions'], ['approve_external'])
        self.approve()
        self.assertEqual(self.view['prs'][0]['merge_sha'], self.fe.refs['staging'])
        self.assertEqual(len(self.fe.writes('^/pulls$')), 2)

    def test_merged_master_is_recovered_even_after_the_base_changes(self):
        original = self.fe.post
        def lose_master(path, data):
            if path == '/pulls' and data['base'] == 'master':
                self.fe.fail('POST', '^/pulls$', applied=True)
            return original(path, data)
        with patch.object(self.fe, 'post', lose_master):
            self.drafts()
        self.fe.merge(43)
        self.tick()
        self.assertEqual(len(self.view['prs']), 2)
        self.assertEqual(self.view['prs'][1]['state'], 'merge_unknown')
        self.assertEqual(self.view['prs'][1]['actions'], [])
        self.assertEqual(len(self.fe.writes('^/pulls$')), 2)

    def test_lost_pr_response_then_closed_unmerged_stays_held(self):
        self.fe.fail('POST', '^/pulls$', applied=True)
        self.drafts()
        self.fe.pulls[42].update(state='closed')
        self.tick()
        self.assertEqual(self.view['state'], 'hold')
        self.assertEqual(len(self.fe.writes('^/pulls$')), 1)

    def test_cancel_discovers_merged_pr_without_link_after_response_loss(self):
        self.fe.fail('POST', '^/pulls$', applied=True)
        self.drafts()
        self.assertFalse(self.view['prs'])
        self.fe.merge()
        self.assertIsNone(self.env.admin.stop_for_cancel(N, 'admin'))
        self.tick()
        self.assertFalse(self.be.writes())
        self.assertEqual(self.view['state'], 'cancelled')
        self.assertIn('FE #42', self.view['reason'])
        self.assertIn('nhóm', self.view['reason'])
        self.assertFalse(list(self.paths.outbox.iterdir()))

    def test_cancel_after_unobserved_create_pr_can_close_the_issue(self):
        self.fe.fail('POST', '^/pulls$')
        self.drafts()
        self.assertIsNone(self.env.admin.stop_for_cancel(N, 'admin'))
        self.tick()
        self.assertEqual(self.view['state'], 'cancelled')
        self.assertEqual(self.be.writes(), [('PATCH', '/issues/101')])

    def test_crash_before_create_pr_response_does_not_block_cancellation_forever(self):
        self.propose()
        original = self.fe.post
        def interrupt(path, data):
            if path == '/pulls':
                raise KeyboardInterrupt
            return original(path, data)
        with patch.object(self.fe, 'post', interrupt), self.assertRaises(KeyboardInterrupt):
            self.tick()
        self.tick()
        self.assertIsNone(self.env.admin.stop_for_cancel(N, 'admin'))
        self.tick()
        self.assertEqual(self.view['state'], 'cancelled')
        self.assertEqual(self.be.writes(), [('PATCH', '/issues/101')])

    def test_cancel_racing_a_linked_merge_records_it_and_stops(self):
        self.drafts()
        version = self.fe.merge()
        self.assertIsNone(self.env.admin.stop_for_cancel(N, 'admin'))
        self.tick()
        self.tick()
        self.assertEqual(self.view['state'], 'cancelled')
        self.assertEqual(self.view['prs'][0]['merge_sha'], version)
        self.assertIn('FE #42', self.view['reason'])
        self.assertFalse(self.view['actions'])
        self.assertFalse(self.be.writes())
        self.assertFalse(list(self.paths.outbox.iterdir()))

    def test_unknown_ref_never_reissued(self):
        self.fe.fail('POST', '/git/refs')
        self.drafts()
        self.tick()
        self.assertEqual(len(self.fe.writes('/git/refs')), 1)
        self.assertFalse(self.fe.pulls)

    def test_closing_write_gate_with_one_draft_revokes_unfinished_creation(self):
        self.propose()
        original = worker.Store.link
        def interrupt(store, *args):
            original(store, *args)
            raise KeyboardInterrupt
        with patch.object(worker.Store, 'link', interrupt), self.assertRaises(KeyboardInterrupt):
            self.tick()
        self.gates['github_write'] = False
        self.tick()
        self.assertFalse(self.view['permitted'])
        self.assertEqual(len(self.view['prs']), 1)
        self.gates['github_write'] = True
        self.tick()
        self.assertEqual(len(self.fe.pulls), 1)
        self.assertIn('execute', self.view['actions'])
        self.command('execute', report_revision=self.rev)
        self.tick()
        self.assertEqual(len(self.fe.pulls), 2)

    def test_restart_repairs_missing_claim_result_without_repeating_the_write(self):
        self.drafts()
        path = next(p for p in self.paths.claims.glob('*.json') if files.read_json(p).get('kind') == 'create_ref')
        result = path.with_suffix('.result.json')
        result.unlink()  # Worker exited after committing done but before publishing the result.
        self.assertTrue(gate.unfinished_claims(self.paths, ticket=N))
        self.tick()
        self.assertFalse(gate.unfinished_claims(self.paths, ticket=N))
        self.assertEqual(files.read_json(result)['status'], 'done')
        self.assertEqual(len(self.fe.writes('^/git/refs$')), 1)

    def test_revoke_after_reservation(self):
        self.propose()
        original = worker.Worker.reserve
        def stop(w, *args, **kwargs):
            key = original(w, *args, **kwargs)
            gate.revoke(self.paths, 'ticket', N, dict(actor='admin'), lambda *a:None)
            return key
        with patch.object(worker.Worker, 'reserve', stop):
            self.tick()
        self.tick()
        self.assertFalse(self.fe.writes())

    def test_gates_and_scope(self):
        self.propose(('be', 'fe'))
        self.fe.truncated = True
        self.tick()
        self.assertFalse(self.be.writes() + self.fe.writes())
        self.fe.truncated = False
        self.gates['allowed_issues'] = []
        self.tick()
        self.gates['allowed_issues'] = [N]
        self.tick()
        self.assertFalse(self.be.writes() + self.fe.writes())

    def test_head_or_base_moved(self):
        self.fe.right = True
        self.drafts()
        self.fe.pulls[42]['base']['sha'] = self.fe.refs['staging'] = SHA
        self.approve('merge')
        self.assertFalse(self.fe.writes('graphql|merge'))
        for number in (42, 43):
            self.fe.pulls[number]['head']['sha'] = SHA
        self.tick()
        self.assertFalse(any(p['actions'] for p in self.view['prs']))

    def test_two_parent_merge_must_not_drop_the_approved_change(self):
        self.drafts()
        self.approve()
        old_tree = self.fe.commits[self.fe.refs['staging']]['tree']
        self.fe.merge(tree=old_tree)
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'merge_unknown')
        self.assertIsNone(self.view['prs'][0]['merge_sha'])

    def test_two_parent_merge_can_keep_other_edits_in_the_same_file(self):
        self.drafts()
        self.approve()
        self.fe.push('staging', approved=b'old and other work\n')
        combined = self.fe.tree({self.fe.path: self.fe.blob(b'new and other work\n')})
        version = self.fe.merge(tree=combined)
        self.tick()
        self.assertEqual(self.view['prs'][0]['merge_sha'], version)

    def test_squash_must_carry_the_approved_files(self):
        self.drafts()
        self.approve()
        self.fe.merge(squash=True, tree=self.fe.tree({'src/demo.ts': self.fe.blob(b'other\n')}))
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'merge_unknown')
        self.assertIn('khác bản đã duyệt', self.view['reason'])

    def test_merge_without_approval_waits_for_the_owner(self):
        self.drafts()
        self.fe.merge()
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'merge_unknown')
        self.assertEqual(self.view['prs'][0]['actions'], ['approve_external'])
        self.approve()
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'deploy_wait')
        self.assertFalse(self.fe.writes('merge|graphql'))

    def test_off_and_floor(self):
        self.be.issues[N] = self.be.issue
        self.tick()
        self.assertFalse(self.be.calls + self.fe.calls)
        self.enable()
        self.source()
        self.report()
        self.tick()
        self.assertIsNone(self.view)

    def test_followup_replaces_unlinked_snapshot_and_needs_new_approval(self):
        self.propose()
        self.be.issue['body'] += '\nBổ sung thông tin'
        self.tick()  # The report still describes the old issue.
        self.assertFalse(self.fe.writes())
        digest = issue_digest(self.be.issue)
        rev = self.report(state='awaiting-approval', digest=digest)
        self.tick()
        self.assertFalse(self.view['permitted'])
        self.assertFalse((self.paths.fixes / 'execute-101.json').exists())
        self.assertIn('execute', self.view['actions'])
        self.assertEqual(self.view['report']['revision'], rev)
        self.assertFalse(self.fe.writes())
        self.command('execute', report_revision=rev)
        self.tick()
        self.report(revision=rev, digest=digest)
        self.tick()
        self.assertEqual(len(self.view['prs']), 2)

    def test_followup_before_approval_replaces_the_initial_report(self):
        self.enable()
        self.source()
        self.be.issue.update(created_at=self.clock.iso())
        self.be.issues[N] = self.be.issue
        self.report(state='awaiting-approval', digest=issue_digest(self.be.issue))
        self.tick()
        self.be.issue['title'] = 'Bổ sung'
        rev = self.report(state='awaiting-approval', digest=issue_digest(self.be.issue))
        self.tick()
        self.assertIn('execute', self.view['actions'])
        self.assertEqual(self.view['report']['revision'], rev)

    def test_changed_ticket_or_late_command(self):
        self.propose()
        self.be.issue['title'] = 'Thay đổi'
        self.tick()
        self.assertFalse(self.fe.writes())

    def test_merge_requires_fresh_approval_after_gate_closes(self):
        self.fe.right = True
        self.drafts()
        self.gates['merge_staging'] = False
        self.approve('merge')
        self.gates['merge_staging'] = True
        self.tick()
        self.assertFalse(self.fe.writes('graphql|merge'))
        self.approve('merge')
        self.assertEqual(len(self.fe.writes('merge')), 1)

    def test_cancel_closes_only_be_issue_once(self):
        self.drafts()
        files.write_json(self.paths.revoke / '101.cancel', dict(schema=1, ticket=N))
        self.tick()
        self.tick()
        self.assertEqual(self.be.writes(), [('PATCH', '/issues/101')])
        self.assertEqual(self.view['state'], 'cancelled')
        self.assertFalse(self.fe.writes('/issues'))

    def test_exact_preview_required_for_unchecked_tree(self):
        self.drafts()
        self.fe.push('staging', other=b'x')
        self.tick()
        req = files.read_json(self.paths.fixes / 'check-101.json')
        result = dict(req, state='done', checks=checks('fe'), reason='')
        self.env.write(self.env.review / 'check-101.json', dict(result, head_sha=SHA))
        self.tick()
        self.assertFalse(self.view['prs'][0]['actions'])
        self.env.write(self.env.review / 'check-101.json', result)
        self.tick()
        self.assertEqual(self.view['prs'][0]['actions'], ['approve_external'])

    def test_scope_no_token_right_no_master_diff(self):
        self.fe.right = True
        self.fe.scopes = set()
        self.drafts()
        self.assertNotIn('merge', self.view['prs'][0]['actions'])
        self.fe.pr_files[43].append(dict(filename='extra', status='added', sha=SHA))
        self.fe.push('master', other=b'x')
        self.tick()
        self.assertEqual(self.view['prs'][1]['state'], 'approval_void')
        self.assertIn('khác bản vá', self.view['prs'][1]['reason'])

    def test_expired_command(self):
        self.fe.right = True
        self.drafts()
        p = self.view['prs'][0]
        payload = {k:p[k] for k in CELL_KEYS if k != 'staging_release_id'}
        self.command('merge', **payload, staging_release_id=None)
        self.clock.advance(901)
        self.tick()
        self.assertFalse(self.fe.writes('graphql|merge'))

    def test_manual_approval_does_not_survive_changed_branch(self):
        self.drafts()
        self.approve()
        self.fe.pulls[42]['head']['sha'] = SHA
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'approval_void')
        self.assertFalse(self.view['prs'][0]['actions'])
        self.assertFalse(self.fe.writes('merge|graphql'))

    def test_writes_fail_closed_if_one_gate_unknown(self):
        self.propose()
        self.gates['github_write'] = False
        self.tick()
        self.gates['github_write'] = True
        self.tick()
        self.assertFalse(self.fe.writes())

    def test_missing_ledger_voids_approval(self):
        self.drafts()
        self.approve()
        self.paths.ledger.unlink()
        self.tick()
        self.assertFalse(self.overview['policy']['enabled'])
        self.assertNotIn('external_wait', [p['state'] for p in self.view['prs']])
        self.assertFalse((self.paths.fixes / 'execute-101.json').exists())

    def test_branch_rules_rechecked_after_reserving(self):
        self.fe.right = True
        self.drafts()
        original = worker.Worker.reserve
        def change(w, key, n, kind, *args):
            claim = original(w, key, n, kind, *args)
            if kind == 'merge':
                self.fe.right=False
            return claim
        with patch.object(worker.Worker, 'reserve', change):
            self.approve('merge')
        self.assertFalse(self.fe.writes('merge'))
        self.assertIn('nháp', self.view['reason'])

    def test_cancel_confirmed_after_response_loss(self):
        self.drafts()
        files.write_json(self.paths.revoke / '101.cancel', dict(schema=1, ticket=N))
        def lost(*args):
            self.be.issue['state']='closed'
            raise GitHubError()
        with patch.object(self.be, 'patch', side_effect=lost) as call:
            self.tick()
            self.tick()
            self.assertEqual(call.call_count, 1)
        self.assertEqual(self.view['state'], 'cancelled')

    def test_external_approval_survives_other_merges(self):
        self.fe.lazy = True
        self.drafts()
        self.approve()
        for step in range(3):
            self.fe.push('staging', **{f'src/other{step}.ts': b'x'})
            self.tick()
            self.assertEqual(self.view['prs'][0]['state'], 'external_wait', self.view)
        self.fe.merge()
        self.fe.push('staging', later=b'x')
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'deploy_wait')

    def test_conflict_withdraws_and_heals(self):
        self.drafts()
        self.approve()
        old = self.fe.refs['staging']
        self.fe.push('staging', approved=b'conflict\n')
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'approval_void')
        self.assertIn('xung đột', self.view['reason'])
        self.fe.push('staging', approved=b'old\n')
        self.assertNotEqual(self.fe.refs['staging'], old)
        self.tick()
        self.assertEqual(self.view['prs'][0]['actions'], ['approve_external'])

    def test_older_base_is_good_until_its_files_change(self):
        self.propose()
        self.fe.push('master', other=b'x')
        self.tick()
        self.assertEqual(len(self.view['prs']), 2, self.view)
        self.assertEqual(self.fe.commits[self.view['prs'][0]['head_sha']]['parents'], [SHA])

    def test_changed_approved_file_needs_a_new_analysis(self):
        self.propose()
        self.fe.push('master', approved=b'other\n')
        self.tick()
        self.assertFalse(self.fe.writes())
        self.assertIn('phân tích lại', self.view['reason'])

    def test_work_the_agent_did_not_take_is_given_out_again(self):
        self.propose()
        self.report(state='awaiting-approval', digest=self.digest)
        self.clock.advance(901)
        self.tick()
        self.assertIn('cần giao lại', self.view['reason'])
        self.tick()
        self.assertIn('execute', self.view['actions'])

    def test_a_repair_that_failed_gives_its_approval_back(self):
        for state in ('stale', 'execution-failed'):
            with self.subTest(state):
                self.setUp()
                self.propose()
                self.report(state=state, digest=self.digest)
                self.tick()
                self.assertEqual((self.view['state'], self.view['permitted']), ('tracking', False))
                self.assertIn('xem báo cáo', self.view['reason'])
                self.assertNotIn('execute', self.view['actions'])
                self.assertFalse((self.paths.fixes / 'execute-101.json').exists())
                self.report(state='waiting-gd2', digest=self.digest)
                self.tick()
                new = self.report(state='awaiting-approval', revision='e' * 64, digest=self.digest)
                self.tick()
                self.assertIn('execute', self.view['actions'])
                self.command('execute', report_revision=new)
                self.tick()
                self.assertTrue(self.view['permitted'])
                self.assertFalse(self.fe.writes())

    def test_waiting_ticket_costs_few_requests(self):
        self.drafts(('be', 'fe'))
        self.approve(repo='be')
        before = len(self.be.calls) + len(self.fe.calls)
        self.tick()
        self.assertLessEqual(len(self.be.calls) + len(self.fe.calls) - before, 12)

    def test_team_may_close_or_edit_the_issue_after_the_drafts(self):
        self.drafts()
        self.approve()
        self.be.issue.update(state='closed', title='Đã sửa')
        self.fe.merge()
        self.tick()
        self.assertEqual(self.view['prs'][0]['state'], 'deploy_wait', self.view)

    def test_stopped_ticket_can_be_given_out_again(self):
        self.drafts()
        self.approve()
        self.command('stop_ticket')
        self.tick()
        self.command('resume_ticket')
        self.tick()
        self.assertIn('execute', self.view['actions'])
        self.command('execute', report_revision=self.rev)
        self.tick()
        self.tick()
        self.assertEqual(self.view['prs'][0]['actions'], ['approve_external'])
        self.assertEqual(len(self.fe.writes('^/pulls$')), 2)

    def test_refused_write_is_repeated_only_when_asked(self):
        self.fe.fail('POST', '^/pulls$', status=403)
        self.drafts()
        self.tick()
        self.assertEqual(len(self.fe.writes('^/pulls$')), 1)
        self.assertIn('recheck', self.view['actions'])
        self.command('recheck')
        self.tick()
        self.assertEqual(len(self.view['prs']), 2, self.view)

    def test_failed_tree_check_is_repeated_only_when_asked(self):
        self.drafts()
        self.fe.push('staging', other=b'x')
        self.tick()
        path = self.paths.fixes / 'check-101.json'
        first = files.read_json(path)
        self.env.write(self.env.review / 'check-101.json', dict(first, state='failed', checks=[], reason='build'))
        self.tick()
        self.assertIn('không đạt', self.view['reason'])
        self.command('recheck')
        self.tick()
        self.assertNotEqual(files.read_json(path)['request_id'], first['request_id'])

    def test_invalid_preapproval_issue_actor(self):
        self.propose()
        self.be.issue['user']['id'] = 999
        self.tick()
        self.assertFalse(self.fe.writes())

    def test_unknown_branch_recovered_without_ref_replay(self):
        self.fe.fail('POST', '^/git/refs$', applied=True)
        self.drafts()
        self.tick()
        self.assertEqual(len(self.fe.writes('/git/refs')), 1)
        self.assertEqual(len(self.view['prs']), 2)

    def test_profile_missing_never_creates_runtime_state(self):
        self.profile.unlink()
        with self.assertRaises(OSError):
            worker.run(self.paths, self.gh, gates=lambda:self.gates, clock=self.clock, monotonic=self.clock,
                       profile_path=self.profile)
        self.assertEqual(list(self.paths.db.iterdir()), [])
        self.assertFalse(self.fe.calls + self.be.calls)

    def test_unrecognised_command_field_rejected(self):
        self.fe.right = True
        self.drafts()
        p = self.view['prs'][0]
        self.command('merge', **{k:p[k] for k in CELL_KEYS if k != 'staging_release_id'}, staging_release_id=None)
        path = next(path for path in self.paths.commands.iterdir() if files.read_json(path)['action'] == 'merge')
        c = files.read_json(path)
        del c['ledger']['tickets'][str(N)]['ticket']
        files.write_json(path, c)
        self.tick()
        self.assertFalse(self.fe.writes('graphql|merge'))

    def test_ready_failed_never_retried(self):
        self.fe.right = True
        self.drafts()
        with patch.object(self.fe, 'ready', side_effect=GitHubError(403, applied_possible=False)) as ready:
            self.approve('merge')
            self.tick()
            self.assertEqual(ready.call_count, 1)
        self.assertFalse(self.fe.writes('merge'))
        self.assertNotEqual(self.view['state'], 'merging')
