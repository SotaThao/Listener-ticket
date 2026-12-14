"""Offline checks for repro-report.py on throwaway SQLite files in the system temp directory."""
import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

loader = importlib.util.spec_from_file_location('repro_report', Path(__file__).with_name('repro-report.py'))
report = importlib.util.module_from_spec(loader)
loader.loader.exec_module(report)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
# Column names and types follow Store.init (model_usage), code_repro_store.init_store /
# rules_creation_store.init_store and classification_log.init_store (only the columns the report reads
# for the capture tables); CHECK and FOREIGN KEY clauses are left out on purpose.
SCHEMA = {
    'model_usage': """CREATE TABLE model_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
        role TEXT NOT NULL, outcome TEXT NOT NULL,
        prompt_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0,
        cache_hit_tokens INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0,
        cost REAL NOT NULL DEFAULT 0)""",
    'code_repro_runs': """CREATE TABLE code_repro_runs (
        run_id TEXT NOT NULL PRIMARY KEY, job_id TEXT NOT NULL UNIQUE, worker_epoch TEXT NOT NULL,
        repo TEXT NOT NULL, issue_number INTEGER, pins TEXT, catalog_sha TEXT, prompt_sha TEXT,
        result TEXT, outcome TEXT NOT NULL, evidence TEXT, evidence_sha TEXT, baseline_run_id TEXT,
        delta TEXT, status_target TEXT, started_at TEXT NOT NULL, finished_at TEXT NOT NULL,
        published_at TEXT, counters TEXT)""",
    'code_repro_jobs': """CREATE TABLE code_repro_jobs (
        job_id TEXT NOT NULL PRIMARY KEY, kind TEXT NOT NULL, intent_id TEXT, batch_id TEXT,
        batch_ordinal INTEGER, repo TEXT NOT NULL, issue_number INTEGER, append_chat_id INTEGER,
        append_message_id INTEGER, source_refs TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
        worker_epoch TEXT, crash_attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
        started_at TEXT, finished_at TEXT)""",
    'classification_runs': """CREATE TABLE classification_runs (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL, phase TEXT NOT NULL)""",
    'classification_tool_calls': """CREATE TABLE classification_tool_calls (
        run_id INTEGER NOT NULL, seq INTEGER NOT NULL, tool TEXT NOT NULL, error TEXT, result_json TEXT,
        PRIMARY KEY(run_id, seq))""",
    'rules_creation_intents': """CREATE TABLE rules_creation_intents (
        intent_id TEXT NOT NULL PRIMARY KEY, topic_id TEXT NOT NULL, caller TEXT NOT NULL,
        repo TEXT NOT NULL, state TEXT NOT NULL, write_kind TEXT, created_at TEXT NOT NULL,
        finished_at TEXT)""",
}
SECRET_TEXT = 'MARKER-never-printed'


def iso(day, hour=0, minute=0, second=0):
    return datetime(2026, 12, day, hour, minute, second, tzinfo=timezone.utc).isoformat(timespec='microseconds')


def epoch(day, hour=0):
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc).timestamp()


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / 'triage.sqlite3'

    def build(self, *tables):
        with closing(sqlite3.connect(self.path)) as database:
            for name in tables:
                database.execute(SCHEMA[name])
            database.commit()
        return self.path

    def insert(self, sql, rows):
        with closing(sqlite3.connect(self.path)) as database:
            database.executemany(sql, rows)
            database.commit()

    def run_report(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = report.main(['--db', str(self.path), *extra], now=NOW)
        return code, out.getvalue(), err.getvalue()

    def run_row(self, run_id, outcome, started, finished, *, published=None, evidence=None, result=None):
        return (run_id, 'job-' + run_id, 'epoch', 'owner/repo', None, None, None, None, result, outcome,
                evidence, None, None, None, None, started, finished, published, None)

    def full_database(self):
        self.build(*SCHEMA)
        self.insert('INSERT INTO code_repro_runs VALUES (' + ','.join('?' * 19) + ')', [
            self.run_row('a', 'ok', iso(5, 10), iso(5, 10, 0, 10), published=iso(5, 10, 1), evidence=SECRET_TEXT),
            self.run_row('b', 'ok', iso(5, 11), iso(5, 11, 0, 30)),
            self.run_row('c', 'router_failure', iso(5, 11, 38, 20), iso(5, 11, 40)),
            self.run_row('d', 'invalid_contract', iso(6, 9), iso(6, 9, 0, 20)),
            self.run_row('old', 'ok', iso(1, 9), iso(1, 9, 0, 5)),
        ])
        self.insert('INSERT INTO model_usage (ts, provider, model, role, outcome, latency_ms) VALUES (?,?,?,?,?,?)', [
            (epoch(5, 10), 'app_server', 'gpt-x', 'repro', 'ok', 900),
            (epoch(5, 11), 'app_server', 'gpt-x', 'repro', 'rate_limited', 10),
            (epoch(5, 12), 'app_server', 'gpt-x', 'repro', 'auth', 10),
            (epoch(5, 13), 'app_server', 'gpt-x', 'repro', 'auth', 10),
            (epoch(6, 9), 'app_server', 'gpt-x', 'repro', 'Bad Outcome ' + SECRET_TEXT, 10),
            (epoch(5, 10), 'router', 'ag/other', 'repro', 'rate_limited', 10),
            (epoch(1, 10), 'app_server', 'gpt-x', 'repro', 'ok', 10),
        ])
        self.insert('INSERT INTO rules_creation_intents VALUES (?,?,?,?,?,?,?,?)', [
            ('i1', 't1', 'c', 'owner/repo', 'done', 'create', iso(5), iso(5, 1)),
            ('i2', 't2', 'c', 'owner/repo', 'issue_proven', 'create', iso(5), None),
            ('i3', 't3', 'c', 'owner/repo', 'posting', 'create', iso(6), None),
            ('i4', 't4', 'c', 'owner/repo', 'escalated', 'escalation', iso(6), iso(6, 1)),
        ])
        self.insert('INSERT INTO code_repro_jobs (job_id, kind, intent_id, repo, source_refs, created_at, status)'
                    ' VALUES (?,?,?,?,?,?,?)', [
            ('j1', 'create', 'i1', 'owner/repo', '[]', iso(5, 9), 'done'),
            ('j2', 'create', 'i2', 'owner/repo', '[]', iso(5, 9), 'done'),
            ('j3', 'create', 'i3', 'owner/repo', '[]', iso(6, 9), 'running'),
            ('j4', 'create', 'i4', 'owner/repo', '[]', iso(6, 9), 'done'),
        ])

    def test_counts_by_day_outcome_percentiles_and_stop_signals(self):
        self.full_database()
        code, out, err = self.run_report('--days', '3')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('2026-12-05  ok=2 router_failure=1', out)
        self.assertIn('2026-12-06  invalid_contract=1', out)
        self.assertNotIn('2026-12-01', out)
        # 2026-12-05 durations are 10, 30 and 100 seconds.
        self.assertIn('2026-12-05  n=3 p50=30.0 p95=100.0', out)
        self.assertIn('2026-12-06  n=1 p50=20.0 p95=20.0', out)
        self.assertIn('2026-12-05  auth=2 ok=1 rate_limited=1 | rate_limited=1 auth=2', out)
        self.assertIn('2026-12-06  other=1 | rate_limited=0 auth=0', out)
        # Only app_server rows count: the router rate_limited row is not in the figures.
        self.assertNotIn('rate_limited=2', out)
        # i1 done and i2 issue_proven count; posting and escalation do not. One run was published.
        self.assertRegex(out, r'Issues created.*\n  2026-12-05  2\n')
        self.assertRegex(out, r'published Evidence\n  2026-12-05  1\n')

    def conclusion_rows(self):
        def result(conclusion, **extra):
            return json.dumps({'contract': 'code_repro/v1', 'conclusion': conclusion, **extra})

        return [
            self.run_row('m1', 'ok', iso(5, 9), iso(5, 9, 0, 5), result=result('matched')),
            self.run_row('m2', 'ok', iso(5, 10), iso(5, 10, 0, 5), result=result('matched')),
            self.run_row('l1', 'ok', iso(5, 11), iso(5, 11, 0, 5), result=result('located')),
            self.run_row('n1', 'ok', iso(5, 12), iso(5, 12, 0, 5), result=result('need_info')),
            self.run_row('f1', 'router_failure', iso(5, 13), iso(5, 13, 0, 5)),
            self.run_row('x1', 'ok', iso(6, 9), iso(6, 9, 0, 5), result=result('not_found')),
            self.run_row('old', 'ok', iso(1, 9), iso(1, 9, 0, 5), result=result('matched')),
        ]

    def test_conclusion_share_per_day_counts_only_runs_with_a_stored_result(self):
        self.build('code_repro_runs')
        self.insert('INSERT INTO code_repro_runs VALUES (' + ','.join('?' * 19) + ')', self.conclusion_rows())
        code, out, err = self.run_report('--days', '3')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('2026-12-05  n=4 matched=2 (50.0%) located=1 (25.0%) need_info=1 (25.0%) '
                      'not_found=0 (0.0%) other=0 (0.0%)', out)
        self.assertIn('2026-12-06  n=1 matched=0 (0.0%) located=0 (0.0%) need_info=0 (0.0%) '
                      'not_found=1 (100.0%) other=0 (0.0%)', out)
        self.assertNotIn('2026-12-01', out)

    def test_conclusions_outside_the_enum_count_as_other_and_nothing_else_of_the_result_is_printed(self):
        self.build('code_repro_runs')
        bad = [json.dumps({'conclusion': SECRET_TEXT, 'cause': SECRET_TEXT}),
               json.dumps({'conclusion': 7}),
               json.dumps({'conclusion': {'nested': SECRET_TEXT}}),
               json.dumps({'conclusion': 'MATCHED'}),
               json.dumps({'cause': SECRET_TEXT}),
               'not json ' + SECRET_TEXT,
               json.dumps({'conclusion': 'need_info', 'cause': SECRET_TEXT, 'flow': [{'path': SECRET_TEXT}]})]
        rows = [self.run_row(f'b{index}', 'ok', iso(6, 9, index), iso(6, 9, index, 5), result=value)
                for index, value in enumerate(bad)]
        self.insert('INSERT INTO code_repro_runs VALUES (' + ','.join('?' * 19) + ')', rows)
        code, out, err = self.run_report()
        self.assertEqual((code, err), (0, ''))
        self.assertIn('2026-12-06  n=7 matched=0 (0.0%) located=0 (0.0%) need_info=1 (14.3%) '
                      'not_found=0 (0.0%) other=6 (85.7%)', out)
        self.assertNotIn(SECRET_TEXT, out)
        self.assertNotIn('nested', out)

    def test_conclusion_share_is_na_without_the_result_column_and_none_without_rows(self):
        self.build('model_usage')
        with closing(sqlite3.connect(self.path)) as database:
            database.execute('CREATE TABLE code_repro_runs (run_id TEXT, outcome TEXT, finished_at TEXT)')
            database.commit()
        _, out, _ = self.run_report()
        self.assertRegex(out, r'Conclusion share[^\n]*\n  n/a\n')
        self.path.unlink()
        self.build(*SCHEMA)
        _, out, _ = self.run_report()
        self.assertRegex(out, r'Conclusion share[^\n]*\n  none\n')

    def real_schema_database(self):
        """Tables created by the Listener's own init functions, not by a copy of their SQL."""
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'listener' / 'src'))
        try:
            from tg_triage import code_repro_store, evidence_format, rules_creation_store
        except ImportError as error:
            self.skipTest(f'Listener package not importable here: {error.name}')
        finally:
            sys.path.pop(0)
        with closing(sqlite3.connect(self.path)) as database:
            rules_creation_store.init_store(database)
            code_repro_store.init_store(database)
            database.execute(SCHEMA['model_usage'])
            database.commit()
        return evidence_format, rules_creation_store

    def test_conclusion_share_reads_a_database_built_with_the_real_schema(self):
        evidence_format, rules_creation_store = self.real_schema_database()
        with closing(sqlite3.connect(self.path)) as database:
            self.assertIn('result', [row[1] for row in database.execute('PRAGMA table_info(code_repro_runs)')])

        def stored(conclusion):
            record = evidence_format.ReproResult(
                evidence_format.CONTRACT, 'be', 'Fixture scope', (), 'modules', conclusion, 'high',
                (dict(target='be', path=SECRET_TEXT, line=1, symbol='Symbol', note='Note'),),
                SECRET_TEXT, (), '', (), (), False)
            return rules_creation_store.encode_receipt(asdict(record))

        self.insert('INSERT INTO code_repro_runs VALUES (' + ','.join('?' * 19) + ')', [
            self.run_row('r1', 'ok', iso(6, 9), iso(6, 9, 0, 5), result=stored('matched')),
            self.run_row('r2', 'ok', iso(6, 10), iso(6, 10, 0, 5), result=stored('need_info')),
            self.run_row('r3', 'ok', iso(6, 11), iso(6, 11, 0, 5), result=stored('need_info')),
            self.run_row('r4', 'router_failure', iso(6, 11, 30), iso(6, 11, 31)),
        ])
        code, out, err = self.run_report()
        self.assertEqual((code, err), (0, ''))
        self.assertIn('2026-12-06  n=3 matched=1 (33.3%) located=0 (0.0%) need_info=2 (66.7%) '
                      'not_found=0 (0.0%) other=0 (0.0%)', out)
        self.assertNotIn(SECRET_TEXT, out)

    def capture_database(self):
        self.build('classification_runs', 'classification_tool_calls')
        self.insert('INSERT INTO classification_runs (run_id, created_at, phase) VALUES (?,?,?)', [
            (1, epoch(5, 10), 'code_repro'), (2, epoch(6, 9), 'code_repro'),
            (3, epoch(6, 9), 'assistant_decide'), (4, epoch(1, 9), 'code_repro')])

        def result(phase):
            return json.dumps({'phase': phase, 'error': None, 'summary': {'note': SECRET_TEXT}})

        self.insert('INSERT INTO classification_tool_calls (run_id, seq, tool, error, result_json) VALUES (?,?,?,?,?)', [
            (1, 0, 'find_modules', None, result('seed')),
            (1, 1, 'read_file', 'bad_args:missing_path', result('model')),
            (1, 2, 'read_file', 'bad_args:missing_path', result('model')),
            (1, 3, 'read_file', None, result('model')),
            (2, 0, 'list_dir', 'duplicate_call', result('model')),
            (2, 1, 'list_dir', 'Weird ' + SECRET_TEXT, 'not json ' + SECRET_TEXT),
            (2, 2, 'Bad Tool ' + SECRET_TEXT, None, result(SECRET_TEXT)),
            (3, 0, 'get_ticket', None, result('model')),
            (4, 0, 'read_file', 'bad_args', result('model'))])

    def test_tool_calls_are_counted_by_day_phase_tool_and_error_from_the_capture(self):
        self.capture_database()
        code, out, err = self.run_report('--days', '3')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('Tool calls in the Code Repro capture, by step kind (phase), tool and error (counts only)', out)
        self.assertIn('  2026-12-05  model read_file: bad_args:missing_path=2 ok=1\n', out)
        self.assertIn('  2026-12-05  seed find_modules: ok=1\n', out)
        self.assertIn('  2026-12-06  model list_dir: duplicate_call=1\n', out)
        self.assertIn('  2026-12-06  other list_dir: other=1\n', out)
        self.assertIn('  2026-12-06  other other: ok=1\n', out)
        # Another phase and a run before the window never count.
        self.assertNotIn('get_ticket', out)
        self.assertNotIn('2026-12-01', out)
        self.assertNotIn(SECRET_TEXT, out + err)

    def test_tool_call_statistics_are_na_without_the_capture_tables_and_none_without_rows(self):
        self.build('model_usage')
        _, out, _ = self.run_report()
        self.assertRegex(out, r'Tool calls in the Code Repro capture[^\n]*\n  n/a\n')
        self.path.unlink()
        self.build('classification_runs', 'classification_tool_calls')
        _, out, _ = self.run_report()
        self.assertRegex(out, r'Tool calls in the Code Repro capture[^\n]*\n  none\n')

    def test_tool_call_statistics_read_what_the_real_trace_writes(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'listener' / 'src'))
        try:
            from tg_triage import code_repro_trace
            from tg_triage.models import IncomingMessage
            from tg_triage.store import Store
        except ImportError as error:
            self.skipTest(f'Listener package not importable here: {error.name}')
        finally:
            sys.path.pop(0)
        store = Store(self.path, clock=lambda: datetime(2026, 12, 6, 10, tzinfo=timezone.utc))
        sources = type('Case', (), dict(sources=((1, IncomingMessage(-100, 7, NOW, 'Sender', 'text')),)))()
        opened = code_repro_trace.ReproTrace.open(
            store, job=dict(job_id='job-1', worker_epoch='epoch-1', kind='followup', intent_id=None), case=sources)
        self.assertTrue(opened.enabled)
        opened.tool_call('seed', 'find_modules', {'query': 'q'}, dict(ok=True, untrusted_data={'be': []}), 1.0, 1)
        opened.tool_call('model', 'read_file', {'path': '/a'},
                         dict(ok=False, error='bad_args', detail='path_leading_slash'), 2.0, 1)
        opened.tool_call('model', 'read_file', {'path': 'a'}, dict(ok=True), 3.0, 1)
        opened.close('ok')
        store.close()
        code, out, err = self.run_report()
        self.assertEqual((code, err), (0, ''))
        self.assertIn('  2026-12-06  model read_file: bad_args:path_leading_slash=1 ok=1\n', out)
        self.assertIn('  2026-12-06  seed find_modules: ok=1\n', out)

    def test_default_window_is_one_day(self):
        self.full_database()
        code, out, _ = self.run_report()
        self.assertEqual(code, 0)
        # The 2026-12-05 runs finished before 12:00 on the 5th, outside a one-day window.
        self.assertNotIn('router_failure', out)
        self.assertIn('2026-12-06  invalid_contract=1', out)

    def test_never_prints_stored_content_even_from_free_text_outcomes(self):
        self.full_database()
        code, out, err = self.run_report('--days', '30')
        self.assertEqual(code, 0)
        self.assertNotIn(SECRET_TEXT, out + err)

    def test_missing_tables_print_na_and_do_not_crash(self):
        self.build('model_usage')
        self.insert('INSERT INTO model_usage (ts, provider, model, role, outcome) VALUES (?,?,?,?,?)',
                    [(epoch(6, 9), 'app_server', 'gpt-x', 'repro', 'ok')])
        code, out, err = self.run_report()
        self.assertEqual((code, err), (0, ''))
        self.assertIn('2026-12-06  ok=1 | rate_limited=0 auth=0', out)
        for title in ('Code repro runs by outcome', 'Run duration', 'Tool calls in the Code Repro capture',
                      'Issues created', 'published Evidence'):
            self.assertRegex(out, title + r'[^\n]*\n  n/a\n')

    def test_empty_database_prints_none_not_na_for_existing_tables(self):
        self.build(*SCHEMA)
        code, out, _ = self.run_report()
        self.assertEqual(code, 0)
        self.assertNotIn('n/a', out)
        self.assertIn('  none', out)

    def test_missing_time_columns_give_na_for_timing_only(self):
        self.build('model_usage')
        with closing(sqlite3.connect(self.path)) as database:
            database.execute('CREATE TABLE code_repro_runs (run_id TEXT, outcome TEXT, finished_at TEXT)')
            database.execute('INSERT INTO code_repro_runs VALUES (?,?,?)', ('a', 'ok', iso(6, 9)))
            database.commit()
        code, out, _ = self.run_report()
        self.assertEqual(code, 0)
        self.assertIn('2026-12-06  ok=1', out)
        self.assertRegex(out, r'Run duration[^\n]*\n  n/a\n')

    def test_unreadable_database_exits_nonzero_without_creating_a_file(self):
        missing = self.directory / 'absent.sqlite3'
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = report.main(['--db', str(missing)], now=NOW)
        self.assertEqual((code, out.getvalue()), (2, ''))
        self.assertFalse(missing.exists())
        self.path.write_bytes(b'this is not a sqlite database' * 10)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(report.main(['--db', str(self.path)], now=NOW), 2)

    def test_database_is_opened_read_only(self):
        self.full_database()
        before = self.path.read_bytes()
        with closing(report.open_readonly(self.path)) as database:
            with self.assertRaises(sqlite3.OperationalError):
                database.execute("INSERT INTO model_usage (ts, provider, model, role, outcome) "
                                 "VALUES (1, 'app_server', 'm', 'repro', 'ok')")
        self.run_report('--days', '30')
        self.assertEqual(self.path.read_bytes(), before)

    def test_days_must_be_in_range(self):
        self.full_database()
        for value in ('0', '366', 'x'):
            with self.subTest(value), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    report.main(['--db', str(self.path), '--days', value], now=NOW)

    def test_percentile_uses_nearest_rank(self):
        self.assertEqual(report.percentile([1.0], 0.95), 1.0)
        self.assertEqual(report.percentile([1.0, 2.0], 0.5), 1.0)
        self.assertEqual(report.percentile([float(n) for n in range(1, 21)], 0.95), 19.0)


if __name__ == '__main__':
    unittest.main()
