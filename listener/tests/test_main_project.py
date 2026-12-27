"""Offline main project contract. No real accounts, unit, service paths or Telegram data."""
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from tg_triage import (admin, admin_sources, main_project as main, main_routes, project_ipc, secret_ipc,
                       secret_rotation, secrets_store, secretd)
from tg_triage.admin_people import OWNER
from tg_triage.config import ConfigError, load_config, load_secrets_setup
from tg_triage.github_issues import GitHubNotSent
from tg_triage.main_github import MainGitHub
from tg_triage.project_router import ProjectRouter
from tg_triage.projects import ProjectError
from tg_triage.rules_evaluation import _decide_applies
from tg_triage.store import Store
from tests import test_delivery_service as http
from tests.helpers import FAKE_SECRET_TOKEN, FakeHTTP, config, message
from tests.test_secrets_cli import unit
from tests.test_secrets_store import SecretFixture

CHAT = -1001234567890
NEW = -1009876532000
OLD = "sandbox/triage"
MOVED = "new-owner/moved"
ENV = {"GH_REPO": OLD, "TG_TRIAGE_MODE": "live"}


def scope(groups=(CHAT,), repo=OLD):
    return dict(groups=sorted(groups), titles={str(c): f"Group {c}" for c in groups},
                decide=[], since={}, repo=repo, id=42, public=False)


def state(**changes):
    return dict(dict(version=1, revision=uuid4().hex, ledger=OLD, updated_by=OWNER, updated_at=1800000000,
                     pending=False, previous=scope(), choice=scope((NEW,), MOVED)), **changes)


def form(kind="groups"):
    return dict(id=str(uuid4()), actor=OWNER, ref=uuid4().hex, bot_ref=f"{40:032x}", kind=kind, public=False)


class Override(SecretFixture):
    def setUp(self):
        super().setUp()
        self.put("gh-token", FAKE_SECRET_TOKEN)

    def test_missing_damaged_and_removed(self):
        original = load_config(self.config, ENV)
        self.assertIsNone(original.main_project)
        valid = state()
        path = self.put(main.NAME, main.encode(valid))
        loaded = load_config(self.config, ENV)
        self.assertEqual(loaded.gh_repo, MOVED)
        self.assertEqual(loaded.telegram.chat_ids, (NEW,))
        self.assertFalse(loaded.telegram.listen_all_groups)
        self.assertEqual(loaded, load_config(self.config, ENV))
        self.assertEqual(main.ledger_config(loaded).gh_repo, OLD)
        self.assertEqual(load_secrets_setup(self.config, ENV)[0].gh_repo, MOVED)
        for bad in (b"", b"{}\n", b"{\n", main.encode(valid).replace(b"moved", b"wrong"),
                    main.encode(dict(valid, choice=scope(()))),
                    main.encode(dict(valid, choice=dict(valid["choice"], id=99)))):
            path.write_bytes(bad)
            with self.assertRaisesRegex(ConfigError, "main-project.json"):
                load_config(self.config, ENV)
        path.unlink()
        self.assertEqual(original, load_config(self.config, ENV))

    @unittest.skipUnless(os.name == "posix", "POSIX owner and mode")
    def test_owner_mode_and_symlink(self):
        path = self.put(main.NAME, main.encode(state()))
        platform = secrets_store.Platform(group_id=os.getegid)
        with patch.object(secrets_store, "PLATFORM", platform):
            with self.assertRaisesRegex(ConfigError, "bad_mode"):
                main.load(self.directory)
            path.chmod(0o640)
            if os.geteuid() == 0:
                self.assertEqual(main.load(self.directory)["choice"]["repo"], MOVED)
                with patch.object(secrets_store, "PLATFORM", replace(platform, group_id=lambda: 98765)):
                    with self.assertRaisesRegex(ConfigError, "bad_owner"):
                        main.load(self.directory)
            else:
                with self.assertRaisesRegex(ConfigError, "bad_owner"):
                    main.load(self.directory)
            path.unlink()
            path.symlink_to(self.root / "missing")
            with self.assertRaisesRegex(ConfigError, "bad_mode"):
                main.load(self.directory)

    def test_no_decide_groups_does_not_enable_all_and_reader_tracks_rename(self):
        base = load_config(self.config, ENV)
        assistant = replace(base.assistant, authority="decide", github_repos=(OLD, "allowed/other"))
        self.put(main.NAME, main.encode(state()))
        active = main.apply(replace(base, assistant=assistant))
        self.assertFalse(_decide_applies(SimpleNamespace(config=active), NEW))
        self.assertEqual(active.assistant.github_repos, (MOVED, "allowed/other"))

    def test_inspect_uses_only_get_and_checks_issue_access(self):
        from tg_triage import github_issues
        info = dict(full_name=MOVED, id=42, private=False, visibility="public", archived=False, has_issues=True)
        fake = FakeHTTP(info, b"[]", dict(info, archived=True), dict(info, has_issues=False),
                        dict(info, disabled=True), info, b"{}")
        with patch.object(github_issues, "build_opener", return_value=SimpleNamespace(open=fake)):
            self.assertEqual(main_routes.inspect_repo(MOVED, FAKE_SECRET_TOKEN), dict(repo=MOVED, id=42, public=True))
            for _ in range(4):
                with self.assertRaises(ProjectError):
                    main_routes.inspect_repo(MOVED, FAKE_SECRET_TOKEN)
        self.assertEqual(len(fake.calls), 7)
        self.assertTrue(all(r.get_method() == "GET" for r, _ in fake.calls))

    def test_board_rename_preserves_only_matching_links(self):
        self.put(main.NAME, main.encode(state()))
        with patch.dict(os.environ, ENV):
            source = admin_sources.sources(self.root / "test.db", directory=self.directory)[0][0]
        self.assertEqual(source.repo, MOVED)
        for ref in (OLD + "#7", MOVED + "#7", "#7", "https://github.com/" + OLD + "/issues/7"):
            self.assertEqual(admin._project_ticket(source, ref),
                             (MOVED + "#7", "#7", "https://github.com/" + MOVED + "/issues/7"))
        self.assertEqual(admin._project_ticket(source, "another/repo#7"), admin._UNRESOLVED)
        import sqlite3
        with sqlite3.connect(source.db_path) as db:
            db.execute("CREATE TABLE messages(issue_number,issue_url,title,processed_at)")
            db.executemany("INSERT INTO messages VALUES(7,?,?,?)", [
                ("https://github.com/" + OLD + "/issues/7", "kept title", 1),
                ("https://github.com/another/repo/issues/7", "wrong title", 2)])
        db.close()
        self.assertEqual(admin._ticket_titles(source, [7]), {7: "kept title"})
        progress = {source: {7: dict(issue_number=7, stage="matched")}}
        self.assertEqual(admin._gd2_progress_for_ref(OLD + "#7", source, progress)["stage"], "matched")
        self.assertIsNone(admin._gd2_progress_for_ref("another/repo#7", source, progress))
        self.assertTrue(admin._progress_matches(dict(ticket_ref=OLD + "#7"), MOVED, 7, ledger=OLD))
        self.assertFalse(admin._progress_matches(dict(ticket_ref=OLD + "#7", ticket_url=
                         "https://github.com/another/repo/issues/7"), MOVED, 7, ledger=OLD))

    def test_gd2_reloads_only_committed_private_same_id(self):
        from tg_triage import gd2_worker
        from tg_triage.config import parse_gd2
        base = load_config(self.config, ENV)
        raw = dict(enabled=True, publish=True, repo=OLD, repo_id=42, actor="bot",
                   actions_path="actions", listener_db_path="listener", db_path="worker")
        base = replace(base, mode="live", gd2_raw=raw, gd2=parse_gd2(raw))
        with patch.object(gd2_worker.gd2_toolbox, "load", return_value=None):
            worker = gd2_worker.Gd2Worker(base, classifier=Mock())
        self.assertTrue(worker._reload_main())
        staged = state(pending=True)
        path = self.put(main.NAME, main.encode(staged))
        self.assertFalse(worker._reload_main())
        with self.assertRaises(ConfigError):
            worker._fresh(None, None, None)
        active = dict(staged, pending=False)
        path.write_bytes(main.encode(active))
        with patch("tg_triage.config.load_config", return_value=main.apply(base)):
            self.assertTrue(worker._reload_main())
        self.assertEqual(worker.config.gh_repo, OLD)
        self.assertEqual(worker.publisher.ledger, OLD)
        self.assertEqual(worker.publisher.cfg.repo, MOVED)
        self.assertEqual(worker.publisher.cfg.repo_id, 42)
        path.write_bytes(main.encode(dict(active, choice=dict(active["choice"], public=True))))
        self.assertFalse(worker._reload_main())
        path.write_bytes(b"corrupt")
        with self.assertRaises(ConfigError):
            worker._reload_main()
        path.unlink()
        with patch("tg_triage.config.load_config", return_value=base):
            self.assertTrue(worker._reload_main())
        self.assertEqual(worker.publisher.cfg.repo, OLD)

    def test_renamed_transport_pins_every_write(self):
        approved = state(ledger=main.APPROVED, choice=dict(scope(repo=MOVED), id=main.APPROVED_ID),
                         previous=dict(scope(repo=main.APPROVED), id=main.APPROVED_ID))
        info = dict(full_name=MOVED, id=main.APPROVED_ID, private=True, visibility="private",
                    archived=False, has_issues=True)
        fake = FakeHTTP(info, info, {"id": 123}, dict(info, id=99), dict(info, private=False, visibility="public"))
        github = MainGitHub(replace(config(), main_project=approved), opener=fake)
        self.assertTrue(github.private_creation_destination_verified())
        self.assertEqual(github.add_comment(7, "comment"), 123)
        for _ in range(2):
            with self.assertRaises(GitHubNotSent):
                github.add_comment(7, "comment")
        self.assertEqual([r.get_method() for r, _ in fake.calls], ["GET", "GET", "POST", "GET", "GET"])
        self.assertTrue(all("/repos/" + MOVED in r.full_url for r, _ in fake.calls))
        self.assertEqual(github.repo, main.APPROVED)


class Routes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import tempfile
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        base = config("live")
        self.config = replace(base, db_path=str(folder / "fixture.db"), gh_repo=main.APPROVED,
                              assistant=replace(base.assistant, authority="decide"),
                              telegram=replace(base.telegram, ops_chat_id=-9))
        self.store = Store(self.config.db_path)
        self.addCleanup(self.store.close)
        self.config = replace(self.config, secrets=secrets_store.SecretPaths(folder, folder / "audit.log"))
        self.router = ProjectRouter(self.config, SimpleNamespace(store=self.store), None, None, None)
        self.router.groups = {NEW: "Support", -2: "Other", CHAT: "Main"}
        self.router.scanned = main_routes.time.monotonic()
        self.router.reserved = {-2, -3}
        self.revision = self.router.registry.state["revision"]
        self.info = dict(id=main.APPROVED_ID, repo=main.APPROVED, public=False)
        self.inspect = self.enterContext(patch.object(main_routes, "inspect_repo", return_value=self.info))

    async def preview(self, kind="groups", **kwargs):
        return await self.router.command("main-preview", dict(kind=kind, revision=self.revision, main_revision=None,
                                                              **kwargs))

    async def test_add_opt_in_and_since(self):
        for grant in ([], [NEW]):
            plan = await self.preview(groups=[CHAT, NEW], decide=grant)
            self.assertEqual(set(plan["after"]["decide"]), {CHAT, *grant})
            self.assertEqual(plan["after"]["titles"][str(NEW)], "Support")
            self.assertNotIn(self.config.gh_token, json.dumps(plan))
        choice = dict(plan["after"], since={str(NEW): 100})
        cfg = replace(self.config, main_project=state(choice=choice))
        for group, stamp, expected in [(CHAT, 1, True), (NEW, 99, False), (NEW, 100, True)]:
            self.assertEqual(main.accepts(cfg, SimpleNamespace(chat_id=group,
                date=datetime.fromtimestamp(stamp, timezone.utc))), expected)
        with self.assertRaisesRegex(ProjectError, "stale"):
            await self.router.command("main-preview", dict(revision="old"))

    async def test_refuse_conflicts_or_arbitrary_groups_and_stale_plan(self):
        for ids in ([], [-9], [-2], [-3], [-4], [True], [NEW, NEW]):
            with self.assertRaises(ProjectError):
                await self.preview(groups=ids, decide=[])
        plan = await self.preview(groups=[CHAT, NEW], decide=[])
        self.router.registry.state["revision"] = "changed"
        with self.assertRaisesRegex(ProjectError, "stale"):
            await main_routes.control(self.router, "take", dict(ref=plan["ref"]))

    async def test_removal_shows_work_and_checks_again_at_save(self):
        plan = await self.preview(groups=[NEW], decide=[])
        self.store.enqueue(message(8))
        with self.assertRaisesRegex(ProjectError, "open_work"):
            await main_routes.control(self.router, "take", dict(ref=plan["ref"]))
        found = await self.preview(groups=[NEW], decide=[])
        self.assertEqual(found["blockers"], [dict(chat=CHAT, kind="Tin chờ xử lý", ref="8")])
        self.assertEqual(len(self.store.queued_messages()), 1)

    async def test_real_tables_pending_confirmation_is_attached_to_source(self):
        from tg_triage.rules_pending_store import RulesPendingStore
        from tg_triage.code_repro_store import init_store
        RulesPendingStore(self.store)
        db = self.store.connection
        init_store(db)
        self.assertEqual(main_routes.open_work(self.store, {CHAT}), [])
        db.execute("INSERT INTO rules_topics(topic_id,source_chat_id,last_at,status) VALUES('abc',?,'now','OPEN')", (CHAT,))
        db.execute("INSERT INTO rules_batch_groups VALUES('source-followup-confirmation:abc',0,?,'PLANNED')",
                   (json.dumps(dict(topic="abc")),))
        self.assertEqual({r["kind"] for r in main_routes.open_work(self.store, {CHAT})},
                         {"Chủ đề", "Lô chờ quyết định"})
        self.assertEqual(main_routes.open_work(self.store, {NEW}), [])

    async def test_all_work_types_by_source(self):
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        store = SimpleNamespace(connection=db, _lock=self.store._lock)
        db.executescript("""
            CREATE TABLE collection_batches(batch_id,chat_id,started_at,status);
            CREATE TABLE cases(case_key,chat_id,first_message_id,status,created_at,last_message_at,closed_at);
            CREATE TABLE followup_jobs(chat_id,message_id,root_key,id,status DEFAULT 'queued');
        """)
        db.execute("INSERT INTO collection_batches(batch_id,chat_id,started_at,status) VALUES('b',?,1,'queued')", (CHAT,))
        db.execute("""INSERT INTO cases(case_key,chat_id,first_message_id,status,created_at,last_message_at)
                      VALUES('c',?,1,'open','a','a')""", (CHAT,))
        db.execute("INSERT INTO followup_jobs(chat_id,message_id,root_key) VALUES(?,7,'f')", (CHAT,))
        db.executescript("""
            CREATE TABLE rules_topics(topic_id,source_chat_id,status);
            CREATE TABLE rules_creation_intents(intent_id,source_chat_id,state);
            CREATE TABLE rules_deferred_ops(topic_id,message_id);
            CREATE TABLE rules_creation_deferred(intent_id,chat_id,message_id,state);
            CREATE TABLE code_repro_jobs(job_id,append_chat_id,source_refs,status);
        """)
        db.execute("INSERT INTO rules_topics VALUES('t',?,'OPEN')", (CHAT,))
        db.execute("INSERT INTO rules_creation_intents VALUES('i',?,'parked')", (CHAT,))
        db.execute("INSERT INTO rules_deferred_ops VALUES('t',9)")
        db.execute("INSERT INTO rules_creation_deferred VALUES('i',-9,10,'waiting')")
        db.execute("INSERT INTO code_repro_jobs VALUES('r',NULL,?,'running')", (json.dumps([[CHAT, 7]]),))
        self.assertEqual({r["kind"] for r in main_routes.open_work(store, {CHAT})},
                         {"Lô tin", "Hồ sơ", "Phản hồi", "Chủ đề", "Tạo ticket", "Tin chờ tạo", "Phản hồi Ops", "Code Repro"})
        self.assertEqual(main_routes.open_work(store, {NEW}), [])

    async def test_repo_public_other_id_taken_and_no_write(self):
        self.inspect.return_value = dict(self.info, repo=MOVED, public=True)
        plan = await self.preview("repo", repo=MOVED)
        with self.assertRaises(ProjectError):
            await main_routes.control(self.router, "take", dict(ref=plan["ref"], public=False))
        receipt = await main_routes.control(self.router, "take", dict(ref=plan["ref"], public=True))
        self.assertEqual(receipt["choice"]["repo"], MOVED)
        with self.assertRaisesRegex(ProjectError, "busy"):
            await self.preview("repo", repo=MOVED)
        self.router.main_guard_until = 0  # Next independent edit after the writer finished.
        self.inspect.return_value = dict(self.info, repo=MOVED, id=99)
        self.assertTrue((await self.preview("repo", repo=MOVED))["different"])
        self.router.registry.state["projects"] = [dict(id=99, repo="another/project")]
        with self.assertRaisesRegex(ProjectError, "repo_taken"):
            await self.preview("repo", repo=MOVED)

    async def test_group_edit_cannot_carry_a_visibility_change(self):
        pinned = dict(scope(repo=main.APPROVED), id=main.APPROVED_ID, decide=[CHAT])
        active = state(ledger=main.APPROVED, previous=pinned, choice=pinned)
        self.router.config = replace(self.config, main_project=active)
        self.inspect.return_value = dict(self.info, public=True)
        refs = dict(revision=self.revision, main_revision=active["revision"])
        with patch.object(main, "load", return_value=active):
            with self.assertRaisesRegex(ProjectError, "visibility_changed"):
                await self.router.command("main-preview", dict(refs, kind="groups", groups=[CHAT, NEW], decide=[]))
            plan = await self.router.command("main-preview", dict(refs, kind="repo", repo=main.APPROVED))
        self.assertFalse(plan["before"]["public"])
        self.assertTrue(plan["after"]["public"])
        self.assertEqual(plan["after"]["groups"], pinned["groups"])

    async def test_trial_verifies_every_group_before_ack_and_waits_for_commit(self):
        trial = state(pending=True, choice=scope((CHAT, NEW), MOVED))
        self.router.config = replace(self.config, main_project=trial)
        self.inspect.return_value = dict(id=42, repo=MOVED, public=False)
        self.router.client = SimpleNamespace(get_entity=AsyncMock(return_value=SimpleNamespace(megagroup=True)),
                                             get_messages=AsyncMock(return_value=[]), is_connected=lambda: True)
        reached = asyncio.Event()
        self.router.start_control = AsyncMock(side_effect=reached.set)
        with patch.object(main, "load", return_value=trial) as load:
            task = asyncio.create_task(main_routes.trial(self.router, asyncio.Event()))
            await asyncio.wait_for(reached.wait(), 2)
            self.assertEqual(self.router.client.get_messages.await_count, 2)
            self.assertFalse(task.done())
            reply = await main_routes.control(self.router, "ready", {})
            self.assertEqual(reply, dict(ready=True, revision=trial["revision"]))
            load.return_value = dict(trial, pending=False)
            await asyncio.wait_for(task, 2)
        self.assertFalse(self.router.config.main_project["pending"])

    async def test_trial_group_unreadable(self):
        self.router.config = replace(self.config, main_project=state(pending=True))
        self.router.client = SimpleNamespace(get_entity=AsyncMock(return_value=SimpleNamespace(megagroup=True)),
                                             get_messages=AsyncMock(side_effect=OSError("unreadable")))
        self.router.start_control = AsyncMock()
        self.inspect.return_value = dict(id=42, repo=MOVED, public=False)
        with self.assertRaises(OSError):
            await main_routes.trial(self.router, asyncio.Event())
        self.router.start_control.assert_not_awaited()


class Admin(unittest.TestCase):
    setUp = http.AdminApi.setUp
    request = http.AdminApi.request
    serve = http.AdminApi.serve
    session = http.AdminApi.session

    def test_damaged_pending_and_mismatched_route_explained_before_display(self):
        headers = self.session()
        folder = Path(self.env.tmp)
        self.server.secret_store = SimpleNamespace(paths=SimpleNamespace(dir=folder))
        path = folder / main.NAME
        with patch.dict(os.environ, ENV), patch.object(secrets_store, "PLATFORM", secrets_store.Platform(unix=False)), \
                patch.object(project_ipc, "request", return_value=dict(main=dict(revision="stale"))) as call:
            for content, expected in ((b"bad", "main_bad_format"),
                                      (main.encode(state(pending=True)), "main_pending"),
                                      (main.encode(state()), "main_mismatch")):
                path.write_bytes(content)
                status, _, body = self.request("/api/secrets/projects/list", method="POST", body={}, headers=headers)
                self.assertEqual((status, json.loads(body)["error"]), (409, expected))
            call.assert_called_once()

    def test_main_write_guards(self):
        headers = self.session()
        self.server.secret_client = Mock(side_effect=secret_ipc.RemoteError("previous_changed"))
        args = form()
        del args["actor"]
        path = "/api/secrets/projects/main-save"
        body = dict(args, confirm_password=http.PASSWORD)
        for field in ("Origin", "X-CSRF-Token", "Cookie"):
            status = self.request(path, method="POST", body=body, headers={k:v for k,v in headers.items() if k != field})[0]
            self.assertIn(status, (401,403))
        for bad in (args, dict(args, confirm_password="wrong")):
            self.assertIn(self.request(path, method="POST", body=bad, headers=headers)[0], (400,401))
        self.server.secret_client.assert_not_called()
        self.assertEqual(self.request(path, method="POST", body=body, headers=headers)[0], 409)
        self.server.secret_client.assert_called_once_with("main_project", dict(args, actor=OWNER))


class Rotation(SecretFixture):
    def setUp(self):
        super().setUp()
        self.put("gh-token", FAKE_SECRET_TOKEN)
        self.state = self.root / "jobs"
        self.state.mkdir()
        self.jobs = secretd.Jobs(self.state, clock=lambda: 1800000000)
        self.restart = Mock(return_value=secret_rotation.Health("ok", 41))
        self.validate = Mock(side_effect=lambda env: load_config(self.config, env))
        self.daemon = secretd.SecretDaemon(self.store, self.jobs, self.setup, self.validate,
                                           unit_run=Mock(return_value=unit(40)), restart=self.restart)
        self.control = self.enterContext(patch.object(project_ipc, "control_request", side_effect=self.respond))
        self.kind = "groups"
        self.expected_revision = None
        self.addCleanup(self.join)

    def setup(self):
        return load_secrets_setup(self.config, ENV)[0], ENV

    def respond(self, op, args, **kwargs):
        old = main.load(self.directory)
        if op == "ready":
            return dict(revision=old and old["revision"], ready=True)
        previous = old["choice"] if old else scope()
        next_choice = old["previous"] if self.kind == "rollback" else scope((CHAT, NEW))
        return dict(revision=self.expected_revision, previous=previous, choice=next_choice,
                    ledger=OLD, kind=self.kind)

    def join(self):
        worker = self.daemon.worker
        if worker and worker.ident is not None:
            worker.join(5)
            self.assertFalse(worker.is_alive())

    def save(self, kind="groups"):
        self.kind = kind
        args = form(kind)
        result = self.daemon.handle("main_project", args)
        self.assertEqual(result["job"]["phase"], "queued")
        self.join()
        job = self.daemon.handle("job_status", {"id": args["id"]})["job"]
        self.assertEqual(job["phase"], "done")
        self.assertEqual(self.daemon.handle("main_project", args)["job"], job)
        return job["result"]["code"]

    def test_shared_writer_audit_undo_and_stale_revision(self):
        original = self.config.read_bytes()
        self.assertEqual(self.save(), "ok_restarted")
        saved = main.load(self.directory)
        self.assertFalse(saved["pending"])
        self.assertEqual(saved["choice"]["since"], {str(NEW): 1800000001})
        self.assertEqual(saved["updated_by"], OWNER)
        self.assertTrue(self.validate.called)
        with self.assertRaisesRegex(secret_ipc.RemoteError, "previous_changed"):
            self.save()
        self.expected_revision = saved["revision"]
        self.assertEqual(self.save("rollback"), "ok_restarted")
        reverted = main.load(self.directory)
        self.assertEqual(reverted["choice"], scope())
        self.assertEqual(reverted["previous"], saved["choice"])
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual([entry["action"] for entry in self.store.history()], ["rollback", "set"])
        self.assertNotIn(FAKE_SECRET_TOKEN, self.audit.read_text())

    def test_helper_rejects_cross_id_and_untrusted_fields(self):
        bad = self.respond("take", {})
        bad["choice"]["id"] = 99
        self.control.side_effect = None
        self.control.return_value = bad
        for params in (dict(form(), actor="admin-ui.ffffffffffff"), dict(form(), groups=[NEW]),
                       dict(form(), public="yes"), form()):
            with self.assertRaises(secret_ipc.RemoteError):
                self.daemon.handle("main_project", params)
        self.assertIsNone(self.jobs.unfinished())
        self.assertIsNone(main.load(self.directory))
        self.restart.assert_not_called()

    def test_busy_other_submission_no_file(self):
        with self.store.writer():
            with self.assertRaisesRegex(secret_ipc.RemoteError, "busy"):
                self.daemon.handle("main_project", form())
        self.assertIsNone(main.load(self.directory))

    def test_check_failed_returns_to_missing(self):
        self.validate.side_effect = ConfigError("broken")
        self.assertEqual(self.save(), "config_invalid_rolled_back")
        self.assertIsNone(main.load(self.directory))
        self.restart.assert_not_called()

    def test_failed_restart_restores_and_checks_old_bot(self):
        self.restart.side_effect = [secret_rotation.Health("blocked"), secret_rotation.Health("ok", 43)]
        self.assertEqual(self.save(), "restart_failed_rolled_back")
        self.assertIsNone(main.load(self.directory))
        self.assertEqual(self.restart.call_count, 2)

    def test_restart_oserror_restores_and_restarts(self):
        self.restart.side_effect = [OSError("restart call failed"), secret_rotation.Health("ok", 43)]
        self.assertEqual(self.save(), "restart_failed_rolled_back")
        self.assertIsNone(main.load(self.directory))
        self.assertEqual(self.restart.call_count, 2)

    def test_unreadable_group_rolls_back_even_if_pid_is_healthy(self):
        self.control.side_effect = [self.respond("take", {}), OSError("bot not ready"), dict(revision=None, ready=True)]
        self.assertEqual(self.save(), "restart_failed_rolled_back")
        self.assertIsNone(main.load(self.directory))

    def _crash(self, step, kind="groups"):
        # Simulate power loss outside the transaction's Exception handlers.
        class LostPower(BaseException):
            pass

        self.kind = kind
        args = form(kind)
        with patch("threading.Thread.start"):
            self.daemon.handle("main_project", args)
        worker = self.daemon.worker
        original = self.jobs.progress
        def progress(key, phase, **kw):
            original(key, phase, **kw)
            if (phase == step and (phase != "saving" or kw.get("stored"))
                    or step == "before_store" and kw.get("may_have_changed")):
                raise LostPower()
        def restart(unit, **kw):
            for phase in ("stopping", "starting", "health"):
                kw["phase"](phase)
            return secret_rotation.Health("unhealthy") if step.startswith("rollback") else secret_rotation.Health("ok", 41)
        self.restart.side_effect = restart
        save_revision = self.store._save_revision
        def write(name, revision, previous):
            save_revision(name, revision, previous)
            if step == ("backup_written" if previous else "choice_written"):
                raise LostPower()
        with (patch.object(self.store, "_save_revision", side_effect=write),
              patch.object(self.jobs, "progress", side_effect=progress), self.assertRaises(LostPower)):
            if step == "committed":
                with patch("tg_triage.main_rotation.activate", side_effect=LostPower):
                    worker.run()
            else:
                worker.run()
        self.restart.side_effect = None
        self.daemon.maintenance(notices=False)
        self.daemon.maintenance(notices=False)
        self.assertIsNone(self.jobs.unfinished())
        row = self.jobs.row(args["id"])
        self.assertEqual(row["result_code"], "ok_restarted" if step == "committed" else
                         "interrupted_no_change" if step == "validating" else "restart_failed_rolled_back")
        self.assertEqual(sum(x.get("event_id") == args["id"] for x in self.audit_lines()), 1)

    def test_crash_each_side_of_commit(self):
        for step in ("validating", "before_store", "saving", "stopping", "starting", "health", "finalizing", "committed"):
            with self.subTest(step=step):
                self._crash(step)
                current = main.load(self.directory)
                if step == "committed":
                    self.assertFalse(current["pending"])
                else:
                    self.assertIsNone(current)

    def test_crash_between_two_replaces_undo_restores_both_copies(self):
        self.assertEqual(self.save(), "ok_restarted")
        saved = main.load(self.directory)
        self.expected_revision = saved["revision"]
        for step in ("backup_written", "choice_written"):
            with self.subTest(step=step):
                self._crash(step, "rollback")
                self.assertEqual(main.load(self.directory), saved)
                self.assertIsNone(self.store._revision(main.NAME, True))

    def test_crash_while_restoring_previous_selection(self):
        self.assertEqual(self.save(), "ok_restarted")
        saved = main.load(self.directory)
        self.expected_revision = saved["revision"]
        for step in ("before_store", "saving", "health", "rollback_stopping", "rollback_starting", "rollback_health"):
            with self.subTest(step=step):
                self._crash(step, "rollback")
                self.assertEqual(main.load(self.directory), saved)
