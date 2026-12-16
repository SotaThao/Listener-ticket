"""Export proven Evidence into the reviewed reformat spec from a clean SQLite copy."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'listener' / 'src'))
from tg_triage.published_evidence import PublishedEvidenceError, prove_snapshot, valid_target


def export_published_evidence(offline_copy, repo, number):
    if not valid_target(repo,number):
        raise PublishedEvidenceError('Invalid issue target')
    copy = Path(offline_copy)
    if (copy.is_symlink() or not copy.is_file()
            or any(Path(str(copy) + suffix).exists() for suffix in ('-wal', '-shm', '-journal'))):
        raise PublishedEvidenceError('A clean, standalone offline SQLite copy is required')
    uri = copy.resolve().as_uri() + '?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        roots = connection.execute('SELECT * FROM followup_roots WHERE issue_number=?', (number,)).fetchall()
        matching = []
        for row in roots:
            snapshot = json.loads(row['context_state']).get('managed_snapshot')
            if isinstance(snapshot, dict) and str(snapshot.get('repo', '')).casefold() == repo.casefold():
                matching.append((row, snapshot))
        if len(matching) != 1:
            raise PublishedEvidenceError('No unique managed issue for this target')
        proof = prove_snapshot(connection, *matching[0])
        if proof is None:
            raise PublishedEvidenceError('No proven published Evidence for this target')
        return {'published_evidence': proof.to_record()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline-copy', required=True, type=Path)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--issue', required=True, type=int)
    args = parser.parse_args()
    try:
        record = export_published_evidence(args.offline_copy, args.repo, args.issue)
    except PublishedEvidenceError as error:
        parser.exit(1, f'{error}\n')
    except (AttributeError, KeyError, OSError, TypeError, ValueError, sqlite3.Error):
        parser.exit(1, 'Unable to verify the offline Evidence receipt\n')
    print(json.dumps(record, ensure_ascii=False))


if __name__ == '__main__':
    main()
