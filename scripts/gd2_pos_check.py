"""Listener side of the pinned gw-01 POS rehearsal. Package as qa/listener.py.

Run only in gd2_rehearse's private systemd root. The two tickets, their pinned
source IDs and epochs are synthetic. The browser, store and IPC are real.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import sys


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def sandbox():
    require(os.getuid() == 994 and os.getpid() == 1, "listener identity")
    require([n for _, n in socket.if_nameindex()] == ["lo"], "private network")
    require(sys.argv in (["/qa/listener.py", "interrupt"], ["/qa/listener.py", "resume"]),
            "phase or path")
    require(Path("/ipc/evidence.sock").is_socket(), "no rehearsal supervisor")
    require(not any(Path(p).exists() for p in (
        "/data/agentfleet", "/var/lib/agentfleet", "/etc/agentfleet", "/run/agentfleet",
        "/pkg/store.py", "/home/startechai")), "unrestricted mount")


def queue(st, jobs, ev, ref, key, number):
    pin = dict(target="fe_webapp", ref=ref, sha40="b"*40, stale=False)
    run = jobs.TerminalRun("v1-" + key, "ok", pins={"fe_webapp": pin},
                           result={"platform": "webapp"}, evidence="Offline POS fixture")
    with st.transaction() as db:
        jobs.enqueue_followup(db, job_id=key, repo="fixture/triage", issue_number=number,
                              append_chat_id=-100, append_message_id=number,
                              source_refs=[(-100, number)], now=st.clock())
        epoch = "worker-" + key
        claimed = jobs.claim_next_job(db, worker_epoch=epoch, now=st.clock())
        require(claimed["job_id"] == key, "unexpected queue order")
        require(jobs.finish_job(db, key, epoch, run, now=st.clock(),
                                evidence_plan=ev.Plan("rehearse", "pos-services-catalog")), "handoff")


def denied(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError("unexpected authorization")


def check(st, phase):
    from tg_triage import runtime_evidence as ev, code_repro_store as jobs
    from tg_triage.code_tools import ALLOWED_REFS
    from tg_triage.gd2_transport import Gateway, NAMES, OperationUncertain

    db = st.connection
    a, b = "pos-1", "pos-2"
    checkpoints = []

    def row(key):
        return db.execute("SELECT * FROM code_repro_runtime WHERE job_id=?", (key,)).fetchone()

    def hidden(key):
        r = row(key)
        identity = dict(job_id=key, runtime_id=r["runtime_id"])
        require(not ev.is_verified(db, key) and r["pos_result"] is None
                and ev.pos_result(st, **identity) is None, "premature conclusion")

        def forbidden(*_):
            raise AssertionError("premature image read")
        for name in NAMES:
            denied(ev.get_screenshot, st, **identity, name=name, read=forbidden)

    def pending():
        r = row(a)
        require((r["stage"], r["busy"], r["tries"], r["pos_observation"]) ==
                ("staged", 1, 1, "d2.gel"), "pending observation")
        require(r["ingest_id"] is None and r["verify_id"] is None
                and row(b)["stage"] == "queued", "lost reply state")
        hidden(a)
        hidden(b)
        require(not db.execute("SELECT 1 FROM code_repro_jobs j WHERE " + jobs.V1_READY).fetchone(),
                "publication while held")
        return dict(capture=r["capture_id"], runtime=r["runtime_id"], result_visible=False,
                    screenshots_visible=False, tag=r["pos_observation"], busy=r["busy"],
                    manifest_sha=hashlib.sha256(r["manifest"].encode()).hexdigest())

    class ObservedGateway(Gateway):
        """Observe the durable state immediately before the real verify request."""

        def __call__(self, op, binding):
            require(not db.in_transaction, "database locked during IPC")
            if op == "verify":
                key = binding["job_id"]
                r = row(key)
                require(r["stage"] == "stored" and r["busy"] == 1 and r["ingest_id"]
                        and r["verify_id"] is None and r["pos_observation"] == "d2.gel",
                        "storage checkpoint")
                hidden(key)
                checkpoints.append(key)
            return super().__call__(op, binding)

    gateway = ObservedGateway(Path("/ipc/evidence.sock"))

    def check_done(key):
        r = row(key)
        require(ev.is_verified(db, key) and not r["busy"] and r["hold"] == "UNKNOWN"
                and r["pos_observation"] == "d2.gel" and r["worker_epoch"] == "worker-" + key,
                "invalid terminal binding")
        result = dict(observation="GEL_ONLY", verdict="NOT_REPRODUCED", reason="GEL_ONLY", step=13)
        identity = dict(job_id=key, runtime_id=r["runtime_id"])
        expected = dict(**identity, run_id="v1-" + key, mode="rehearse", **result, publication=False)
        actual = ev.pos_result(st, **identity)
        require(json.loads(r["pos_result"]) == result and actual == expected
                and actual["publication"] is False, "unexpected POS decision")
        files = json.loads(r["manifest"])
        require(set(files) == set(NAMES), "pair")
        hashes = {}
        for name in NAMES:
            data = ev.get_screenshot(st, **identity, name=name, read=gateway.read)
            sha = hashlib.sha256(data).hexdigest()
            require(data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) == files[name]["size"]
                    and sha == files[name]["sha256"], "image integrity")
            hashes[name] = dict(size=len(data), sha256=sha)
        return dict(**actual, capture_id=r["capture_id"], ingest_id=r["ingest_id"],
                    verify_id=r["verify_id"], files=hashes)

    if phase == "interrupt":
        for number, key in enumerate((a, b), 101):
            queue(st, jobs, ev, ALLOWED_REFS["fe_webapp"], key, number)
        require(row(a)["queued_at"] < row(b)["queued_at"], "queue ordering")
        try:
            ev.step(st, gateway)
        except OperationUncertain:
            proof = pending()
            require(not ev.step(st, gateway), "early retry")
            binding = ev._binding(row(a))
            denied(gateway.stopped, "ingest", binding, 1)
            denied(gateway, "ingest", binding)
            require(proof == pending(), "pending state changed")
            return dict(held=True, second="queued", denied=2, pending=proof)
        raise AssertionError("missing interruption")

    proof = pending()
    require(not ev.step(st, gateway), "claim before stop proof")
    denied(gateway, "ingest", ev._binding(row(a)))
    require(ev.recover_interrupted(st, stopped=gateway.stopped), "stop proof")
    require(ev.step(st, gateway) and ev.is_verified(db, a), "first verification")
    require(ev.step(st, gateway) and ev.is_verified(db, b), "second verification")
    require(not ev.step(st, gateway) and checkpoints == [a, b], "operation order")
    x, y = row(a), row(b)
    require(x["manifest"] == y["manifest"] and (x["tries"], y["tries"]) == (2, 1), "replay")
    for field in ("capture_id", "runtime_id", "ingest_id", "verify_id"):
        require(x[field] != y[field], "shared identity")
    require(ev.pos_result(st, job_id=a, runtime_id=y["runtime_id"]) is None, "cross-ticket result")
    binding = ev._binding(x)
    denied(gateway, "capture", binding)
    # This deliberately mismatched post-verification probe must reach the
    # real client and supervisor. Only normal worker calls have a stored checkpoint.
    denied(Gateway.__call__, gateway, "verify", dict(binding, job_id=b))
    denied(gateway.read, dict(binding, capture_id=y["capture_id"]), NAMES[0])
    denied(gateway.read, binding, "../other.png")
    denied(gateway, "capture", dict(binding, mode="live"))
    decisions = [check_done(key) for key in (a, b)]
    require(not ev.blockers(db) and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
            "SQLite integrity")
    require(not db.execute("SELECT 1 FROM code_repro_jobs j WHERE " + jobs.V1_READY).fetchone(),
            "unintended publication")
    raw = Path("/state/queue.sqlite").read_bytes()
    require(b"\x89PNG\r\n\x1a\n" not in raw and b"iVBORw0KGgo" not in raw, "embedded PNG")
    return dict(verified=2, denied=6, reads=4, tries=[x["tries"], y["tries"]], sqlite="ok",
                v1_ready=False, pending=proof, hidden_at_verify=checkpoints, decisions=decisions)


def main():
    sandbox()
    sys.path[:0] = ["/listener/src", "/pkgs"]
    from tg_triage.store import Store
    phase = sys.argv[1]
    st = Store(Path("/state/queue.sqlite"), recover_pending=False)
    try:
        report = check(st, phase)
        print(json.dumps(dict(report, phase=phase, uid=os.getuid(), pid=os.getpid()),
                         separators=(",", ":")), flush=True)
    finally:
        st.close()


if __name__ == "__main__":
    main()
