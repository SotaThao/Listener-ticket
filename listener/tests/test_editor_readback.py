"""T2.G crash recovery contract. All fixtures are local and synthetic."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest

from tools.t2_readback import Case, Hold, audit_copy, recover


def digest(value):
    return sha256(value.encode()).hexdigest()


class EditorReadbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = self.connect()
        self.db.executescript("""
            CREATE TABLE events(job TEXT, stage TEXT, at INTEGER, data TEXT, PRIMARY KEY(job,stage));
            CREATE TABLE held(fingerprint TEXT PRIMARY KEY, job TEXT);
        """)
        self.case = Case('demo', 43, None, digest('file'), 321)
        self.comment = replace(self.case, comment=876)
        self.calls = 0
        self.seed(self.case)

    def connect(self):
        db = sqlite3.connect(self.tmp.name + '/probe.db', isolation_level=None, timeout=0)
        self.addCleanup(db.close)
        return db

    def seed(self, case):
        kind = 'issue' if case.comment is None else 'comment'
        number = None if kind == 'issue' else case.issue
        key = f'demo:{kind}:png'
        marker = f'[T2-E2E] demo-{kind}-png'
        auth = dict(qaMode='same-account', qaAuth='shared-readonly')
        image = dict(sha256=digest('file'), bytes=321)
        upload = dict(marker=marker, kind=kind, repo='PersonalProjectJob/telegram-agent',
                      repoId=1411467012, writer='SotaThao', qa='SotaThao', issue=number,
                      body=marker + '\n\nSynthetic attachment check.\n\n', name='sample.png', **image, **auth)
        held = json.dumps([1411467012, kind, number, 'png', image['sha256']], separators=(',', ':'))
        self.db.execute("INSERT INTO held VALUES (?,?)", (held, key))
        asset = 'https://github.com/user-attachments/assets/aaabbccc-1234-1234-1234-00000000000' + ('1' if number else '2')
        body = upload['body'] + f'<img width="480" height="180" alt="sample" src="{asset}" />'
        candidate = dict(url=asset, sha256=image['sha256'])
        phase = dict(phase='upload')
        events = [('upload', upload)]
        if number:
            events.append(('selection_claimed', dict(version=1, receipt=digest(json.dumps(upload)),
                                                     code='OPEN_CONTROL', beforeFileChooser=True)))
        events += [
            ('forward-policy', phase), ('asset-candidate', candidate), ('response-policy', dict(status=201)),
            ('forward-asset', phase), ('response-asset', dict(status=204)), ('forward-confirm', phase),
            ('response-confirm', dict(status=200)), ('confirmed-candidate', candidate),
            ('attached', dict(body=body, url=asset, **auth)), ('proved', image),
            ('submit', dict(upload, body=body, url=asset)), ('forward-submit', dict(phase='submit')),
            ('response-submit', dict(status=200))]
        self.db.executemany("INSERT INTO events VALUES (?,?,?,?)",
                            [(key, k, n, json.dumps(v)) for n, (k, v) in enumerate(events, 1)])

    def observe(self, request):
        self.calls += 1
        self.assertFalse(self.db.in_transaction)
        self.assertFalse({'body', 'sha256', 'bodyHash', 'url'} & request.keys())
        raw, = self.db.execute("SELECT data FROM events WHERE job=? AND stage='submit'",
                               (request['job'],)).fetchone()
        sub = json.loads(raw)
        dest = 'https://github.com/PersonalProjectJob/telegram-agent/issues/43'
        if sub['kind'] == 'comment':
            dest += '#issuecomment-876'
        return dict(request, author='SotaThao', private=True, open=True, matches=1, permalink=dest,
                    bodyHash=digest(sub['body']), media=dict(sha256=digest('file'), bytes=321, width=480, height=180))

    def run_case(self, **patch):
        return recover(self.db, self.case, lambda q: dict(self.observe(q), **patch))

    def stages(self):
        return self.db.execute("SELECT * FROM events ORDER BY rowid").fetchall()

    def test_restart_is_idempotent(self):
        old = self.stages()
        self.assertEqual(self.run_case()['media'], 'verified')
        first = self.stages()
        self.assertEqual(first[:len(old)], old)
        self.assertEqual([s for _, s, _, _ in first[len(old):]], ['published', 'qa-media'])
        self.assertFalse(recover(self.connect(), self.case, self.observe)['added'])
        self.assertEqual(self.calls, 1)
        self.assertEqual(self.stages(), first)

    def test_independent_comment_receipt(self):
        self.seed(self.comment)
        self.run_case()
        result = recover(self.db, self.comment, self.observe)
        self.assertTrue(result['permalink'].endswith('/issues/43#issuecomment-876'))
        self.assertEqual(self.calls, 2)

    def test_lost_http_response(self):
        self.db.execute("DELETE FROM events WHERE stage='response-submit'")
        self.assertTrue(self.run_case()['added'])

    def test_no_link_or_submit(self):
        self.db.execute("DELETE FROM events WHERE at>6 OR stage='asset-candidate'")
        before = self.stages()
        with self.assertRaises(Hold):
            self.run_case()
        self.assertEqual(self.stages(), before)
        self.assertEqual(self.calls, 0)

    def test_rejects_wrong_or_incomplete_qa_proof(self):
        before = self.stages()
        for k, v in [('author','other'), ('repoId',1), ('private',1), ('open',False), ('matches',2),
                     ('matches',True), ('bodyHash', digest('extra space')), ('nonce','prior'),
                     ('job','other:issue:png'), ('qa','someone'), ('marker','wrong'), ('label','other'),
                     ('permalink','https://github.com/PersonalProjectJob/telegram-agent/issues/43#issuecomment-876'),
                     ('permalink','https://github.com/PersonalProjectJob/telegram-agent/issues/45'),
                     ('extra', 'secret')]:
            with self.subTest(k=k), self.assertRaises(Hold):
                self.run_case(**{k:v})
        self.assertEqual(self.stages(), before)

    def test_no_match_on_wrong_comment_id(self):
        self.seed(self.comment)
        with self.assertRaises(Hold):
            recover(self.db, replace(self.comment, comment=999), self.observe)

    def test_wrong_comment_parent_and_claim(self):
        self.seed(self.comment)
        with self.assertRaises(Hold):
            recover(self.db, replace(self.comment, issue=42), self.observe)
        self.db.execute("UPDATE events SET at=2 WHERE stage='upload'")
        with self.assertRaises(Hold):
            recover(self.db, self.comment, self.observe)
        self.assertEqual(self.calls, 0)

    def test_stage_corruption_stops_before_browser(self):
        for _, stage, _, raw in self.stages():
            with self.subTest(stage=stage), self.assertRaises(Hold):
                self.db.execute("UPDATE events SET data='{}' WHERE stage=?", (stage,))
                self.run_case()
            self.db.execute("UPDATE events SET data=? WHERE stage=?", (raw,stage))
        self.assertEqual(self.calls, 0)

    def test_ambiguous_json(self):
        self.db.execute("""UPDATE events SET data='{"status":401,"status":200}' WHERE stage='response-submit'""")
        with self.assertRaises(Hold):
            self.run_case()

    def test_writes_in_other_connection_are_seen(self):
        def other(request):
            check = self.observe(request)
            self.connect().execute("UPDATE events SET at=at+1 WHERE stage='response-submit'")
            return check
        with self.assertRaises(Hold):
            recover(self.db, self.case, other)
        self.assertFalse(self.db.in_transaction)
        self.assertFalse(any(s=='published' for _,s,_,_ in self.stages()))

    def test_lost_reservation(self):
        def drop(request):
            self.connect().execute("DELETE FROM held")
            return self.observe(request)
        with self.assertRaises(Hold):
            recover(self.db, self.case, drop)

    def test_race_only_one_receipt(self):
        def second(request):
            self.assertTrue(recover(self.connect(), self.case, self.observe)['added'])
            return self.observe(request)
        with self.assertRaises(Hold):
            recover(self.db, self.case, second)
        self.assertEqual(sum(s=='published' for _,s,_,_ in self.stages()), 1)

    def test_sql_failure_rolls_back(self):
        self.db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON events WHEN NEW.stage='qa-media'
                           BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        old = self.stages()
        with self.assertRaises(sqlite3.IntegrityError):
            self.run_case()
        self.assertEqual(self.stages(), old)
        self.assertFalse(self.db.in_transaction)

    def test_already_published_cannot_be_replaced(self):
        self.run_case()
        self.db.execute("UPDATE events SET data='{}' WHERE stage='published'")
        with self.assertRaises(Hold):
            self.run_case()
        self.assertEqual(self.calls, 1)

    def test_wrong_png_keeps_ticket_and_records_error(self):
        result = self.run_case(media=dict(sha256=digest('other'), bytes=321, width=480, height=180))
        self.assertEqual(result['media'], 'unverified')
        self.assertTrue(result['added'])

    def test_unavailable_image_keeps_receipt(self):
        self.assertEqual(self.run_case(media=None)['media'], 'unverified')
        self.assertFalse(self.run_case()['added'])
        self.assertEqual(self.calls, 1)

    def test_rejects_unsafe_input(self):
        for k,v in [('trial','x/y'),('issue',True),('comment',0),('sha256','x'),('size',0)]:
            with self.subTest(k=k), self.assertRaises(Hold):
                recover(self.db, replace(self.case, **{k:v}), self.observe)
        self.assertEqual(self.calls, 0)

    def test_rejects_damaged_existing_media_proof(self):
        self.run_case()
        self.db.execute("UPDATE events SET data=replace(data, 'verified', 'unverified') WHERE stage='qa-media'")
        with self.assertRaises(Hold):
            self.run_case()
        self.assertEqual(self.calls, 1)

    def test_malformed_browser_media_is_not_a_render_error(self):
        with self.assertRaises(Hold):
            self.run_case(media={'extra': 'unexpected'})
        self.assertFalse(any(s=='published' for _,s,_,_ in self.stages()))

    def test_distinct_links_required_for_the_two_editors(self):
        self.seed(self.comment)
        self.db.execute("""UPDATE events SET data=replace(data, '000000000001', '000000000002')
                           WHERE job='demo:comment:png' AND stage='submit'""")
        root = Path(self.tmp.name)
        with self.assertRaises(Hold):
            audit_copy(root/'probe.db', root/'copy.db', [self.case, self.comment], self.observe)
        self.assertEqual(self.calls, 0)

    def test_real_copy_boundary_and_first_upload_without_url(self):
        self.seed(self.comment)
        first = "old:issue:png"
        self.db.execute("INSERT INTO held VALUES ('first',?)", (first,))
        self.db.execute("""INSERT INTO events SELECT ?, stage,at,data FROM events
                           WHERE job='demo:issue:png' AND at<=6 AND stage<>'asset-candidate'""", (first,))
        old = self.stages()
        root = Path(self.tmp.name)
        report = audit_copy(root/'probe.db', root/'copy.db', [self.case, self.comment], self.observe)
        self.assertEqual(old, self.stages())
        self.assertEqual(report['addedRows'], 4)
        self.assertEqual(report['reservations'], 3)
        self.assertEqual(report['reopenedChanges'], 0)
        copied = sqlite3.connect(root/'copy.db')
        self.addCleanup(copied.close)
        self.assertEqual(copied.execute("SELECT count(*) FROM events WHERE job=?", (first,)).fetchone(), (5,))
        with self.assertRaises(Hold):
            recover(copied, replace(self.case, trial='old'), self.observe)
        self.assertEqual(self.calls, 2)
        self.assertEqual(copied.execute("SELECT COUNT(*) FROM events WHERE stage='published'").fetchone(), (2,))
        self.assertEqual(copied.execute("SELECT COUNT(*) FROM events WHERE stage='qa-media'").fetchone(), (2,))

    def test_never_copy_over_existing_file(self):
        source = Path(self.tmp.name)/'probe.db'
        with self.assertRaises(Hold):
            audit_copy(source, source, [self.case], self.observe)
        self.assertEqual(self.calls, 0)
