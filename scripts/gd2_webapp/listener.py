"""Listener half of the sealed five-scenario Webapp rehearsal."""
from contextlib import closing
import copy
import hashlib
import json
import os
from pathlib import Path
import socket
import sys

KEYS = ("T01-01", "T01-02", "T02-01", "T02-02", "T04-01")


def require(ok):
    if not ok:
        raise ValueError("invalid Webapp Listener state")


def published(db):
    return tuple(tuple(row) for row in db.execute("""
        SELECT job_id, run_id, issue_number, published_at, evidence_sha FROM code_repro_runs
        WHERE published_at IS NOT NULL ORDER BY job_id
    """))


def run(phase, root, state, path):
    from tg_triage import code_repro_store as jobs, runtime_evidence as ev, runtime_handoff as v2
    from tg_triage.gd2_transport import NAMES, OperationUncertain
    from tg_triage.gd2_webapp import PROTOCOL, WebappGateway
    from tg_triage.store import Store

    inputs = json.loads((root / "cases.json").read_bytes())
    require(set(inputs) == set(KEYS))
    gateway = WebappGateway(path)
    verified = []
    denied = 0
    if phase == "interrupt":
        for key in KEYS:
            target = state / (key + ".db")
            with target.open("xb") as stream:
                stream.write((root / target.name).read_bytes())
    for i, key in enumerate(KEYS):
        b = inputs[key]["binding"]
        job = b["job_id"]
        ident = dict(job_id=job, runtime_id=b["runtime_id"])
        with closing(Store(state / (key + ".db"), recover_pending=False)) as st:
            db = st.connection
            history = published(db)
            target = db.execute("SELECT repo,intent_id,issue_number FROM code_repro_jobs "
                                "WHERE job_id=?", (job,)).fetchone()
            append = target[2] is not None
            if append:
                require([p[0] for p in history] == ["creation", "previous"])
                require(all(p[2] == target[2] for p in history))
            else:
                require(not history)
            row = ev._row(db, job)
            require(row and ev._binding(row) == b and ev.blockers(db) == [])
            require(row["stage"] == ("staged" if i == 0 and phase == "resume" else "queued"))
            require(ev.trial_result(st, **ident) is None and not ev.is_verified(db, job))
            require(not db.execute("SELECT 1 FROM code_repro_jobs j WHERE j.job_id=? AND " +
                                   jobs.V1_READY, (job,)).fetchone())
            for name in NAMES:
                try:
                    ev.get_screenshot(st, name=name, read=lambda *_: sys.exit(70), **ident)
                except ValueError:
                    pass
                else:
                    raise ValueError("premature image")
            if phase == "interrupt":
                for field in ("worker_epoch", "source_sha", "actor", "version", "flow_sha"):
                    forged = copy.deepcopy(b)
                    target = forged if field in forged else forged["scenario"]
                    target[field] = "other"
                    reply = gateway._rpc(dict(protocol=PROTOCOL, op="capture", binding=forged, name=None))
                    require(reply == {"error": "DENIED"})
                    denied += 1
                try:
                    ev.step(st, gateway, rehearsal=True)
                except OperationUncertain:
                    pass
                else:
                    raise ValueError("missing simulated disconnection")
                row = ev._row(db, job)
                require(row["stage"] == "staged" and row["busy"] and row["tries"] == 1)
                require(row["manifest"] and row["ingest_id"] is None and row["verify_id"] is None)
                require(ev.trial_result(st, **ident) is None and not ev.step(st, gateway, rehearsal=True))
                return dict(denied=denied, verified=0, stage="staged", deadline=row["deadline"], busy=1)
            if i == 0:
                deadline = row["deadline"]
                require(not ev.step(st, gateway, rehearsal=True))
                require(ev.recover_interrupted(st, stopped=gateway.stopped))
                require(ev._row(db, job)["deadline"] == deadline)
            require(ev.step(st, gateway, rehearsal=True))
            row = ev._row(db, job)
            require(row["stage"] == "verified" and ev.is_verified(db, job) and not row["busy"])
            require(row["tries"] == (2 if i == 0 else 1))
            prior = inputs[KEYS[i-1]]["binding"]
            require(ev.trial_result(st, job_id=job, runtime_id=prior["runtime_id"]) is None)
            result = ev.trial_result(st, **ident)
            expected = {"expected": "NOT_OBSERVED", "stale": "OBSERVED"}[inputs[key]["reference"]]
            require(result["scenario"] == b["scenario"] and result["verdict"] == expected)
            require(result["publication"] is False and row["hold"] == "UNKNOWN")
            if i == 0:
                for operation, bad, name in (
                        ("capture", b, None), ("ingest", b, None),
                        ("read", dict(b, capture_id=prior["capture_id"]), NAMES[0])):
                    reply = gateway._rpc(dict(protocol=PROTOCOL, op=operation, binding=bad, name=name))
                    require(reply == {"error": "DENIED"})
                    denied += 1
            request = v2.Key(job, b["run_id"], b["runtime_id"], b["worker_epoch"], *target)
            preview = v2.preview(st, request, read=gateway.read)
            require(preview and not preview.publication and preview.schema == "code_repro/v2")
            require(preview.operation == ("APPEND" if append else "CREATE"))
            require(preview.decision.verdict == expected and not preview.code_changed)
            require(not append or preview.evidence_sha is None)
            require(preview.decision.template == key and preview.decision.actor == b["scenario"]["actor"])
            require(tuple(image.name for image in preview.images) == NAMES)
            hashes = {}
            for image in preview.images:
                require(image.data.startswith(b"\x89PNG\r\n\x1a\n"))
                require(hashlib.sha256(image.data).hexdigest() == image.sha256)
                hashes[image.name] = image.sha256
            require(not ev.step(st, gateway, rehearsal=True) and not ev.blockers(db))
            require(not db.execute("SELECT 1 FROM code_repro_jobs j WHERE j.job_id=? AND " +
                                   jobs.V1_READY, (job,)).fetchone())
            require(published(db) == history)
            require(not db.execute("SELECT 1 FROM code_repro_comment_ops WHERE job_id=?", (job,)).fetchone())
            require(not db.execute("SELECT 1 FROM code_repro_board_ops WHERE job_id=?", (job,)).fetchone())
            require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
            verified.append(dict(key=key, role=b["scenario"]["actor"], tries=row["tries"], hashes=hashes,
                                 verdict=result["verdict"], sample=result["sample_id"], hold=row["hold"],
                                 schema=preview.schema, checkpoint=preview.checkpoint, operation=preview.operation,
                                 code_changed=preview.code_changed))
    return dict(denied=denied, verified=len(verified), results=verified, publication=False)


def main():
    from actor_guard import guard
    guard(994)
    require(os.getuid() == 994 and os.getpid() == 1 and len(sys.argv) == 2)
    require(sys.argv[1] in ("interrupt", "resume") and [x for _, x in socket.if_nameindex()] == ["lo"])
    require(Path("/ipc/evidence.sock").is_socket())
    require(not any(Path(p).exists() for p in ("/data/agentfleet", "/web/cases.json", "/case/node",
                                               "/etc/agentfleet", "/home/startechai", "/pkg/store.py")))
    sys.path[:0] = ["/listener/src", "/pkgs"]
    phase = sys.argv[1]
    result = run(phase, Path("/qa"), Path("/state"), "/ipc/evidence.sock")
    print(json.dumps(dict(result, phase=phase, uid=os.getuid(), pid=os.getpid())))


if __name__ == "__main__":
    main()
