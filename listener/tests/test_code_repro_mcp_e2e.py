"""Telegram fixture -> real local Knowledge MCP and Git -> fake ticket end to end."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tg_triage import evidence_format, telegram_io
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS, GitTarget
from tg_triage.pipeline import Pipeline
from tg_triage.repro_rpc import ReproRpcArbiter
from tg_triage.router_transport import RouterReply, ToolCall
from tg_triage.store import Store
from tests.helpers import NOW, config
from tests import test_rules_bootstrap
from tests.test_telegram_io import event


FILE = "src/receipt/Receipt.cs"
MODULE = "receipt-fixture"
OPS_CHAT_ID = -1009876543210
SYNTHETIC_SECRET = "ghp_" + "X" * 36
_MODULE_FIELDS = dict(id=MODULE, name_vi="Phiếu in POS", keywords=["phiếu in"])


def _git(directory, *arguments):
    command = ["git", "-C", str(directory), "-c", "user.name=Knowledge Fixture",
               "-c", "user.email=fixture@example.invalid", "-c", "core.hooksPath=/dev/null", *arguments]
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    process = subprocess.run(command, env=env, capture_output=True, timeout=15)
    if process.returncode:
        raise AssertionError(f"Git fixture {arguments[0]} failed: {process.stderr.decode('utf-8', errors='replace')}")
    return process.stdout.decode("utf-8").strip()


def _write(root, name, value):
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(value, encoding="utf-8")


def _commit(directory):
    _git(directory, "add", "--all")
    _git(directory, "commit", "--no-gpg-sign", "-qm", "Local synthetic fixtures")
    return _git(directory, "rev-parse", "HEAD")


def _target(name, sha, row):
    value = dict(repo=GITHUB_REPOS[name], branch=ALLOWED_REFS[name].rsplit("/", 1)[-1],
                 commit=sha, modules=[row])
    if name != "be":
        value["platform"] = name.removeprefix("fe_")
    return value


class ReadyProvider:
    settings = SimpleNamespace(model="fixture")
    supports_vision = False
    think = False

    def _ask(self, body, parse, attempts):
        facts = {key: dict(value=value, source_ids=[42])
                 for key, value in (("intent", "bug"), ("object", "POS"), ("observed", "kẹt giấy"))}
        return parse(json.dumps(dict(groups=[dict(message_ids=[42], facts=facts)])))


@unittest.skipUnless(os.getenv("TEST_KNOWLEDGE_MCP_SOURCE"), "TEST_KNOWLEDGE_MCP_SOURCE is unset")
@unittest.skipUnless(shutil.which("git"), "git is unavailable")
class CodeReproMcpE2ETests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        source = Path(os.environ["TEST_KNOWLEDGE_MCP_SOURCE"]).resolve(strict=True)
        self.mcp = source if (source / "knowledge_mcp").is_dir() else source / "tools" / "knowledge-mcp"
        self.assertTrue((self.mcp / "knowledge_mcp" / "server.py").is_file())
        self.code, self.authority, self.reference = (self.root / name for name in ("code", "authority", "reference"))
        for path in (self.code, self.authority, self.reference):
            path.mkdir()
            _git(path, "init", "-q", "-b", "main")
        _write(self.code, FILE, "public class Receipt {\n    public int CopyTotal(int total) => total;\n}\n")
        _write(self.code, "src/unrelated/Other.cs", "public class Other {}\n")
        self.code_sha = _commit(self.code)
        _git(self.code, "update-ref", ALLOWED_REFS["be"], self.code_sha)

        router = dict(schema=1, always=[dict(kind="rule", id="fixture-rule")],
                      roles={"repro": dict(desc="Read only scoped receipt logic.")},
                      routes=[dict(id="code-repro", keywords=["code repro"], roles=["repro"], must_read=[])],
                      warnings={}, report_formats={})
        _write(self.authority, "harness/ROUTER.json", json.dumps(router))
        _write(self.authority, "harness/ROLES.json", '{"roles": {}}')
        _write(self.authority, "harness/rules/fixture-rule.mdc", "# Scoped receipt logic\nFixture guidance seal.\n")
        _write(self.authority, "fixture-skill/SKILL.md", "# Plain fixture skill\n")
        self.knowledge_sha = _commit(self.authority)

        be = dict(_MODULE_FIELDS, be_paths=["src/receipt"], api_routes=["GET /receipts"],
                  fe_modules=dict(webapp=[MODULE], app=[MODULE]))
        fe = dict(_MODULE_FIELDS, platforms=["app", "webapp"], fe_paths=["src/receipt"], routes=["/receipts"],
                  api_endpoints=["GET /receipts"], be_modules=[dict(be=MODULE, endpoints=1)])
        catalog = dict(version=2, be=_target("be", self.code_sha, be),
                       fe={"webapp": _target("fe_webapp", self.code_sha, fe),
                           "app": _target("fe_app", self.code_sha, fe)})
        _write(self.reference, "modules.json", json.dumps(catalog, ensure_ascii=False))
        self.reference_sha = _commit(self.reference)
        self.state = self.root / "knowledge-state"
        self.conf = self.root / "knowledge.toml"
        state, authority, reference = [json.dumps(path.as_posix())
                                       for path in (self.state, self.authority, self.reference)]
        self.conf.write_text(
            f'schema=1\n[machine]\nmode="workstation"\nstate_dir={state}\n'
            f'[knowledge]\nlocal_clone={authority}\n'
            f'[[repos]]\nid="listener-ticket"\nclone={reference}\nref="main"\n'
            'sources=[{id="nexora-modules",kind="module",glob="modules.json"}]\n'
            '[[smoke_routes]]\ntask="code repro"\nrole="repro"\n',
            encoding="utf-8",
        )
        built = subprocess.run(
            [sys.executable, "-B", "-m", "knowledge_mcp.cli", "--config", str(self.conf), "build",
             "--sha", self.knowledge_sha],
            cwd=self.mcp, env=dict(os.environ, PYTHONPATH=str(self.mcp)), capture_output=True, timeout=25,
        )
        self.assertEqual(built.returncode, 0, built.stderr.decode("utf-8", errors="replace"))
        (self.state / "access").mkdir(exist_ok=True)

    @staticmethod
    def _calls(*plans):
        return RouterReply(None, tuple(ToolCall(str(index), name, json.dumps(args))
                                       for index, (name, args) in enumerate(plans, 1)),
                           "tool_calls", 0, 0, None, 0, None, 1)

    def _fake_router(self, _base, _key, _model, messages, **_options):
        sequence = len(self.model_packets)
        self.model_packets.append(messages)
        if sequence == 0:
            return self._calls(("get_messages", {"ids": [1]}),
                               ("get_module", dict(target="be", id=MODULE)))
        if sequence == 1:
            return self._calls(("read_file", {"target": "be", "path": FILE, "scope": "modules",
                                               "from": 2, "to": 2}))
        result = dict(contract="code_repro/v1", platform="be", platform_reason="Receipt processor",
                      modules=[dict(target="be", id=MODULE, reason="Receipt printing")],
                      searched_scope="modules", conclusion="matched", confidence="high",
                      flow=[dict(target="be", path=FILE, line=2, symbol="CopyTotal", note="Receipt total")],
                      cause="The receipt preserves the supplied total: public int CopyTotal(int total) => total;",
                      change_points=[], impact="", excerpts=[{"target": "be", "path": FILE, "from": 2, "to": 2}],
                      questions=[], needs_runtime_check=True)
        return RouterReply(json.dumps(result), (), "stop", 0, 0, None, 0, None, 1)

    @staticmethod
    def _creation(store):
        with store._lock:
            return store.connection.execute("SELECT * FROM rules_creation_intents").fetchone()

    async def _until(self, condition, timeout=30):
        async def poll():
            while not (value := condition()):
                await asyncio.sleep(0.025)
            return value

        return await asyncio.wait_for(poll(), timeout)

    async def test_telegram_repro_and_terminal_wake_create_exactly_one_proven_ticket(self):
        await self._exercise_ticket(tamper_evidence=False)

    async def test_secret_bearing_evidence_keeps_authorized_provenance_guard_closed(self):
        await self._exercise_ticket(tamper_evidence=True)

    async def _exercise_ticket(self, *, tamper_evidence):
        store = Store(self.root / "triage.db", clock=lambda: NOW)
        self.addCleanup(store.close)
        base = config(mode="live")
        settings = replace(
            base, gh_repo="PersonalProjectJob/telegram-agent", gh_token="", autonomous_enabled=True,
            decision_rules_enabled=True,
            context_quiet_seconds=30, context_max_wait_seconds=30,
            assistant=replace(base.assistant, router_key="fixture-test-value"),
            telegram=replace(base.telegram, ops_chat_id=OPS_CHAT_ID),
            code_repro=replace(base.code_repro, enabled=True, knowledge_config=str(self.conf),
                               knowledge_code_dir=str(self.mcp), knowledge_sha=self.knowledge_sha,
                               sync_status=str(self.root / "missing-sync.json"),
                               repos=(GitTarget("be", self.code, GITHUB_REPOS["be"], ALLOWED_REFS["be"]),)),
        )
        github = Mock(spec=["create_issue"])
        github.create_issue.return_value = (83, "https://ignored.invalid/issue")
        notice = Mock(return_value=951)
        rules = test_rules_bootstrap.RulesBootstrapTests.snapshot(self)
        pipeline = Pipeline(settings, store, ReadyProvider(), github, rules_snapshot=rules, notice_sender=notice)
        arbiter = ReproRpcArbiter()
        pipeline.repro_arbiter = arbiter
        stop, wake, terminal = asyncio.Event(), asyncio.Event(), asyncio.Event()
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        clock = 0
        delivered = False

        async def receive(inbox, stopping, _timeout):
            nonlocal clock, delivered
            if delivered and clock == 0:
                # Release a normal quiet-window batch without waiting 30 real seconds.
                clock = settings.context_quiet_seconds
                return telegram_io._TICK
            message = await telegram_io._next_message(inbox, stopping)
            delivered = delivered or message is not None
            return message

        def on_terminal():
            loop.call_soon_threadsafe(terminal.set)
            if not tamper_evidence:
                loop.call_soon_threadsafe(wake.set)

        repro = telegram_io._make_repro_worker(settings, pipeline, Mock(), loop, on_terminal, arbiter, self.root)
        pipeline.repro_worker = repro
        self.model_packets = []
        with patch("tg_triage.router_transport.chat", side_effect=self._fake_router) as router:
            repro.start(recover_orphans=True)
            intake = asyncio.create_task(
                telegram_io.worker(queue, pipeline, stop, sweep_wake=wake, _clock=lambda: clock, _receive=receive)
            )
            supervisor = None
            try:
                await telegram_io.enqueue_event(
                    event(id=42, sender_id=12, raw_text="POS kẹt giấy khi in phiếu. fixture@example.invalid"),
                    queue, settings.telegram.chat_ids, store, ops_chat_id=OPS_CHAT_ID,
                    rules_pending=pipeline.rules_pending, pending_expiry_days=rules.limits["pending_expiry_days"],
                )
                pending = await self._until(lambda: self._creation(store))
                self.assertEqual(pending["state"], "parked")
                github.create_issue.assert_not_called()
                notice.assert_not_called()
                supervisor = asyncio.create_task(telegram_io._supervise_repro(repro, stop))
                await asyncio.wait_for(terminal.wait(), 30)
                if tamper_evidence:
                    github.create_issue.assert_not_called()
                    with store.transaction() as connection:
                        row = connection.execute("SELECT run_id,evidence FROM code_repro_runs").fetchone()
                        suffix = (evidence_format.knowledge_provenance(self.knowledge_sha, "mcp")
                                  + "\n\n" + evidence_format.evidence_marker(row["run_id"]))
                        self.assertTrue(row["evidence"].endswith(suffix))
                        evidence = row["evidence"][:-len(suffix)] + f"\n\n{SYNTHETIC_SECRET}" + suffix
                        connection.execute("UPDATE code_repro_runs SET evidence=?,evidence_sha=? WHERE run_id=?",
                                           (evidence, hashlib.sha256(evidence.encode("utf-8")).hexdigest(),
                                            row["run_id"]))
                    wake.set()
                done = await self._until(lambda: (row if (row := self._creation(store)) and row["state"] == "done"
                                                 else None))
                self.assertFalse(intake.done())
                self.assertEqual(done["state"], "done")
            finally:
                stop.set()
                wake.set()
                tasks = (intake, supervisor) if supervisor is not None else (intake,)
                await asyncio.wait_for(asyncio.gather(*tasks), 10)
                self.assertTrue(repro.close())

        job = store.connection.execute("SELECT status FROM code_repro_jobs").fetchone()
        run = store.connection.execute("SELECT * FROM code_repro_runs").fetchone()
        self.assertEqual((job["status"], run["outcome"], run["status_target"]), ("done", "ok", "Todo"))
        self.assertEqual(router.call_count, 3)
        usage = store.connection.execute(
            "SELECT provider,role,outcome FROM model_usage WHERE role='repro' ORDER BY id"
        )
        self.assertEqual([tuple(row) for row in usage], [("router", "repro", "ok")] * 3)
        self.assertEqual(json.loads(run["pins"])["_knowledge"],
                         dict(sha=self.knowledge_sha, mode="mcp", catalog_repo_sha=self.reference_sha))
        self.assertEqual(json.loads(run["result"])["flow"][0]["line"], 2)
        result = json.loads(run["result"])
        self.assertIn("CopyTotal", result["cause"])
        self.assertEqual(result["excerpts"][0]["path"], FILE)
        proof = json.loads(run["pins"])["_knowledge"]
        summary = evidence_format.render_creation_summary(result, run_id=run["run_id"], knowledge=proof)
        body = github.create_issue.call_args.args[0].body
        self.assertTrue(body.endswith("\n\n" + summary))
        self.assertIn(f"Knowledge MCP tại SHA \x60{self.knowledge_sha}\x60", summary)
        for source in ("CopyTotal", FILE, "The receipt preserves", "### Trích dẫn", "```", SYNTHETIC_SECRET):
            self.assertNotIn(source, body)
        if tamper_evidence:
            self.assertIn(SYNTHETIC_SECRET, run["evidence"])
        else:
            self.assertEqual(run["evidence"], summary)
        self.assertEqual(json.loads(done["body_receipt"])["evidence_sha"],
                         hashlib.sha256(summary.encode("utf-8")).hexdigest())
        baseline_id, baseline = repro._baseline(dict(repo=settings.gh_repo, issue_number=83))
        self.assertEqual(baseline_id, run["run_id"])
        self.assertIsNone(evidence_format.compute_delta(baseline, evidence_format.ReproResult(**result)))
        self.assertNotIn("fixture@example.invalid", body)
        self.assertIn("Fixture guidance seal", self.model_packets[0][0]["content"])
        event_log = [json.loads(line) for file in (self.state / "access").glob("*.jsonl")
                     for line in file.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(row["tool"] == "route" and row["sha"] == self.knowledge_sha for row in event_log))
        self.assertTrue(any(row["tool"] == "get_rule" and row["ids"] == ["fixture-rule"] for row in event_log))
        self.assertEqual(pipeline.close_due_cases(), [])
        github.create_issue.assert_called_once()
        notice.assert_called_once()
