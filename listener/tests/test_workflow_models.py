"""Offline Admin, secretd and transport coverage for the staged model pairs."""

from contextlib import closing, contextmanager
from dataclasses import replace
import http.client
import io
import json
import os
import signal
import socket
import subprocess
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from tg_triage import admin, assistant_contract, codex_app_relay, codex_model_smoke, router_transport, secret_verify, secretd
from tg_triage import workflow_model_smoke as smoke, workflow_models as models
from tg_triage.config import load_secrets_setup
from tests.helpers import FAKE_MODEL_KEY, FAKE_ROUTER_KEY
from tests.test_admin_service import NOW, PASSWORD, _hash_file
from tests.test_app_server_smoke_decide import decision
from tests.test_codex_app_server import FakeAppServer, MODEL, WORKSPACE
from tests.test_secrets_store import SCOPE, SecretFixture


ALIAS = "cx/Triage.Model-Exact"
FALLBACK = "ag/fixture"
PROFILE_A = "1" * 64
PROFILE_B = "2" * 64


def choice(model=ALIAS, connection="router", effort=None):
    return dict(connection=connection, model=model, effort=effort)


def probe_child(command, **kwargs):
    """Drive the normal child entry point and emulate only the OS identity on Windows."""
    uid, gid = 1501, 1502
    pwd = SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=uid, pw_gid=gid))
    grp = SimpleNamespace(getgrnam=lambda _: SimpleNamespace(gr_gid=gid))
    assert command[1:] == ["-I", "-m", "tg_triage", "secretd-probe"]
    assert (kwargs["user"], kwargs["group"], kwargs["extra_groups"]) == (uid, gid, ())
    assert kwargs["cwd"] == "/" and kwargs["close_fds"] and kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs["env"] == {"LANG": "C.UTF-8"} and kwargs["umask"] == 0o077
    output = io.StringIO()
    with patch.dict("sys.modules", {"pwd": pwd, "grp": grp}), \
            patch.object(os, "geteuid", return_value=uid, create=True), \
            patch.object(os, "getegid", return_value=gid, create=True), \
            patch.object(os, "getgroups", return_value=[], create=True), \
            patch.object(secret_verify, "harden_process"), patch.object(signal, "alarm", create=True):
        result = secret_verify.probe_main(io.BytesIO(kwargs["input"]), output)
    return SimpleNamespace(returncode=result, stdout=output.getvalue().encode("ascii"))


def use_probe_child(test, invoke=probe_child):
    verify = secret_verify.isolated_workflow_verify
    uid, gid = 1501, 1502
    pwd = SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=uid, pw_gid=gid))
    grp = SimpleNamespace(getgrnam=lambda _: SimpleNamespace(gr_gid=gid))

    def launch(*args):
        with patch.dict("sys.modules", {"pwd": pwd, "grp": grp}):
            return verify(*args, invoke=invoke)

    test.enterContext(patch.object(secret_verify, "isolated_workflow_verify", launch))


def use_account_gate(test, revision):
    """Use the relay's real flock on POSIX; emulate fd ownership and contention on Windows."""
    home = test.root / "codex-home"
    home.mkdir()
    test.enterContext(patch.object(codex_model_smoke, "CODEX_HOME", home))
    if not hasattr(socket, "send_fds"):
        mutex = threading.Lock()
        lease_fds = set()
        transferred = []
        close_fd = os.close

        def acquire(_home, *, exclusive, wait_s):
            if not mutex.acquire(blocking=False):
                return None
            fd = os.open(os.devnull, os.O_RDONLY)
            lease_fds.add(fd)
            return fd

        def close(fd):
            close_fd(fd)
            if fd in lease_fds:
                lease_fds.remove(fd)
                if not lease_fds:
                    mutex.release()

        def send_fds(channel, buffers, fds):
            fd = os.dup(fds[0])
            lease_fds.add(fd)
            transferred.append(fd)
            return channel.send(buffers[0])

        def recv_fds(channel, bufsize, maxfds, flags=0):
            return channel.recv(bufsize), [transferred.pop()], 0, None

        test.enterContext(patch.object(codex_app_relay, "acquire", acquire))
        test.enterContext(patch.object(codex_model_smoke, "acquire", acquire))
        test.enterContext(patch.object(os, "close", close))
        test.enterContext(patch.object(socket, "send_fds", send_fds, create=True))
        test.enterContext(patch.object(socket, "recv_fds", recv_fds, create=True))
        test.enterContext(patch.object(socket, "MSG_CTRUNC", 8, create=True))

    def run_child(raw, *, wait, profile_channel=None):
        out = io.BytesIO()
        test.assertEqual(codex_model_smoke.child_main(io.BytesIO(raw), out, profile_channel=profile_channel), 0)
        return out.getvalue()

    test.enterContext(patch.object(codex_model_smoke, "_account_identity", return_value=(1501, 1502)))
    test.enterContext(patch.object(codex_model_smoke, "drop_privileges"))
    test.enterContext(patch.object(codex_model_smoke, "harden_process"))
    test.enterContext(patch.object(codex_model_smoke, "_profile_revision", revision))
    test.enterContext(patch.object(signal, "alarm", create=True))
    launch = test.enterContext(patch.object(codex_model_smoke, "run_child", side_effect=run_child))
    return home, launch


class WorkflowAdminTests(SecretFixture):
    def setUp(self):
        super().setUp()
        self.put("router-key", FAKE_ROUTER_KEY)
        jobs = self.root / "jobs"
        jobs.mkdir()
        self.config_value, env = load_secrets_setup(self.config)
        self.daemon = secretd.SecretDaemon(self.store, secretd.Jobs(jobs),
                                           lambda: (self.config_value, env), Mock(), unit_run=Mock(return_value=""))
        self.addCleanup(self.join_worker)
        hash_path = self.root / "passwd"
        _hash_file(hash_path)
        self.admin = admin.AdminServer(("127.0.0.1", 0), self.root / "unused.sqlite3", hash_path,
                                       clock=lambda: NOW, secret_client=self.daemon.handle, secrets_store=self.store)
        worker = threading.Thread(target=self.admin.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.admin.server_close)
        self.addCleanup(self.admin.shutdown)
        status, headers, _ = self.request("/api/login", {"password": PASSWORD})
        self.assertEqual(status, 204)
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.calls = []
        self.reject = None
        self.reported_model = lambda request: request["model"]
        self.during_probe = lambda: None
        self.assistant_reply = lambda _: {"groups": [{"message_ids": [1], "facts": {}}]}
        transport = router_transport.chat

        def fake_transport(*args, **kwargs):
            return transport(*args, **kwargs, opener=self.router)

        self.enterContext(patch.object(router_transport, "chat", fake_transport))
        use_probe_child(self)

    def request(self, path, data=None, headers=None):
        request_headers = {"Cookie": getattr(self, "cookie", ""), **(headers or {})}
        if data is not None:
            request_headers["Content-Type"] = "application/json"
        with closing(http.client.HTTPConnection(*self.admin.server_address, timeout=5)) as connection:
            connection.request("GET" if data is None else "POST", path,
                               None if data is None else json.dumps(data), request_headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read()

    def summary(self):
        status, _, data = self.request("/api/secrets")
        self.assertEqual(status, 200)
        return json.loads(data)

    def submit(self, workflow, primary, fallback=None, *, action="set", expected=202, job_id=None, **extra):
        summary = self.summary()
        job_id = job_id or str(uuid4())
        status = summary["workflow_models"][workflow]
        body = {} if action == "check" else {"confirm_password": PASSWORD}
        if action == "rollback":
            body["prev_ref"] = summary["previous"][workflow]["ref"]
        else:
            body.update(value=models.encode(dict(primary=primary, fallback=fallback)), model_ref=status["ref"])
        body.update(extra)
        path = "/api/secrets/" + workflow + ("" if action == "set" else "/" + action)
        code, _, raw = self.request(path, body, {
            "Origin": f"http://127.0.0.1:{self.admin.server_port}",
            "X-CSRF-Token": summary["csrf_token"], "Idempotency-Key": job_id,
        })
        self.assertEqual(code, expected, raw)
        if code == 202:
            self.join_worker()
            code, _, raw = self.request("/api/secrets/jobs/" + job_id)
            self.assertEqual(code, 200, raw)
        self.assertNotIn(FAKE_ROUTER_KEY.encode(), raw)
        return json.loads(raw)

    def join_worker(self):
        worker = self.daemon.worker
        if worker is not None:
            worker.join(5)
            self.assertFalse(worker.is_alive())

    def router(self, request, *, timeout):
        body = json.loads(request.data)
        self.assertEqual(request.get_header("Authorization"), "Bearer " + FAKE_ROUTER_KEY)
        self.calls.append(body)
        self.during_probe()
        reason = "stop"
        if body["model"] == self.reject:
            message = {"content": "private upstream error"}
        elif body.get("tools"):
            reason = "tool_calls"
            message = {"tool_calls": [{"type": "function", "id": "fake-id",
                                        "function": {"name": "get_messages", "arguments": '{"ids":[1]}'}}]}
        elif body["messages"][-1]["role"] == "tool":
            tool = body["messages"][-1]
            self.assertEqual(tool["tool_call_id"], "fake-id")
            message = {"content": models.encode(repro_result(json.loads(tool["content"])["question"]))}
        else:
            message = {"content": json.dumps(self.assistant_reply(body))}
        response = io.BytesIO(json.dumps({"model": self.reported_model(body),
                                          "choices": [{"message": message, "finish_reason": reason}]}).encode())
        response.status = 200
        return response

    def flash_setup(self):
        from dataclasses import replace
        cfg = self.config_value
        self.config_value = replace(cfg, model=replace(cfg.model, provider="deepseek", name=models.FLASH,
                                    cloud_consent=True, cloud_image_consent=True))
        return self.enterContext(patch.object(secretd.workflow_smoke, "probe", return_value=(None, None)))

    def test_admin_limits_save_reload_rollback_and_reject_unapproved_models(self):
        probe = self.flash_setup()
        flash, name = models.flash(), models.LIMITS
        start = self.summary()["workflow_models"][name]
        self.assertEqual(start["pair"], dict(primary=flash, fallback=None))
        self.submit(name, None, flash)
        self.assertEqual(probe.call_count, 1)
        active = dict(primary=None, fallback=flash)
        self.assertEqual(self.summary()["workflow_models"][name]["pair"], active)
        self.assertEqual(models.active_limits(self.config_value, self.store), active)
        self.submit(name, None, None)
        self.assertEqual(probe.call_count, 1)
        self.assertEqual(models.active_limits(self.config_value, self.store), dict(primary=None, fallback=None))
        self.submit(name, None, action="rollback")
        self.assertEqual(models.active_limits(self.config_value, self.store), active)
        self.submit(name, None, dict(flash, model="invalid"), expected=400)
        self.assertIsNone(self.store.active_assistant_choice())

    def test_a_connected_provider_is_checked_saved_and_used_in_either_slot(self):
        probe = self.flash_setup()
        ask = self.enterContext(patch.object(secretd.workflow_smoke, "vendor_probe", return_value=None))
        name, flash = models.LIMITS, models.flash()
        neon = choice("antigravity:gemini-4-neon", models.VENDOR, "medium")
        longest = choice("openrouter:" + "a" * 90, models.VENDOR, "high")
        self.assertEqual(self.summary()["workflow_models"][name]["allowed"], dict.fromkeys(models.SLOTS, ["deepseek", "app_server", "vendor"]))
        # Each pair follows the one before it, and a slot that stays as it was is not tried again.
        for primary, fallback, asked, flash_asked in (
                (neon, neon, [(neon, True)], 0), (neon, None, [], 0), (flash, neon, [(neon, True)], 1),
                (longest, longest, [(longest, True)], 0), (neon, longest, [(neon, False)], 0)):
            with self.subTest(primary=primary, fallback=fallback):
                ask.reset_mock(), probe.reset_mock()
                self.submit(name, primary, fallback)
                self.assertEqual([(call.args[0], call.kwargs["pictures"]) for call in ask.call_args_list], asked)
                self.assertEqual(probe.call_count, flash_asked)
                pair = dict(primary=primary, fallback=fallback)
                self.assertEqual(models.active_limits(self.config_value, self.store), pair)
                self.assertEqual(self.summary()["workflow_models"][name]["pair"], pair)
                self.assertEqual(json.loads(self.store.path(name).read_bytes()), pair)  # add-vendor.sh reads it before removing one

    def test_a_provider_that_fails_the_check_changes_nothing(self):
        from dataclasses import replace
        self.flash_setup()
        ask = self.enterContext(patch.object(secretd.workflow_smoke, "vendor_probe", return_value="picture_not_seen"))
        name, neon = models.LIMITS, choice("antigravity:gemini-4-neon", models.VENDOR, "medium")
        job = self.submit(name, None, neon)["job"]
        self.assertEqual((job["check"], job["failed_probe"]), ("picture_not_seen", dict(slot="fallback", connection="vendor")))
        self.assertFalse(self.store.path(name).exists())
        self.config_value = replace(self.config_value, model=replace(self.config_value.model, cloud_image_consent=False))
        self.assertEqual(self.summary()["workflow_models"][name]["allowed"], dict(primary=["deepseek", "app_server", "vendor"], fallback=[]))
        self.assertEqual(self.submit(name, None, neon)["job"]["check"], "connection_unavailable")
        self.assertEqual(ask.call_count, 1)

    def test_a_connected_provider_may_stand_in_for_codex_in_the_gd2_of_nexora(self):
        self.flash_setup()
        ask = self.enterContext(patch.object(secretd.workflow_smoke, "vendor_tool_probe", return_value="tool_round_failed"))
        name, neon = models.ASSISTANT, choice("antigravity:gemini-4-neon", models.VENDOR, "medium")
        job = self.submit(name, choice(), neon)["job"]
        self.assertEqual((job["check"], job["failed_probe"]), ("tool_round_failed", dict(slot="fallback", connection="vendor")))
        self.assertFalse(self.store.path(name).exists())
        ask.return_value = None
        self.assertTrue(self.submit(name, choice(), neon)["job"]["stored"])
        ask.assert_called_with(neon["model"], "medium")
        pair = dict(primary=choice(), fallback=neon)
        self.assertEqual(self.summary()["workflow_models"][name]["pair"], pair)
        self.assertEqual(json.loads(self.store.path(name).read_bytes()), pair)  # gd2-runner.mjs and add-vendor.sh read it
        self.submit(name, choice(), None)
        # Going back asks the provider again: it may have been removed or signed out since.
        catalog = self.enterContext(patch.object(secretd.workflow_smoke, "catalog", return_value=({}, "")))
        self.submit(name, None, action="rollback", expected=409)
        catalog.return_value = ({neon["model"]: ["medium"]}, "a" * 64)
        ask.return_value = "auth"
        self.assertFalse(self.submit(name, None, action="rollback")["job"]["stored"])
        ask.return_value = None
        self.assertTrue(self.submit(name, None, action="rollback")["job"]["stored"])
        self.assertEqual(self.store.workflow_pair(name), pair)

    def test_a_connected_provider_may_be_the_first_model_of_the_assistant(self):
        self.flash_setup()
        tools = self.enterContext(patch.object(secretd.workflow_smoke, "vendor_tool_probe", return_value=None))
        reads = self.enterContext(patch.object(secretd.workflow_smoke, "vendor_probe", return_value="picture_not_seen"))
        name, neon, codex = models.ASSISTANT, choice("deepseek:deepseek-flash", models.VENDOR, "high"), choice("gpt-6.3-astra", "app_server", "high")
        job = self.submit(name, neon, codex)["job"]
        self.assertEqual((job["check"], job["failed_probe"]), ("picture_not_seen", dict(slot="primary", connection="vendor")))
        self.assertIsNone(self.store.active_assistant_choice())
        reads.return_value = None
        self.assertTrue(self.submit(name, neon, codex)["job"]["stored"])
        tools.assert_called_with(neon["model"], "high")  # GĐ2
        self.assertTrue(reads.call_args.kwargs["pictures"])  # GĐ1
        self.assertEqual(self.store.active_assistant_choice(), neon)
        row = self.summary()["workflow_models"][name]
        self.assertEqual((row["app_server_live"], row["effective_app_server"], row["pair"]), (True, neon, dict(primary=neon, fallback=codex)))
        self.assertTrue(self.submit(name, codex, None)["job"]["stored"])
        self.assertEqual(self.store.active_assistant_choice(), codex)
        self.enterContext(patch.object(secretd.workflow_smoke, "catalog", return_value=({neon["model"]: ["high"]}, "a" * 64)))
        self.assertTrue(self.submit(name, None, action="rollback")["job"]["stored"])
        self.assertEqual(self.store.active_assistant_choice(), neon)

    def tried_setup(self):
        probe = self.flash_setup()
        reads = self.enterContext(patch.object(secretd.workflow_smoke, "vendor_probe", return_value=None))
        tools = self.enterContext(patch.object(secretd.workflow_smoke, "vendor_tool_probe", return_value=None))
        self.enterContext(patch.object(secretd.workflow_smoke, "catalog", return_value=(
            {"antigravity:gemini-4-neon": ["low"], "claude:claude-opus-5-6": ["low"]}, "a" * 64)))
        neon, claude = (choice(name, models.VENDOR, "low") for name in ("antigravity:gemini-4-neon", "claude:claude-opus-5-6"))

        def tried(name, primary, fallback=None, action="set"):
            for ask in (probe, reads, tools):
                ask.reset_mock()
            self.assertIn(self.submit(name, primary, fallback, action=action)["job"]["result"]["code"], ("model_staged", "model_verified"))
            return ([call.args[1]["model"] for call in probe.call_args_list], [(call.args[0]["model"], call.kwargs["pictures"]) for call in reads.call_args_list],
                    [call.args[0] for call in tools.call_args_list])

        return tried, neon, claude

    def test_only_the_fallback_that_changed_is_tried(self):
        tried, neon, claude = self.tried_setup()
        limits, flash = models.LIMITS, models.flash()
        self.assertEqual(tried(limits, flash, neon, "check"), ([], [(neon["model"], True)], []))  # Flash is what runs already
        self.assertEqual(tried(limits, flash, neon), ([], [(neon["model"], True)], []))
        self.assertEqual(tried(limits, claude, neon), ([], [(claude["model"], False)], []))
        self.assertEqual(tried(limits, claude, claude), ([], [(claude["model"], True)], []))  # the slot for pictures is new, so it has to see them
        self.assertEqual(tried(limits, claude, claude, "check"), ([], [(claude["model"], True)], []))
        self.assertEqual(tried(limits, claude, None), ([], [], []))
        self.assertEqual(tried(limits, None, action="rollback"), ([], [(claude["model"], True)], []))

    def test_only_the_model_of_the_assistant_that_changed_is_tried(self):
        tried, neon, claude = self.tried_setup()
        name, codex = models.ASSISTANT, choice("gpt-6.3-astra", "app_server", "high")
        self.assertEqual(tried(name, codex, neon), ([codex["model"]], [], [neon["model"]]))
        self.assertEqual(tried(name, codex, claude), ([], [], [claude["model"]]))
        self.assertEqual(self.store.active_assistant_choice(), codex)
        self.assertEqual(tried(name, neon, claude), ([], [(neon["model"], True)], [neon["model"]]))
        self.assertEqual(self.store.active_assistant_choice(), neon)
        self.assertEqual(tried(name, neon, claude, "check"), ([], [(neon["model"], True)], [neon["model"], claude["model"]]))

    def test_codex_may_help_a_provider_without_quota(self):
        self.flash_setup()
        name, codex = models.LIMITS, choice("gpt-6.3-astra", "app_server", "medium")
        self.assertTrue(self.submit(name, codex, codex)["job"]["stored"])
        self.assertEqual(models.active_limits(self.config_value, self.store), dict(primary=codex, fallback=codex))

    def test_other_cards_and_other_names_do_not_take_a_provider(self):
        self.flash_setup()
        neon = choice("antigravity:gemini-4-neon", models.VENDOR, "medium")
        for name, wrong in ((models.ASSISTANT, dict(neon, effort=None)), (models.ASSISTANT, dict(neon, connection="app_server")),
                            (models.REPRO, neon), (models.LIMITS, dict(neon, effort=None)),
                            (models.LIMITS, dict(neon, model="gpt-6.3-astra")), (models.LIMITS, dict(neon, connection="app_server")),
                            (models.LIMITS, dict(neon, model="../x:y"))):
            with self.subTest(name=name, wrong=wrong):
                self.submit(name, wrong, wrong, expected=400)

    def test_flash_disabled_by_consent_or_failed_probe(self):
        from dataclasses import replace
        probe = self.flash_setup()
        flash, name = models.flash(), models.LIMITS
        probe.return_value = ("rate_limited", None)
        self.submit(name, flash, flash)
        self.assertFalse(self.store.path(name).exists())
        self.config_value = replace(self.config_value, model=replace(self.config_value.model, cloud_image_consent=False))
        self.assertFalse(self.summary()["workflow_models"][name]["allowed"]["fallback"])
        self.submit(name, None, flash)
        self.assertEqual(probe.call_count, 1)
        self.assertFalse(self.store.path(name).exists())

    def test_check_and_save_reprobe_the_exact_alias_and_keep_workflows_separate(self):
        initial = self.summary()["workflow_models"]
        job_id = str(uuid4())
        checked = self.submit(models.ASSISTANT, choice(), action="check", job_id=job_id)["job"]
        self.assertEqual(checked["result"]["code"], "model_verified")
        self.assertFalse(checked["stored"])
        self.assertFalse(self.store.path(models.ASSISTANT).exists())
        self.assertEqual(self.store.history(), [])
        intent = self.daemon.jobs.row(job_id)["intent"]
        self.assertNotIn(ALIAS, intent)
        self.assertRegex(json.loads(intent)["pair_digest"], r"^[0-9a-f]{64}$")

        saved = self.submit(models.ASSISTANT, choice())["job"]
        self.assertTrue(saved["stored"])
        self.assertEqual(saved["result"], {"code": "model_staged", "unit_pid": None, "effective": None})
        self.assertEqual([call["model"] for call in self.calls], [ALIAS, ALIAS])
        self.assertEqual(self.summary()["workflow_models"][models.REPRO], initial[models.REPRO])

        self.assertEqual(self.submit(models.REPRO, choice())["job"]["result"]["code"], "model_staged")
        self.assertEqual([call["model"] for call in self.calls[-2:]], [ALIAS, ALIAS])
        self.assertEqual(self.store.workflow_pair(models.REPRO)["primary"], choice())
        self.assertEqual(self.submit(models.ASSISTANT, None, action="rollback")["job"]["result"]["code"],
                         "model_staged")
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT), initial[models.ASSISTANT]["pair"])
        self.assertEqual(self.store.workflow_pair(models.REPRO)["primary"], choice())

    def test_fallback_failure_and_credential_rotation_preserve_both_revisions(self):
        self.submit(models.ASSISTANT, choice())
        initial = self.store.workflow_pair(models.ASSISTANT)
        previous = self.store.workflow_pair(models.ASSISTANT, previous=True)
        self.reject = FALLBACK
        failed = self.submit(models.ASSISTANT, choice(), choice(FALLBACK))["job"]
        self.assertEqual(failed["result"]["code"], "verify_failed")
        self.assertEqual(failed["check"], "contract_mismatch")
        self.assertEqual(failed["failed_probe"], {"slot": "fallback", "connection": "router"})
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT), initial)
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT, previous=True), previous)

        self.reject = None
        def swap_key():
            self.put("router-key", "other-synthetic-router-key")
        self.during_probe = swap_key
        changed = self.submit(models.ASSISTANT, choice(FALLBACK))["job"]
        self.assertEqual(changed["result"]["code"], "model_changed")
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT), initial)
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT, previous=True), previous)

    def test_backend_incompatibility_and_browser_pass_flag_cannot_save(self):
        direct = choice("deepseek-chat", "deepseek")
        rejected = self.submit(models.REPRO, direct)["job"]
        self.assertEqual(rejected["check"], "adapter_unavailable")
        self.assertFalse(rejected["stored"])
        malformed = self.submit(models.REPRO, choice(), expected=400, passed=True)
        self.assertEqual(malformed["error"], "bad_request")
        self.assertFalse(self.store.path(models.REPRO).exists())
        self.assertEqual(self.calls, [])

    def test_router_restricted_alias_never_reaches_the_probe_child(self):
        for alias in ("ag/ClAuDe-test", "other/fixture", "cx/fixture:next"):
            with self.subTest(alias=alias):
                job = self.submit(models.ASSISTANT, choice(alias), action="check")["job"]
                self.assertEqual(job["check"], "model_refused")
                self.assertEqual(job["failed_probe"], {"slot": "primary", "connection": "router"})
        self.assertEqual(self.calls, [])

    def test_router_identity_mismatch_or_absence_preserves_prior_pair(self):
        self.submit(models.ASSISTANT, choice())
        initial = self.store.workflow_pair(models.ASSISTANT)
        for reported, expected in (("cx/another", "model_mismatch"), (None, "identity_unverified")):
            with self.subTest(reported=reported):
                self.reported_model = lambda _: reported
                key = str(uuid4())
                checked = self.submit(models.ASSISTANT, choice(FALLBACK), action="check", job_id=key)["job"]
                self.assertEqual(checked["check"], expected)
                self.assertNotIn(FALLBACK, self.daemon.jobs.row(key)["intent"])
                failed = self.submit(models.ASSISTANT, choice(FALLBACK))["job"]
                self.assertEqual(failed["check"], expected)
                self.assertEqual(failed["failed_probe"], {"slot": "primary", "connection": "router"})
                self.assertEqual(self.store.workflow_pair(models.ASSISTANT), initial)

    def test_code_repro_rejects_a_different_model_on_either_tool_round_turn(self):
        for wrong_role, calls in (("user", 1), ("tool", 2)):
            with self.subTest(turn=wrong_role):
                self.calls.clear()
                self.reported_model = lambda body: ("cx/another" if body["messages"][-1]["role"] == wrong_role
                                                     else body["model"])
                job = self.submit(models.REPRO, choice())["job"]
                self.assertEqual(job["check"], "model_mismatch")
                self.assertEqual([item["model"] for item in self.calls], [ALIAS] * calls)
                self.assertFalse(self.store.path(models.REPRO).exists())

    def test_account_switch_during_router_fallback_blocks_guarded_save(self):
        self.submit(models.ASSISTANT, choice())
        initial = self.store.workflow_pair(models.ASSISTANT)
        previous = self.store.workflow_pair(models.ASSISTANT, previous=True)
        profile = Mock(return_value=PROFILE_A)
        _, launch = use_account_gate(self, profile)

        def switch_account():
            profile.return_value = PROFILE_B

        self.during_probe = switch_account
        with patch.object(smoke, "app_server_check", return_value=None):
            job = self.submit(models.ASSISTANT, choice(MODEL, "app_server"), choice(FALLBACK))["job"]
        self.assertEqual(job["result"]["code"], "model_changed")
        self.assertEqual(json.loads(launch.call_args.args[0]), {"profile": True})
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT), initial)
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT, previous=True), previous)

    def test_relay_refresh_contends_after_final_comparison_and_until_pair_replacement(self):
        self.submit(models.ASSISTANT, choice())
        profile = Mock(return_value=PROFILE_A)
        home, _ = use_account_gate(self, profile)
        results = []

        def attempt_refresh(phase):
            fd = codex_app_relay.acquire(home, exclusive=True, wait_s=0)
            results.append((phase, fd is not None))
            if fd is not None:
                profile.return_value = PROFILE_B
                os.close(fd)

        def contend(phase):
            thread = threading.Thread(target=attempt_refresh, args=(phase,))
            thread.start()
            thread.join(2)

        def probe(*args, **kwargs):
            # The probe relay must itself be able to take the same gate.
            fd = codex_app_relay.acquire(home, exclusive=True, wait_s=0)
            if fd is None:
                return "connection_unavailable"
            os.close(fd)
            return None

        progress, save_revision = self.daemon.jobs.progress, self.store._save_revision

        def on_progress(key, phase, **fields):
            if fields.get("may_have_changed"):
                contend("write-boundary")
            return progress(key, phase, **fields)

        def on_replace(name, revision, previous):
            contend("previous" if previous else "current")
            return save_revision(name, revision, previous)

        selected = choice(MODEL, "app_server")
        with patch.object(smoke, "app_server_check", side_effect=probe), \
                patch.object(self.daemon.jobs, "progress", side_effect=on_progress), \
                patch.object(self.store, "_save_revision", side_effect=on_replace):
            job = self.submit(models.ASSISTANT, selected)["job"]
        self.assertEqual(job["result"]["code"], "model_staged")
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT)["primary"], selected)
        self.assertEqual(profile(), PROFILE_A)
        attempt_refresh("after-write")
        self.assertEqual(results, [("write-boundary", False), ("previous", False), ("current", False),
                                   ("after-write", True)])
        self.assertEqual(profile(), PROFILE_B)

    def test_rollback_revalidates_previous_effort_and_leaves_current_intact(self):
        app = replace(self.config_value.code_repro.app_server, efforts=("high",))
        self.config_value = replace(self.config_value, code_repro=replace(self.config_value.code_repro, app_server=app))
        app_choice = choice(MODEL, "app_server", "high")
        use_account_gate(self, Mock(return_value=PROFILE_A))
        with patch.object(smoke, "app_server_check", return_value=None):
            self.assertEqual(self.submit(models.REPRO, app_choice)["job"]["result"]["code"], "model_staged")
        self.submit(models.REPRO, choice())
        self.config_value = replace(self.config_value, code_repro=replace(
            self.config_value.code_repro, app_server=replace(app, efforts=())))
        failed = self.submit(models.REPRO, None, action="rollback", expected=409)
        self.assertEqual(failed["error"], "previous_invalid")
        self.assertEqual(self.store.workflow_pair(models.REPRO)["primary"], choice())
        self.assertEqual(self.store.workflow_pair(models.REPRO, previous=True)["primary"], app_choice)

    def test_changed_assistant_contract_settings_make_a_successful_probe_stale(self):
        def enable_repro():
            self.config_value = replace(self.config_value, code_repro=replace(self.config_value.code_repro, enabled=True))

        self.config_value = replace(self.config_value, assistant=replace(self.config_value.assistant, authority="decide"))
        self.during_probe = enable_repro
        with patch.object(smoke, "_assistant_check", return_value=None):
            job = self.submit(models.ASSISTANT, choice())["job"]
        self.assertEqual(job["result"]["code"], "model_changed")
        self.assertFalse(self.store.path(models.ASSISTANT).exists())

    def test_global_decide_requires_topic_reference_facts_before_save(self):
        self.submit(models.ASSISTANT, choice())
        initial = self.store.workflow_pair(models.ASSISTANT)
        previous = self.store.workflow_pair(models.ASSISTANT, previous=True)
        self.config_value = replace(self.config_value, assistant=replace(
            self.config_value.assistant, authority="decide", decide_chat_ids=()))
        self.calls.clear()
        self.assistant_reply = lambda request: (
            decision() if "decide/v1" in request["messages"][0]["content"] else {"groups": []})

        job = self.submit(models.ASSISTANT, choice(FALLBACK))["job"]
        self.assertEqual((job["result"]["code"], job["check"]), ("verify_failed", "contract_mismatch"))
        decide_request, topic_request = self.calls
        self.assertIn("decide/v1", decide_request["messages"][0]["content"])
        self.assertEqual(json.loads(topic_request["messages"][1]["content"])["sources"][0]["batch_context"],
                         {"id_space": "topic_ref"})
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT), initial)
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT, previous=True), previous)

    def test_no_cloud_consent_excludes_explicit_app_server_from_first_rollback(self):
        settings = self.config_value.assistant
        self.config_value = replace(
            self.config_value, model=replace(self.config_value.model, cloud_consent=False),
            assistant=replace(settings, app_server=replace(settings.app_server, model=MODEL)))
        initial = {"primary": None, "fallback": None}
        status = self.summary()["workflow_models"][models.ASSISTANT]
        self.assertEqual(status["pair"], initial)
        self.assertFalse(status["staged"])
        self.assertIn(MODEL, status["connections"]["app_server"]["models"])
        self.assertEqual(self.submit(models.ASSISTANT, choice())["job"]["result"]["code"], "model_staged")
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT, previous=True), initial)
        self.assertEqual(self.submit(models.ASSISTANT, None, action="rollback")["job"]["result"]["code"],
                         "model_staged")
        self.assertEqual(self.store.workflow_pair(models.ASSISTANT), initial)

    def test_stale_reference_and_idempotency_do_not_probe_again(self):
        before = self.summary()["workflow_models"][models.ASSISTANT]
        key = str(uuid4())
        self.submit(models.ASSISTANT, choice(), job_id=key)
        replay = self.submit(models.ASSISTANT, choice(), job_id=key, expected=200, model_ref=before["ref"])
        self.assertEqual(replay["job"]["result"]["code"], "model_staged")
        conflict = self.submit(models.ASSISTANT, choice(FALLBACK), job_id=key, expected=409, model_ref=before["ref"])
        self.assertEqual(conflict["error"], "idempotency_conflict")
        stale = self.submit(models.ASSISTANT, choice(FALLBACK), expected=409, model_ref=before["ref"])
        self.assertEqual(stale["error"], "model_changed")
        self.assertEqual(len(self.calls), 1)


def repro_result(question):
    return dict(contract="code_repro/v1", platform="app", platform_reason="Synthetic fixture", modules=[],
                searched_scope="modules", conclusion="need_info", confidence="low", flow=[], cause="",
                change_points=[], impact="", excerpts=[], questions=[question], needs_runtime_check=True)


class WorkflowAdapterTests(SecretFixture):
    def test_app_server_decide_uses_the_strict_schema_and_rejects_a_different_model(self):
        @contextmanager
        def connection():
            client, peer = socket.socketpair()
            with client, peer:
                server = FakeAppServer(peer, [{"text": json.dumps(decision())}])
                server.start()
                try:
                    yield client
                finally:
                    client.close()
                    server.release.set()
                    server.join(2)
                    if server.sent("turn/start"):
                        turn, = server.sent("turn/start")
                        self.assertIn("decide/v1", json.dumps(turn["outputSchema"]))

        self.assertIsNone(smoke.app_server_check("decide", MODEL, None, 60, 8,
                                                 connection=connection, workspace=WORKSPACE))
        self.assertEqual(smoke.app_server_check("decide", "different-model", None, 60, 8,
                                               connection=connection, workspace=WORKSPACE), "model_mismatch")

    def test_app_server_facts_probe_constrains_intent_on_wire_and_keeps_validation(self):
        cases = (({}, None),
                 ({"intent": {"value": "chat", "source_ids": [1]}}, None),
                 ({"intent": {"value": "greeting", "source_ids": [1]}}, "contract_mismatch"),
                 ({"intent": {"value": "chat", "source_ids": [2]}}, "contract_mismatch"))
        for contract in ("facts", "topic_facts"):
            for facts, expected in cases:
                with self.subTest(contract=contract, facts=facts):
                    response = {"groups": [{"message_ids": [1], "facts": facts}]}
                    client, peer = socket.socketpair()
                    with client, peer:
                        server = FakeAppServer(peer, [{"text": json.dumps(response)}])
                        server.start()
                        try:
                            result = smoke.app_server_check(contract, MODEL, "low", 60, 8,
                                                            connection=lambda: closing(client), workspace=WORKSPACE)
                        finally:
                            client.close()
                            server.release.set()
                            server.join(2)
                    self.assertEqual(result, expected)
                    turn, = server.sent("turn/start")
                    group = turn["outputSchema"]["properties"]["groups"]["items"]["properties"]
                    intent, null = group["facts"]["properties"]["intent"]["anyOf"]
                    self.assertEqual(intent["properties"]["value"], {"type": "string", "enum": ["chat"]})
                    self.assertEqual(null, {"type": "null"})
                    work, _ = group["facts"]["properties"]["work"]["anyOf"]
                    self.assertEqual(work["properties"]["value"], {"type": "string"})
                    self.assertEqual(turn["effort"], "low")

    def test_noncanonical_app_server_profile_is_unavailable_before_child(self):
        config, _ = load_secrets_setup(self.config)
        app = replace(config.code_repro.app_server, socket="/run/other.sock")
        config = replace(config, code_repro=replace(config.code_repro, app_server=app))
        with patch("tg_triage.codex_model_smoke.verify_workflow") as child:
            self.assertEqual(smoke.probe(models.REPRO, choice(MODEL, "app_server"), config, self.store),
                             ("connection_unavailable", None))
            child.assert_not_called()

    def test_app_server_repro_consumes_the_fake_tool_result_and_sends_selected_effort(self):
        marker = "a1b2c3d4"
        question = "Can you verify the fictitious case " + marker + "?"
        replies = [{"calls": [{"name": "get_messages", "arguments_json": '{"ids":[1]}'}], "result_json": None},
                   repro_result(question)]

        @contextmanager
        def connection():
            client, peer = socket.socketpair()
            with client, peer:
                server = FakeAppServer(peer, [{"text": json.dumps(value)} for value in replies])
                server.start()
                try:
                    yield client
                finally:
                    client.close()
                    server.release.set()
                    server.join(2)
                first, final = server.sent("turn/start")
                self.assertEqual((first["effort"], final["effort"]), ("high", "high"))
                messages = json.loads(server.packet())["messages"]
                self.assertEqual(messages[-1]["role"], "tool")
                self.assertIn(question, messages[-1]["content"])

        with patch.object(smoke, "token_hex", return_value=marker):
            self.assertIsNone(smoke.app_server_check("repro", MODEL, "high", 135, 8,
                                                    connection=connection, workspace=WORKSPACE))

    def test_deepseek_facts_checks_identity_in_the_provider_envelope(self):
        self.configure(self.cloud_source())
        self.put("model-key.json", json.dumps({"scope": SCOPE, "key": FAKE_MODEL_KEY}))
        config, _ = load_secrets_setup(self.config)
        result = {"groups": [{"message_ids": [1], "facts": {}}]}
        use_probe_child(self)

        for reported, expected in (("deepseek-custom", None), ("other-model", "model_mismatch"),
                                   (None, "identity_unverified")):
            with self.subTest(reported=reported):
                envelope = {"model": reported, "choices": [{"message": {"content": json.dumps(result)}}]}
                connections = []

                def connect(*args):
                    response = Mock(status=200)
                    response.isclosed.side_effect = [False, True]
                    response.read1.side_effect = [json.dumps(envelope).encode(), b""]
                    connection = Mock()
                    connection.getresponse.return_value = response
                    connections.append(connection)
                    return connection

                with patch("tg_triage.thinking_transport._addresses", return_value=["192.0.2.1"]), \
                        patch("tg_triage.thinking_transport.DeadlineHTTPS", side_effect=connect):
                    selected = choice("deepseek-custom", "deepseek")
                    self.assertEqual(smoke.probe(models.ASSISTANT, selected, config, self.store), (expected, None))
                self.assertEqual(len(connections), 2 if expected is None else 1)
                for connection in connections:
                    method, path, body, headers = connection.request.call_args.args
                    self.assertEqual((method, path, json.loads(body)["model"]),
                                     ("POST", "/chat/completions", selected["model"]))
                    self.assertEqual(headers["Authorization"], "Bearer " + FAKE_MODEL_KEY)
                if expected is None:
                    self.assertIn("topic_ref", json.loads(body)["messages"][-1]["content"])

    def test_global_decide_uses_deepseek_chat_for_topic_reference_facts(self):
        self.configure(self.cloud_source())
        self.put("model-key.json", json.dumps({"scope": SCOPE, "key": FAKE_MODEL_KEY}))
        config, _ = load_secrets_setup(self.config)
        config = replace(config, assistant=replace(config.assistant, authority="decide", decide_chat_ids=()))
        selected = choice("deepseek-custom", "deepseek")
        use_probe_child(self)
        replies = [decision(), {"groups": []}]

        def chat(url, key, model, messages, **kwargs):
            self.assertEqual((url, key, model), (config.model.base_url, FAKE_MODEL_KEY, selected["model"]))
            self.assertEqual(kwargs["tool_choice"], "none")
            content = replies.pop(0)
            return router_transport.RouterReply(json.dumps(content), (), "stop", 0, 0, None, 0, model, 0)

        with patch.object(router_transport, "deepseek_chat", side_effect=chat) as request, \
                patch.object(smoke, "_deepseek_facts") as ordinary:
            self.assertEqual(smoke.probe(models.ASSISTANT, selected, config, self.store), ("contract_mismatch", None))
        ordinary.assert_not_called()
        self.assertEqual(request.call_count, 2)
        self.assertIn("topic_ref", request.call_args.args[3][-1]["content"])

    def test_probe_child_transmits_only_selected_credential_and_sanitizes_reply(self):
        self.put("router-key", FAKE_ROUTER_KEY)
        config, _ = load_secrets_setup(self.config)
        invoke = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"private upstream error"))
        use_probe_child(self, invoke=invoke)
        self.assertEqual(smoke.probe(models.ASSISTANT, choice(), config, self.store), ("connection_unavailable", None))
        args, kwargs = invoke.call_args
        self.assertNotIn(FAKE_ROUTER_KEY, repr(args) + repr(kwargs["env"]))
        self.assertEqual((kwargs["user"], kwargs["group"], kwargs["extra_groups"]), (1501, 1502, ()))
        self.assertEqual(kwargs["timeout"], 70)
        self.assertEqual(json.loads(kwargs["input"]), {
            "connection": "router", "value": FAKE_ROUTER_KEY,
            "settings": {"url": config.assistant.router_base_url, "model": ALIAS, "contracts": ["topic_facts"],
                         "timeout": 65},
        })

    def test_mixed_assistant_checks_both_runtime_contracts_with_upcoming_schema(self):
        config, _ = load_secrets_setup(self.config)
        config = replace(config, assistant=replace(config.assistant, authority="decide", decide_chat_ids=(-123,)),
                         code_repro=replace(config.code_repro, enabled=True))
        self.put("router-key", FAKE_ROUTER_KEY)
        use_probe_child(self)
        schemas = []

        def chat(url, key, model, messages, **kwargs):
            schema = json.loads(messages[0]["content"].split(" Return JSON matching this schema: ", 1)[1])
            schemas.append(schema)
            content = decision() if len(schemas) == 1 else {"groups": []}
            return router_transport.RouterReply(json.dumps(content), (), "stop", 0, 0, None, 0, model, 0)

        with patch.object(router_transport, "chat", side_effect=chat):
            self.assertEqual(smoke.probe(models.ASSISTANT, choice(), config, self.store), ("contract_mismatch", None))
        self.assertEqual(len(schemas), 2)
        self.assertEqual(schemas[0], assistant_contract.json_schema(upcoming=True))
        self.assertNotIn("contract", schemas[1]["properties"])
