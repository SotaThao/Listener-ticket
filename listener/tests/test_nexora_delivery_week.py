"""Two tickets wait for the team while other people keep merging into both branches."""
from tests.test_nexora_delivery_intake import GROUP, SHA, REV, checks
from tests.test_nexora_delivery_send import Sender
from tg_triage import delivery_files as files, delivery_gate as gate, nexora_intake as intake
from tg_triage.delivery_worker import issue_digest
from tg_triage.nexora_flow import CELL_KEYS

PATHS = {101: 'src/demo.ts', 102: 'src/second.ts'}


class BusyWeek(Sender):
    def setUp(self):
        super().setUp()
        self.gates.update(allowed_issues=list(PATHS), merge_staging=False, merge_master=False)
        tree = self.fe.tree({path: self.fe.blob(b'old\n') for path in PATHS.values()})
        self.fe.commits[SHA]['tree'] = self.fe.commits[self.fe.refs['staging']]['tree'] = tree
        self.fe.lazy = True
        self.revision, self.answered = {}, set()
        self.builds = 0

    def ticket(self, n):
        self.env.gd1_ticket(n)
        for table in ('followup_roots', 'messages', 'cases', 'groups'):
            self.db.execute(f"UPDATE {table} SET chat_id=? WHERE issue_number=?", (GROUP, n))
            if table != 'followup_roots':
                self.db.execute(f"UPDATE {table} SET issue_url=? WHERE issue_number=?", (f'{intake.WEB}/issues/{n}', n))
        self.db.commit()
        self.telegram.add(GROUP, n * 10, 'Ảnh bị lệch trên điện thoại')
        self.be.issues[n] = dict(self.be.issue, number=n, id=n, created_at=self.clock.iso(),
                                 body=f'<!-- tg:{GROUP}:{n * 10} -->\nLỗi', html_url=f'{intake.WEB}/issues/{n}')

    def write_report(self, n, revision=None):
        path = PATHS[n]
        patch = f'--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-old\n+new\n'.encode()
        data = dict(project_id='legacy', number=n, issue_id=n, chat_id=GROUP, message=n * 10, title='Bộ lọc',
                    ticket_digest=issue_digest(self.be.issues[n]), state='review-ready' if revision else 'awaiting-approval',
                    rev_sha=REV, plan_meta_sha=REV, models={}, bases={'fe': SHA},
                    plan=dict(status='ready', findings=[dict(repo='fe', path=path, observation='Lỗi')]))
        if revision:
            self.env.write(self.env.review / f'issue-{n}-fe.patch', patch)
            data.update(decision=dict(action='approve', revision=revision), reply='bộ lọc', agent={},
                        patches={'fe': dict(changed=[path], base_sha=SHA, patch_sha=files.digest(patch), checks=checks('fe'))})
        self.env.write(self.env.review / f'issue-{n}.json', data)

    def state(self, n):
        path = self.paths.tickets / f'{n}.json'
        return files.read_json(path) if path.exists() else None

    def order(self, n, action, **payload):
        ledger, view = gate.read_ledger(self.paths), self.state(n)
        snapshot = {k: ledger[k] for k in ('ledger_id', *gate.COUNTERS)}
        snapshot['tickets'] = {str(n): dict(ticket=gate.ticket_counter(ledger, n), reply=gate.ticket_counter(ledger, n, 'reply'))}
        key = files.digest(f'{action}|{n}|{view["revision"]}')
        files.write_json(self.paths.commands / f'{key}.json', dict(
            schema=1, command_id=key, action=action, payload=payload, ticket=n, revision=view['revision'],
            store=view['store_id'], actor='admin', ledger=snapshot, at=int(self.clock())))

    def owner(self, n):
        view = self.state(n)
        if not view:
            return
        if 'execute' in view['actions']:
            self.revision.setdefault(n, view['report']['revision'])
            self.order(n, 'execute', report_revision=self.revision[n])
        elif 'recheck' in view['actions']:
            self.order(n, 'recheck')
        for pr in view['prs']:
            if 'approve_external' in pr['actions']:
                release = None if pr['target'] == 'staging' else view['live']['staging']['release_id']
                self.order(n, 'approve_external', **{k: pr[k] for k in CELL_KEYS if k in pr}, staging_release_id=release)

    def agent(self, n):
        if (self.paths.fixes / f'execute-{n}.json').exists():
            self.write_report(n, self.revision[n])
        for kind in ('check', 'live'):
            path = self.paths.fixes / f'{kind}-{n}.json'
            request = files.read_json(path) if path.exists() else None
            if not request or request['request_id'] in self.answered:
                continue
            self.answered.add(request['request_id'])
            if kind == 'check':
                result = dict(request, state='done', checks=checks('fe'), reason='')
            else:
                result = {k: request[k] for k in ('schema', 'number', 'request_id', 'env', 'release_id')}
                result.update(state='done', verdict='fixed', note='Đã kiểm', evidence={'result': 'đạt'}, at=int(self.clock()))
            self.env.write(self.env.review / f'{kind}-{n}.json', result)

    def test_both_tickets_end_in_one_reply(self):
        self.enable()
        for n in PATHS:
            self.ticket(n)
            self.write_report(n)
        self.clock.advance(1)
        seen, touched, doubled = {}, False, False
        for step in range(150):
            self.tick()
            self.deliver()
            views = {n: self.state(n) for n in PATHS}
            for n, view in views.items():
                seen.setdefault(n, []).append((view['state'], view['reason']) if view else None)
            if all(v and v['state'] == 'replied' for v in views.values()):
                break
            for n in PATHS:
                self.agent(n)
                self.owner(n)
            for n, view in views.items():
                for pr in view['prs'] if view else ():
                    if pr['state'] == 'external_wait' and step % 4 == 0:
                        self.fe.merge(pr['pr'])
                        self.be.issues[n]['state'] = 'closed' if pr['target'] == 'master' else 'open'
                        if not doubled:
                            # The second merge lands before anybody has read the first, and the first gets no build.
                            doubled = True
                            self.fe.push('staging', double=b'x')
                        elif pr['target'] == 'staging' and not touched:
                            touched = True
                            self.fe.push('staging', **{PATHS[n]: b'new\nmore\n'})
            for target in ('staging', 'master'):
                if step % 5 == 0:
                    self.fe.push(target, **{f'src/noise{step}.ts': b'x'})
                if step % 5 == 1:
                    self.built(self.fe, target)
            self.clock.advance(60)
        else:
            self.fail({n: list(dict.fromkeys(s))[-12:] for n, s in seen.items()})
        self.assertTrue(touched and doubled)
        self.assertEqual(sorted(m['reply_to'] for m in self.telegram.sent), [1010, 1020])
        self.assertEqual(len(self.fe.writes('^/pulls$')), 4)
        self.assertFalse(self.fe.writes('merge|graphql'))


del Sender
