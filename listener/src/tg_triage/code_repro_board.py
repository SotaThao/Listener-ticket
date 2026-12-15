"""Durable Projects v2 side effects after the issue and notice are committed."""

from dataclasses import asdict
from datetime import timedelta
import json
import logging
from threading import Lock

from .code_repro_store import V1_READY
from .github_issues import GitHubError
from .github_projects import BoardRef, ItemState, ProjectsError, ResolvedBoard
from .rules_creation_store import encode_record, require_transaction, utc_timestamp

LOG = logging.getLogger(__name__)
_MAX_ATTEMPTS = 5
_MAX_RETRY_AFTER_S = 24 * 60 * 60
_RESERVATION_S = 300
_PENDING = "(status IN ('queued','reserved') OR (status='ambiguous' AND next_at IS NOT NULL))"


def _board_ref(snapshot):
    ref = BoardRef(**{key: snapshot[key] for key in BoardRef.__dataclass_fields__})
    if (snapshot.get('enabled') is not True or ref.owner_type not in ('user', 'organization')
            or type(ref.number) is not int or not 0 < ref.number < 2**31
            or ref.todo == ref.define or not all(
                isinstance(value, str) and value.strip() and len(value) <= 128
                for value in (ref.owner, ref.field, ref.todo, ref.define))):
        raise ValueError('invalid board snapshot')
    return ref


def enqueue_promote(connection, *, job, run, now, board):
    """Queue a possible Define-to-Todo change in the terminal-run transaction."""
    require_transaction(connection)
    if (not board.enabled or job['kind'] != 'followup' or run.outcome != 'ok'
            or not run.delta or run.status_target != 'Todo'):
        return False
    initial = connection.execute("""SELECT board_snapshot FROM code_repro_board_ops
        WHERE repo=? COLLATE NOCASE AND issue_number=? AND kind='initial'""",
        (job['repo'], job['issue_number'])).fetchmany(2)
    if len(initial) != 1:
        return False
    try:
        saved = json.loads(initial[0]['board_snapshot'])
        if saved['status_target'] != 'Define' or _board_ref(saved) != _board_ref(asdict(board)):
            return False
        snapshot = encode_record(dict(saved, status_target='Todo'))
    except (KeyError, TypeError, ValueError):
        return False
    # The persisted followup job establishes this exact destination.
    inserted = connection.execute(f"""INSERT INTO code_repro_board_ops
        (job_id,kind,repo,issue_number,stage,status,board_snapshot,created_at)
        SELECT job_id,'promote',repo,issue_number,'locate','queued',?,?
        FROM code_repro_jobs j WHERE job_id=? AND kind='followup' AND status='done' AND {V1_READY}
          AND repo=? COLLATE NOCASE AND issue_number=?
          AND EXISTS (SELECT 1 FROM code_repro_runs WHERE job_id=j.job_id
              AND run_id=? AND outcome='ok' AND delta IS NOT NULL AND status_target='Todo')
        ON CONFLICT(job_id) DO NOTHING""", (
            snapshot, utc_timestamp(now), job['job_id'], job['repo'], job['issue_number'], run.run_id,
        ))
    return inserted.rowcount == 1


def _board_data(rb, ref):
    return dict(project_id=rb.project_id, field_id=rb.field_id,
                options={name: rb.options[name] for name in (ref.define, ref.todo)})


def _board_from_row(row, ref):
    saved = json.loads(row['read_snapshot'])
    rb = ResolvedBoard(**saved['board'])
    if (rb.project_id != row['project_id'] or rb.field_id != row['field_id']
            or dict(rb.options) != _board_data(rb, ref)['options']
            or rb.options[ref.define] == rb.options[ref.todo]
            or not all(isinstance(value, str) and value for value in (
                rb.project_id, rb.field_id, row['content_id'], *rb.options.values()
            ))):
        raise ValueError('invalid resolved board snapshot')
    return rb, saved


# A queued operation is not authority to write. A runtime reservation can
# appear after enqueue. A preview/editor receipt cannot replace publication.
# Uncertain actions must still be readable even when no new writes are allowed.
_PUBLISHED = f"""EXISTS (
    SELECT 1 FROM code_repro_jobs j JOIN code_repro_runs r
      ON r.job_id=j.job_id AND r.worker_epoch=j.worker_epoch AND r.repo=j.repo
    WHERE j.job_id=op.job_id AND j.status='done' AND {V1_READY}
      AND j.repo=op.repo COLLATE NOCASE AND r.issue_number=op.issue_number
      AND ((op.kind='initial' AND j.kind='create' AND r.published_at IS NOT NULL
            AND json_extract(op.board_snapshot,'$.status_target')=
                CASE WHEN r.status_target='Todo' THEN 'Todo' ELSE 'Define' END)
        OR (op.kind='promote' AND j.kind='followup' AND j.issue_number=op.issue_number
            AND r.delta IS NOT NULL AND r.outcome='ok' AND r.status_target='Todo'
            AND (r.evidence IS NULL OR r.published_at IS NOT NULL))))"""


class BoardWorker:
    """Process one eligible board stage without holding a SQLite transaction over I/O."""

    def __init__(self, store, github, projects, settings, *, capability=None, stopped=None):
        self.store, self.github, self.projects, self.settings = store, github, projects, settings
        self._lock = Lock()
        self._capability = capability
        self._stopped = stopped if stopped is not None else lambda: False
        self.projects_capability = None

    def _active(self):
        return (self.settings.mode == 'live' and self.settings.code_repro.enabled
                and self.settings.code_repro.board.enabled)

    def _next(self):
        with self.store._lock:
            return self.store.connection.execute(f"""SELECT op.* FROM code_repro_board_ops op
                WHERE ((op.status='queued' AND ? AND {_PUBLISHED} AND (op.next_at IS NULL OR op.next_at<=?))
                    OR (op.status IN ('reserved','ambiguous') AND op.next_at<=?))
                  AND (op.kind='initial' OR NOT EXISTS (
                      SELECT 1 FROM code_repro_board_ops
                      WHERE kind='initial' AND repo=op.repo COLLATE NOCASE
                        AND issue_number=op.issue_number AND {_PENDING}))
                ORDER BY CASE WHEN op.status='queued' THEN 1 ELSE 0 END, op.created_at, op.job_id
                LIMIT 1""", (self._active(), self._now(), self._now())).fetchone()

    def _now(self, delay=0):
        return utc_timestamp(self.store.clock() + timedelta(seconds=delay))

    def _change(self, row, *, check_publication=False, **changes):
        # Stage, due time and receipt form the compare-and-set identity. All
        # assigned columns originate from this worker.
        columns = ','.join(f'{key}=?' for key in changes)
        with self.store.transaction() as connection:
            guard = (f" AND {_PUBLISHED} AND project_id IS ? AND field_id IS ? AND content_id IS ?"
                     " AND option_id IS ? AND item_id IS ?") if check_publication else ""
            ids = (row["project_id"], row["field_id"], row["content_id"], row["option_id"], row["item_id"])
            changed = connection.execute(f"""UPDATE code_repro_board_ops AS op SET {columns}
                WHERE job_id=? AND repo=? AND issue_number=? AND kind=?
                AND status=? AND stage=? AND attempts=? AND next_at IS ?
                AND reserved_at IS ? AND receipt IS ? AND read_snapshot IS ? AND board_snapshot=?{guard}""", (
                    *changes.values(), row['job_id'], row['repo'], row['issue_number'], row['kind'],
                    row['status'], row['stage'], row['attempts'],
                    row['next_at'], row['reserved_at'], row['receipt'], row['read_snapshot'], row['board_snapshot'], *(ids if check_publication else ()),
                ))
            if changed.rowcount == 1:
                return dict(row, **changes)
        return None

    def _identity(self, row):
        return {key: row[key] for key in ('project_id', 'field_id', 'option_id', 'content_id')}

    def _terminal(self, row, status, reason, *, item=None, write_ack=False):
        receipt = dict(outcome=reason, write_ack=write_ack)
        if item is not None:
            receipt['item'] = asdict(item)
        return self._change(row, **self._identity(row), status=status, next_at=None, reason_code=reason,
                            item_id=item.item_id if item is not None else row['item_id'],
                            finished_at=self._now(), receipt=encode_record(receipt))

    def _retry(self, row, reason, *, readback=False, retry_after_s=None):
        attempts = row['attempts'] + 1
        if attempts >= _MAX_ATTEMPTS or (retry_after_s or 0) > _MAX_RETRY_AFTER_S:
            if self._change(row, status='ambiguous', next_at=None, attempts=attempts,
                            reason_code=reason, finished_at=self._now()) is not None:
                LOG.warning('Projects operation needs Owner review job=%s stage=%s code=%s',
                            row['job_id'], row['stage'], reason)
            return
        base = 60 if reason == 'rate_limited' else 5
        delay = max(base * (2 ** (attempts - 1)), retry_after_s or 0)
        return self._change(row, status='ambiguous' if readback else 'queued', attempts=attempts,
                            next_at=self._now(delay), reason_code=reason,
                            reserved_at=row['reserved_at'] if readback else None)

    def _problem(self, row, error, *, readback=False):
        if isinstance(error, ProjectsError) and error.code in ('forbidden', 'not_found', 'invalid'):
            if not readback:
                return self._terminal(row, 'failed', error.code)
        retry_after = error.retry_after_s if isinstance(error, ProjectsError) else None
        reason = error.code if isinstance(error, ProjectsError) else 'issue_lookup'
        return self._retry(row, reason, readback=readback, retry_after_s=retry_after)

    def _item(self, row, item):
        if (not isinstance(item, ItemState) or item.content_id != row['content_id']
                or not item.item_id or not item.updated_at or type(item.archived) is not bool
                or (item.option_id is None) != (item.field_value_id is None)):
            raise ProjectsError('invalid', True)
        if row['item_id'] is not None and item.item_id != row['item_id']:
            raise ProjectsError('invalid', True)
        return item

    def _issue_node(self, row):
        node = self.github.issue_node(row['issue_number'])
        if not isinstance(node, str) or not node or (row['content_id'] and node != row['content_id']):
            raise ProjectsError('invalid', True)
        return node

    def _open_issue(self, row):
        current = self.github.lifecycle_snapshot(row['issue_number'])
        if (current.get('repo', '').casefold() != row['repo'].casefold()
                or current.get('number') != row['issue_number'] or current.get('state') not in ('open', 'closed')):
            raise ProjectsError('invalid', True)
        return current['state'] == 'open'

    def _queue_set(self, row, rb, ref, item, *, add_ack=None):
        if item.archived:
            return self._terminal(row, 'skipped', 'item_archived', item=item)
        if item.option_id is not None:
            if item.option_id == row['option_id']:
                return self._terminal(row, 'done', 'converged', item=item)
            return self._terminal(row, 'skipped', 'status_preserved', item=item)
        snapshot = dict(board=_board_data(rb, ref), before=asdict(item))
        if add_ack is not None:
            snapshot['add_receipt'] = dict(item_id=item.item_id, write_ack=add_ack)
        return self._change(row, **self._identity(row), stage='set', status='queued', item_id=item.item_id, attempts=0,
                            next_at=None, reserved_at=None, reason_code=None, receipt=None,
                            read_snapshot=encode_record(snapshot))

    def _initial_locate(self, row, rb, ref):
        item = self.projects.locate_item(rb, row['content_id'])
        if item is not None:
            return self._queue_set(row, rb, ref, self._item(row, item))
        return self._change(row, **self._identity(row), stage='add', attempts=0, next_at=None, reason_code=None,
                            read_snapshot=encode_record(dict(board=_board_data(rb, ref), before=None)))
    def _promotion_before(self, row, rb, ref):
        with self.store._lock:
            matches = self.store.connection.execute("""SELECT * FROM code_repro_board_ops
                WHERE kind='initial' AND repo=? COLLATE NOCASE AND issue_number=?""",
                (row['repo'], row['issue_number'])).fetchmany(2)
        if len(matches) != 1:
            return None
        initial = matches[0]
        if (initial['status'] != 'done' or initial['stage'] != 'set'
                or initial['content_id'] != row['content_id'] or initial['option_id'] != rb.options[ref.define]):
            return None
        try:
            snapshot = json.loads(initial['board_snapshot'])
            receipt = json.loads(initial['receipt'])
            original, _ = _board_from_row(initial, ref)
            if (snapshot['status_target'] != 'Define' or _board_ref(snapshot) != ref or original != rb
                    or receipt['outcome'] != 'updated' or receipt['write_ack'] is not True):
                return None
            before = self._item(initial, ItemState(**receipt['item']))
            if before.archived or before.option_id != rb.options[ref.define] or not before.field_value_id:
                return None
            return before
        except (KeyError, TypeError, ValueError, ProjectsError):
            return None

    def _resolve_board(self, ref):
        try:
            resolved = self.projects.resolve_board(ref)
        except ProjectsError as error:
            if self._capability is not None:
                self.projects_capability = self._capability.verify(ref, resolution=error)
            raise
        if self._capability is not None:
            self.projects_capability = self._capability.verify(ref, resolution=resolved)
            if self.projects_capability.write == 'scope_missing':
                raise ProjectsError('forbidden', True)
        return resolved

    def _locate(self, row, ref, target):
        current = self._resolve_board(ref)
        board = _board_data(current, ref)
        rb = ResolvedBoard(**board)
        if rb.options[ref.define] == rb.options[ref.todo]:
            raise ProjectsError('invalid', True)
        content_id = self._issue_node(row)
        ids = dict(content_id=content_id, project_id=rb.project_id, field_id=rb.field_id,
                   option_id=rb.options[target])
        row = dict(row, **ids)
        if row['kind'] == 'initial':
            return self._initial_locate(row, rb, ref)
        before = self._promotion_before(row, rb, ref)
        if before is None:
            return self._terminal(row, 'skipped', 'define_unproven')
        if not self._open_issue(row):
            return self._terminal(row, 'skipped', 'issue_closed')
        item = self._item(dict(row, item_id=before.item_id), self.projects.read_item(rb, before.item_id))
        if item != before:
            return self._terminal(row, 'skipped', 'status_changed', item=item)
        return self._change(row, **ids, stage='set', item_id=item.item_id, attempts=0, next_at=None,
                            reason_code=None, read_snapshot=encode_record(dict(board=board, before=asdict(item))))

    def _reserve(self, row, rb, ref, saved):
        if self._stopped() or not self._active():
            return
        # Re-resolve the exact original destination before proceeding. A board
        # configuration change cannot retarget an existing ledger operation.
        if _board_data(self._resolve_board(ref), ref) != saved['board']:
            return self._terminal(row, 'skipped', 'board_changed')
        self._issue_node(row)
        before = None
        if row['stage'] == 'set':
            before = self._item(row, ItemState(**saved['before']))
            if row['kind'] == 'promote':
                if self._promotion_before(row, rb, ref) != before:
                    return self._terminal(row, 'skipped', 'define_unproven')
            elif before.archived or before.option_id is not None:
                return self._terminal(row, 'failed', 'invalid_snapshot')
        elif saved['before'] is not None or row['item_id'] is not None:
            return self._terminal(row, 'failed', 'invalid_snapshot')
        if self._stopped() or not self._active():
            return
        reserved = self._change(row, status='reserved', reserved_at=self._now(),
                                next_at=self._now(_RESERVATION_S), reason_code=None, receipt=None)
        if reserved is None:
            return
        try:
            if row['stage'] == 'add':
                item = self.projects.locate_item(rb, row['content_id'])
                if item is not None:
                    return self._queue_set(reserved, rb, ref, self._item(reserved, item))
            else:
                if row['kind'] == 'promote' and not self._open_issue(reserved):
                    return self._terminal(reserved, 'skipped', 'issue_closed')
                item = self._item(reserved, self.projects.read_item(rb, row['item_id']))
                if row['kind'] == 'initial':
                    if item.archived or item.option_id is not None:
                        return self._queue_set(reserved, rb, ref, item)
                if item != before:
                    return self._terminal(reserved, 'skipped', 'status_changed', item=item)
        except (ProjectsError, GitHubError) as error:
            return self._problem(reserved, error)

        if self._stopped() or not self._active():
            return
        # A previous owner must not send if a recovery worker claimed the
        # reservation while the preflight reads were in flight.
        reserved = self._change(reserved, check_publication=True, next_at=self._now(_RESERVATION_S))
        if reserved is None or self._stopped() or not self._active():
            return
        try:
            if reserved['stage'] == 'add':
                item_id = self.projects.add_item(rb, reserved['content_id'])
                if not isinstance(item_id, str) or not item_id:
                    raise ProjectsError('ambiguous', False)
            else:
                self.projects.set_status(rb, reserved['item_id'], reserved['option_id'])
                item_id = reserved['item_id']
        except ProjectsError as error:
            if error.proven_not_written:
                return self._problem(reserved, error)
            return self._readback(reserved, rb, ref, error=error)

        acknowledged = self._change(reserved, item_id=item_id,
                                    receipt=encode_record(dict(outcome='accepted', write_ack=True,
                                                               item_id=item_id, stage=reserved['stage'])))
        if acknowledged is not None:
            return self._readback(acknowledged, rb, ref)

    def _readback(self, row, rb, ref, *, error=None):
        try:
            receipt = json.loads(row['receipt']) if row['receipt'] is not None else {}
            ack = (receipt.get('outcome') == 'accepted' and receipt.get('write_ack') is True
                   and receipt.get('item_id') == row['item_id'] and receipt.get('stage') == row['stage'])
            if row['stage'] == 'add':
                item = (self.projects.read_item(rb, row['item_id']) if row['item_id'] is not None
                        else self.projects.locate_item(rb, row['content_id']))
                if item is not None:
                    return self._queue_set(row, rb, ref, self._item(row, item), add_ack=ack)
                return self._retry(row, 'add_unconfirmed', readback=True,
                                   retry_after_s=error.retry_after_s if error is not None else None)
            item = self._item(row, self.projects.read_item(rb, row['item_id']))
            if not item.archived and item.option_id == row['option_id']:
                return self._terminal(row, 'done', 'updated' if ack else 'converged', item=item, write_ack=ack)
            if ack:
                return self._terminal(row, 'failed', 'status_overwritten', item=item, write_ack=True)
            return self._retry(row, 'set_unconfirmed', readback=True,
                               retry_after_s=error.retry_after_s if error is not None else None)
        except ProjectsError as error:
            return self._problem(row, error, readback=True)
        except (AttributeError, TypeError, ValueError):
            return self._retry(row, 'invalid_snapshot', readback=True)

    def _process(self, row):
        readback = row['status'] != 'queued'
        try:
            if self.github.repo.casefold() != row['repo'].casefold():
                if readback:
                    return self._retry(row, 'repo_changed', readback=True)
                return self._terminal(row, 'skipped', 'repo_changed')
            snapshot = json.loads(row['board_snapshot'])
            ref = _board_ref(snapshot)
            target = {'Todo': ref.todo, 'Define': ref.define}[snapshot['status_target']]
            if row['kind'] == 'promote' and (target != ref.todo or row['stage'] == 'add'):
                raise ValueError('invalid promotion target')
            if row['stage'] == 'locate' and not readback:
                return self._locate(row, ref, target)
            rb, saved = _board_from_row(row, ref)
            if row['option_id'] != rb.options[target] or row['stage'] not in ('add', 'set'):
                raise ValueError('invalid stage target')
            if readback:
                # Claim this readback lease without ever re-entering the write
                # path. After a process crash the same lease becomes due again.
                claimed = self._change(row, next_at=self._now(_RESERVATION_S))
                if claimed is not None:
                    return self._readback(claimed, rb, ref)
            else:
                return self._reserve(row, rb, ref, saved)
        except (ProjectsError, GitHubError) as error:
            return self._problem(row, error, readback=readback)
        except (KeyError, TypeError, ValueError):
            if readback:
                return self._retry(row, 'invalid_snapshot', readback=True)
            return self._terminal(row, 'failed', 'invalid_snapshot')

    def tick(self):
        """Return whether this tick serviced an operation; failures stay on the ledger."""
        with self._lock:
            if self._stopped():
                return False
            row = self._next()
            if row is None:
                return False
            self._process(row)
            return True
