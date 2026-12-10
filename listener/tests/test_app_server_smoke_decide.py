"""`scripts/app-server-smoke.py --decide`: one synthetic decide turn, checked against a scripted fake relay.

Nothing here opens a real socket or reaches any provider; the relay is a socketpair behind the `connect`
injection of the script's `main`.
"""
import contextlib
import importlib.util
import io
import json
import socket
import unittest
from contextlib import contextmanager
from pathlib import Path

from tg_triage.codex_app_server import _handshake
from tests.test_codex_app_server import FakeAppServer

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "app-server-smoke.py"
SENTINEL = "SENTINEL-MODEL-TEXT-NEVER-PRINTED"


def load():
    spec = importlib.util.spec_from_file_location("app_server_smoke_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def decision(**changes):
    group = dict(message_ids=[1], state="CHAT", rule="R7", template=None, issue=None, target=None, relation=None,
                 question=None, refs=[], confidence=0.9, reasoning_summary=SENTINEL)
    group.update(changes)
    return {"contract": "decide/v1", "groups": [group]}


class SmokeDecideTests(unittest.TestCase):
    def setUp(self):
        self.smoke = load()
        self.pairs = []
        self.addCleanup(self.close)

    def close(self):
        for server, client in self.pairs:
            server.release.set()
            client.close()
            server.connection.close()
            server.join(2)

    def connector(self, *script):
        @contextmanager
        def connect(path, cancel, budget, *, not_after=None):
            client, connection = socket.socketpair()
            server = FakeAppServer(connection, list(script))
            self.pairs.append((server, client))
            server.start()
            yield _handshake(client, cancel, budget, not_after)

        return connect

    def run_smoke(self, *script, extra=()):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = self.smoke.main(["--decide", "--socket", "/run/stage.sock", "--workspace", "/var/stage-ws",
                                      "--model", "fixture-model", *extra], connect=self.connector(*script))
        return status, out.getvalue()

    def test_a_valid_decision_for_the_fictitious_source_passes_and_prints_labels_only(self):
        status, out = self.run_smoke({"text": json.dumps(decision())})
        self.assertEqual(status, 0)
        self.assertRegex(out, r"^outcome=ok state=CHAT elapsed_s=\d+\.\d\n$")
        self.assertNotIn(SENTINEL, out)
        server = self.pairs[0][0]
        turn, = server.sent("turn/start")
        self.assertNotIn("effort", turn)
        text = turn["input"][0]["text"]
        self.assertIn("Fictitious transport check", text)  # the synthetic message, nothing from any real chat
        self.assertEqual([part["type"] for part in turn["input"]], ["text"])  # no image
        self.assertIn("decide/v1", json.dumps(turn["outputSchema"]))  # the strict decide schema, not code_repro

    def test_a_wrong_or_missing_decision_fails_without_the_model_text(self):
        missing = decision()
        del missing["groups"][0]["rule"]  # the production parser requires every contract field
        extra = decision()
        extra["groups"][0]["unexpected"] = "x"  # the strict schema refuses additional fields
        two_groups = decision()
        two_groups["groups"].append(dict(two_groups["groups"][0]))
        wrong = (decision(message_ids=[2]), decision(state="NOT_A_STATE"), {"contract": "code_repro/v1"},
                 {"contract": "decide/v1", "groups": []},
                 missing,  # a group with only message_ids and state is not a decision
                 decision(state="HOLD"),  # a valid state, but not the CHAT this fixture must produce
                 decision(state="NEED_INFO", question=None),
                 decision(rule="R6"),  # not the rule the fixture expects
                 decision(issue={"title": "x"}),  # no ticket may come out of a CHAT smoke
                 extra, two_groups)
        for value in wrong:
            with self.subTest(value=str(value)[:40]):
                status, out = self.run_smoke({"text": json.dumps(value)})
                self.assertEqual(status, 1)
                self.assertTrue(out.startswith("outcome=invalid_reply state=- elapsed_s="), out)
                self.assertNotIn(SENTINEL, out)

    def test_failures_print_their_class_and_flags_but_never_the_message(self):
        cases = (("serverOverloaded", "transient", ""), ("usageLimitExceeded", "rate_limited", ""),
                 ("unauthorized", "auth", ""), ("modelNotFound", "unsupported", ""),
                 ("cyberPolicy", "unsupported", " refused=yes"), ("other", "transient", " unclassified=yes"))
        for info, kind, flags in cases:
            with self.subTest(info=info):
                status, out = self.run_smoke({"status": "failed", "error": {"message": SENTINEL,
                                                                          "codexErrorInfo": info}})
                self.assertEqual(status, 1)
                self.assertTrue(out.startswith(f"outcome={kind}{flags} state=- elapsed_s="), out)
                self.assertNotIn(SENTINEL, out)

    def test_the_right_fixture_alone_passes_the_production_parser(self):
        self.assertEqual(self.smoke.decision_of(json.dumps(decision())), "CHAT")
        for broken in ("", "not json", "[]", json.dumps({"groups": []}),
                       json.dumps({"contract": "decide/v1", "groups": [{"message_ids": [1], "state": "CHAT"}]})):
            self.assertIsNone(self.smoke.decision_of(broken))

    def test_decide_never_falls_back_to_a_default_socket_workspace_or_model(self):
        for argv in (["--decide", "--model", "m"], ["--decide", "--model", "m", "--socket", "/s"],
                     ["--decide", "--socket", "/s", "--workspace", "/w"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                self.smoke.main(argv, connect=self.connector())
            self.assertEqual(caught.exception.code, 2)
        self.assertEqual(self.pairs, [])  # nothing was connected

    def test_socket_workspace_and_model_come_from_the_stage_config(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "listener.toml"
            example = Path(__file__).resolve().parents[2] / "config" / "listener.example.toml"
            config.write_text(example.read_text(encoding="utf-8") + chr(10).join((
                "", "[code_repro.app_server]", 'socket = "/run/stage/app.sock"',
                'workspace = "/var/stage/workspace"', 'model = "repro-model"',
                "[assistant.app_server]", 'model = "decide-model"', "")), encoding="utf-8")
            self.assertEqual(self.smoke.stage_settings(config, True),
                             ("/run/stage/app.sock", "/var/stage/workspace", "decide-model"))
            self.assertEqual(self.smoke.stage_settings(config, False),
                             ("/run/stage/app.sock", "/var/stage/workspace", "repro-model"))
            seen = {}
            real = self.smoke.decide_main

            def spy(args, *, connect=None):
                seen.update(socket=args.socket, workspace=args.workspace, model=args.model)
                return real(args, connect=connect)

            self.smoke.decide_main = spy
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = self.smoke.main(["--decide", "--config", str(config)],
                                         connect=self.connector({"text": json.dumps(decision())}))
            self.assertEqual(status, 0)
            self.assertEqual(seen, dict(socket="/run/stage/app.sock", workspace="/var/stage/workspace",
                                        model="decide-model"))
            bad = Path(directory) / "missing.toml"
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(self.smoke.main(["--decide", "--config", str(bad)]), 2)
            self.assertIn("outcome=bad_input", printed.getvalue())

    def test_the_decide_mode_takes_no_image_and_keeps_the_timeout_range(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            self.smoke.main(["--decide", "--socket", "/s", "--workspace", "/w", "--model", "m", "--image", "x.png"])
        self.assertEqual(caught.exception.code, 2)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            self.smoke.main(["--decide", "--socket", "/s", "--workspace", "/w", "--model", "m", "--timeout", "100"])
        self.assertEqual(caught.exception.code, 2)

    def test_the_default_code_repro_check_is_untouched(self):
        self.assertTrue(callable(self.smoke.conclusion_of))
        self.assertEqual(self.smoke.conclusion_of(json.dumps({"contract": "code_repro/v1", "conclusion": "matched"})),
                         "matched")
        self.assertIsNone(self.smoke.decision_of(json.dumps({"contract": "code_repro/v1", "conclusion": "matched"})))


if __name__ == "__main__":
    unittest.main()
