"""Publish a verified evidence update at most once per followup job."""

from datetime import timedelta
import hashlib
import json
import logging

from . import evidence_format
from .code_repro_store import V1_READY
from .attachments import creation_source_evidence_allowed
from .github_issues import GitHubError, GitHubNotSent
from .rules_creation_store import utc_timestamp


LOG = logging.getLogger(__name__)
_READBACK_DELAY = timedelta(minutes=1)
_MAX_PAGES = 4


def _digest(body):
    return hashlib.sha256(body.encode('utf-8')).hexdigest()


def _has_marker(body, marker):
    return isinstance(body, str) and marker in body.splitlines()


def _matches(comment, row):
    body = comment.get('body')
    author = comment.get('author')
    number = comment.get('id')
    marker = row['marker']
    return (type(number) is int and number > 0 and isinstance(author, str)
            and author.casefold() == row['author'].casefold() and _has_marker(body, marker)
            and body.endswith('\n' + marker) and body.count(marker) == 1
            and _digest(body) == row['body_sha'])


class CommentWorker:
    def __init__(self, store, github, config, *, stopped=None):
        self.store, self.github, self.config = store, github, config
        self.stopped = stopped or (lambda: False)

    def tick(self):
        """Do one bounded unit of work without using the intake transaction or queue."""
        if (self.stopped() or self.config.mode != 'live'
                or self.github.repo.casefold() != self.config.gh_repo.casefold()):
            return False
        with self.store._lock:
            db = self.store.connection
            pending = db.execute("""SELECT * FROM code_repro_comment_ops WHERE repo=? COLLATE NOCASE
                AND (status='reserved' OR (status='ambiguous' AND (finished_at IS NULL OR finished_at<=?)))
                ORDER BY reserved_at,job_id LIMIT 1""",
                (self.github.repo, utc_timestamp(self.store.clock() - _READBACK_DELAY))).fetchone()
        if pending is not None:
            self._reconcile(pending)
            return True
        if not self.config.code_repro.enabled:
            return False
        row = self._next_publication()
        if row is None:
            return False
        self._publish(row)
        return True

    def _next_publication(self):
        with self.store._lock:
            return self.store.connection.execute(f"""SELECT r.*,b.status AS board_status,b.receipt AS board_receipt
                FROM code_repro_runs r JOIN code_repro_jobs j ON j.job_id=r.job_id AND j.worker_epoch=r.worker_epoch
                LEFT JOIN code_repro_board_ops b ON b.job_id=j.job_id AND b.kind='promote'
                  AND b.repo=j.repo COLLATE NOCASE AND b.issue_number=j.issue_number
                WHERE j.kind='followup' AND j.status='done' AND {V1_READY}
                  AND r.repo=j.repo COLLATE NOCASE
                  AND r.issue_number=j.issue_number AND j.repo=? COLLATE NOCASE AND r.outcome='ok'
                  AND r.delta IS NOT NULL AND r.evidence IS NOT NULL AND r.published_at IS NULL
                  AND NOT EXISTS (SELECT 1 FROM code_repro_comment_ops c WHERE c.job_id=j.job_id)
                  AND (?=0 OR b.job_id IS NULL OR (b.status NOT IN ('queued','reserved')
                       AND (b.status!='ambiguous' OR b.next_at IS NULL)))
                ORDER BY j.created_at,j.job_id LIMIT 1""",
                (self.github.repo, int(self.config.code_repro.board.enabled))).fetchone()

    def _body(self, row, marker):
        block = row['evidence']
        if (not _has_marker(block, marker) or not block.endswith('\n' + marker)
                or block.count(marker) != 1 or _digest(block) != row['evidence_sha']):
            raise ValueError('invalid_evidence')
        pins = json.loads(row['pins'] or '{}')
        proof = pins.get('_knowledge', {})
        provenance = evidence_format.knowledge_provenance(proof.get('sha'), proof.get('mode'))
        if evidence_format.evidence_contains_secret(block, job_id=row['job_id'], stored_pins=pins,
                                                    provenance=provenance):
            raise ValueError('unsafe_evidence')
        receipt = json.loads(row['board_receipt']) if row['board_status'] == 'done' and row['board_receipt'] else {}
        promoted = receipt.get('outcome') == 'updated' and receipt.get('write_ack') is True
        result, delta = json.loads(row['result'] or 'null'), json.loads(row['delta'])
        summary = dict(job_id=row['job_id'], knowledge=proof)
        if promoted:
            body = evidence_format.render_update_summary(result, delta, promoted=True, **summary)
            if self._fits(body):
                return body
        body = evidence_format.render_update_summary(result, delta, **summary)
        if not self._fits(body):
            raise ValueError('evidence_too_large')
        return body

    def _fits(self, body):
        return (len(body) <= evidence_format.BODY_MAX_CHARS
                and len(body.encode('utf-8')) <= self.config.code_repro.evidence_max_bytes)

    def _put(self, row, *, author, marker, body_sha, status):
        now = utc_timestamp(self.store.clock())
        with self.store.transaction() as db:
            inserted = db.execute("""INSERT INTO code_repro_comment_ops
                (job_id,repo,issue_number,author,marker,body_sha,status,reserved_at,finished_at)
                SELECT r.job_id,r.repo,r.issue_number,?,?,?,?,?,? FROM code_repro_runs r
                WHERE r.run_id=? AND r.job_id=? AND r.repo=? COLLATE NOCASE AND r.issue_number=?
                  AND r.outcome='ok' AND r.delta IS NOT NULL AND r.published_at IS NULL AND r.evidence_sha=?
                  AND r.result IS ? AND r.pins IS ? AND r.delta IS ?
                ON CONFLICT(job_id) DO NOTHING""",
                (author, marker, body_sha, status, now, now if status == 'failed' else None,
                 row['run_id'], row['job_id'], row['repo'], row['issue_number'], row['evidence_sha'],
                 row['result'], row['pins'], row['delta']))
            if inserted.rowcount != 1:
                return None
            return db.execute('SELECT * FROM code_repro_comment_ops WHERE job_id=?', (row['job_id'],)).fetchone()

    def _publish(self, row):
        try:
            marker = evidence_format.update_marker(row['job_id'])
        except ValueError:
            self._put(row, author='', marker='', body_sha=row['evidence_sha'], status='failed')
            LOG.warning('Repro evidence update has an invalid job marker')
            return
        try:
            body = self._body(row, marker)
            if not creation_source_evidence_allowed(row['repo']):
                raise ValueError('unapproved_destination')
            author = self.github.authenticated_comment_author()
            if self.github.private_creation_destination_verified() is not True:
                raise ValueError('unverified_destination')
        except (GitHubError, OSError, ValueError, TypeError, AttributeError, KeyError):
            if not self.stopped():
                self._put(row, author='', marker=marker, body_sha=row['evidence_sha'], status='failed')
                LOG.warning('Repro evidence update refused before write')
            return
        if self.stopped():
            return
        op = self._put(row, author=author, marker=marker, body_sha=_digest(body), status='reserved')
        if op is None or self.stopped():
            return
        try:
            comment_id = self.github.add_comment(row['issue_number'], body, evidence=True)
        except GitHubNotSent:
            self._finish(op, 'failed')
            return
        except (GitHubError, OSError, ValueError):
            self._finish(op, 'ambiguous')
            return
        try:
            match = self.github.get_comment(comment_id)
            from .main_project import destination
            expected = f"https://api.github.com/repos/{destination(self.config)}/issues/{row['issue_number']}"
            if match.get('issue_url', '').casefold() != expected.casefold():
                raise ValueError('wrong_issue')
            user = match.get('user')
            proof = dict(id=match.get('id'), body=match.get('body'),
                         author=user.get('login') if isinstance(user, dict) else None)
            if proof['id'] != comment_id or not _matches(proof, op):
                raise ValueError('wrong_comment')
        except (GitHubError, OSError, ValueError, TypeError, AttributeError):
            self._finish(op, 'ambiguous')
            return
        self._finish(op, 'done', comment_id)

    def _reconcile(self, row):
        try:
            comments = self.github.list_comments(row['issue_number'], max_pages=_MAX_PAGES)
            matches = [comment for comment in comments if _has_marker(comment.get('body'), row['marker'])]
            if len(matches) == 1 and _matches(matches[0], row):
                self._finish(row, 'done', matches[0]['id'])
                return
        except (GitHubError, OSError, ValueError, TypeError, AttributeError):
            pass
        self._finish(row, 'ambiguous')

    def _finish(self, row, status, comment_id=None):
        now = utc_timestamp(self.store.clock())
        with self.store.transaction() as db:
            changed = db.execute("""UPDATE code_repro_comment_ops SET status=?,comment_id=?,finished_at=?
                WHERE job_id=? AND repo=? COLLATE NOCASE AND issue_number=? AND author=? AND marker=? AND body_sha=?
                  AND status=? AND finished_at IS ?""",
                (status, comment_id, now, row['job_id'], row['repo'], row['issue_number'], row['author'],
                 row['marker'], row['body_sha'], row['status'], row['finished_at']))
            if changed.rowcount == 1 and status == 'done':
                run = db.execute("""UPDATE code_repro_runs SET published_at=? WHERE job_id=? AND repo=? COLLATE NOCASE
                    AND issue_number=? AND outcome='ok' AND delta IS NOT NULL AND published_at IS NULL""",
                    (now, row['job_id'], row['repo'], row['issue_number']))
                if run.rowcount != 1:
                    raise RuntimeError('Repro evidence publication lost its durable run')
        if row['status'] != status:
            LOG.info('Repro evidence publication result=%s', status)
