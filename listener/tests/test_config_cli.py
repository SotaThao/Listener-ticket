import contextlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from tg_triage.__main__ import main
from tg_triage import secrets_store
from tg_triage.code_sync_status import DEFAULT_STATUS
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS, TARGETS
from tg_triage.config import ConfigError, load_config
from tg_triage.models import Decision
from tg_triage.rules_pending_store import RulesPendingStore
from tg_triage.store import Store
from tests.helpers import (EXAMPLE, FAKE_HASH, FAKE_ROUTER_KEY, FAKE_SECRET_TOKEN, FAKE_TG_SECRETS,
                           FAKE_TOKEN, classification, config, load_with_test_secrets,
                           message, write_test_config)
from tests.test_rules_creation_store import finish_intent_fixture, park_fixture, posting_fixture


class ConfigTests(unittest.TestCase):
    def load_text(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = write_test_config(Path(directory) / "config.toml", text)
            return load_config(path, {})

    def test_example_defaults_load_without_github_credentials(self):
        value = load_with_test_secrets(EXAMPLE)
        self.assertEqual(value.mode, "dry-run")
        self.assertEqual(value.gh_token, "")
        self.assertEqual(value.telegram.chat_ids, (-1001234567890,))
        self.assertEqual(value.ollama.model, "qwen3.5:9b")

    def test_missing_and_invalid_required_environment(self):
        for values, field in (({}, "tg-api-id"), ({"tg-api-id": "123"}, "tg-api-hash"),
                              ({**FAKE_TG_SECRETS, "tg-api-id": "0"}, "tg-api-id"),
                              ({**FAKE_TG_SECRETS, "tg-api-id": "no"}, "tg-api-id"),
                              ({**FAKE_TG_SECRETS, "tg-api-hash": "fake"}, "tg-api-hash")):
            with self.subTest(field=field), self.assertRaisesRegex(ConfigError, field):
                load_with_test_secrets(EXAMPLE, credentials=values)

    def test_live_requires_token_and_repository(self):
        for values, field in ((FAKE_TG_SECRETS, "gh-token"),
                              ({**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN}, "GH_REPO")):
            with self.assertRaisesRegex(ConfigError, field):
                load_with_test_secrets(EXAMPLE, {"TG_TRIAGE_MODE": "live"}, credentials=values)

    def test_bad_repository_formats_are_rejected_without_echo(self):
        for repo in ("owner", "owner/repo/extra", "https://github.com/owner/repo", "owner/repo?token=ghp_TEST", "owner/repo\n"):
            with self.assertRaises(ConfigError) as error:
                load_with_test_secrets(EXAMPLE, {"TG_TRIAGE_MODE": "live", "GH_REPO": repo},
                                       credentials={**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN})
            self.assertEqual(str(error.exception), "GH_REPO: expected owner/repo")

    def test_mode_override_and_invalid_override(self):
        env = {"TG_TRIAGE_MODE": "live", "GH_REPO": "sandbox/triage"}
        values = {**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN}
        self.assertEqual(load_with_test_secrets(EXAMPLE, env, credentials=values).mode, "live")
        with self.assertRaisesRegex(ConfigError, "mode"):
            load_with_test_secrets(EXAMPLE, {"TG_TRIAGE_MODE": "other"})

    def test_empty_chats_and_invalid_numeric_settings(self):
        source = EXAMPLE.read_text(encoding="utf-8")
        changes = (("[-1001234567890]", "[]"), ("[-1001234567890]", "[true]"),
                   ("[-1001234567890]", "[123]"), ("timeout_seconds = 600", "timeout_seconds = 0"),
                   ("confidence_threshold = 0.7", "confidence_threshold = 1.1"),
                   ("confidence_threshold = 0.7", "confidence_threshold = nan"),
                   ("max_issues_per_hour = 20", "max_issues_per_hour = true"),
                   ("port = 443", "port = 70000"), ("min_text_length = 8", "min_text_length = -1"))
        for original, changed in changes:
            with self.subTest(changed=changed):
                with self.assertRaises(ConfigError):
                    self.load_text(source.replace(original, changed))

    def test_bad_toml_and_missing_tables_do_not_echo_input(self):
        for text in ('mode = "ghp_TEST"\ninvalid = [', 'mode = "dry-run"'):
            with self.assertRaises(ConfigError) as error:
                self.load_text(text)
            self.assertNotIn(FAKE_TOKEN, str(error.exception))

    def test_url_rejects_credentials_and_fragments(self):
        source = EXAMPLE.read_text(encoding="utf-8")
        for url in ("file:///tmp/data", "http://user:ghp_TEST@localhost", "http://localhost/#ghp_TEST"):
            with self.assertRaisesRegex(ConfigError, "ollama.url"):
                self.load_text(source.replace("http://127.0.0.1:11434", url))

    def test_credentials_hidden_in_repr_and_redacted_dictionary(self):
        value = load_with_test_secrets(EXAMPLE, credentials={**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN})
        output = repr(value) + json.dumps(value.redacted())
        self.assertNotIn(FAKE_HASH, output)
        self.assertNotIn(FAKE_SECRET_TOKEN, output)
        self.assertEqual(value.redacted()["api_hash"], {"length": 32})

    def test_code_repro_defaults_and_o12_keys(self):
        c=load_with_test_secrets(EXAMPLE).code_repro
        self.assertFalse(c.enabled)
        self.assertFalse(c.board.enabled)
        self.assertEqual((DEFAULT_STATUS,16,2,16384),(c.sync_status,c.sync_stale_after_h,c.max_crash_attempts,c.evidence_max_bytes))
        self.assertEqual(TARGETS,tuple(repo.name for repo in c.repos))
        self.assertEqual(GITHUB_REPOS,{repo.name:repo.github for repo in c.repos})
        self.assertEqual(ALLOWED_REFS,{repo.name:repo.ref for repo in c.repos})
        with self.assertRaises(FrozenInstanceError):
            c.board.enabled=True
        value=self.load_text(EXAMPLE.read_text(encoding='utf8') + """
[code_repro]
enabled = true
sync_status = "/var/lib/fixture/status.json"
sync_stale_after_h = 8
catalog_path = "/var/lib/fixture/catalog.json"
catalog_sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
models = ["cx/gpt-6.1-sol", "ag/gemini-3.8-flash-medium"]
model_call_timeout_s = 100
tool_call_timeout_s = 10
stall_rounds = 3
evidence_max_bytes = 8192
[code_repro.repos.be]
path = "/var/lib/fixture/be"
[code_repro.board]
enabled = true
owner = "vlink-group"
owner_type = "organization"
number = 51
field = "State"
todo = "Todo"
define = "Define"
""")
        c=value.code_repro
        self.assertTrue(c.enabled)
        self.assertEqual(("/var/lib/fixture/status.json",8,100,10,3,8192),
                         (c.sync_status,c.sync_stale_after_h,c.model_call_timeout_s,c.tool_call_timeout_s,c.stall_rounds,c.evidence_max_bytes))
        self.assertEqual("cx/gpt-6.1-sol",c.models[0])
        self.assertEqual("propose",value.assistant.authority)
        self.assertEqual(("organization",51,"State"),(c.board.owner_type,c.board.number,c.board.field))
        self.assertEqual("/var/lib/fixture/be",value.redacted()["code_repro"]["repos"]["be"]["path"])

    def test_code_repro_rejects_unknown_or_invalid_config(self):
        source=EXAMPLE.read_text(encoding='utf8')
        bad=[
            ('code_repro','enabled = 1'), ('code_repro','sync_stale_after_h = 0'),
            ('code_repro','sync_socket = "/tmp/old.socket"'), ('code_repro','sync_timeout_s = 30'),
            ('code_repro','max_crash_attempts = 3'), ('code_repro','max_crash_attempts = true'),
            ('code_repro','catalog_sha256 = "private-not-a-digest"'), ('code_repro','models = ["wrong"]'),
            ('code_repro','model_call_timeout_s = inf'), ('code_repro','tool_call_timeout_s = 0'),
            ('code_repro','evidence_max_bytes = 16385'), ('code_repro','stall_rounds = 0'),
            ('code_repro','sync_status = "relative"'), ('code_repro','repos = 5'),
            ('code_repro.repos.private','path = "/path"'), ('code_repro.repos.be','path = "relative"'),
            ('code_repro.repos.be','github = "unlisted/example"'),
            ('code_repro.repos.fe_app','ref = "refs/remotes/origin/master"'),
            ('code_repro.repos.fe_webapp','unknown = "private"'), ('code_repro.board','owner_type = "team"'),
            ('code_repro.board','number = 0'), ('code_repro.board','field = " "'),
            ('code_repro.board','todo = ""'), ('code_repro.board','define = ""'),
            ('code_repro.board','unknown = "private"'),
        ]
        for section,change in bad:
            with self.subTest(section=section,change=change), self.assertRaises(ConfigError) as caught:
                self.load_text(source+f'\n[{section}]\n{change}\n')
            self.assertNotIn("private",str(caught.exception))

    def test_optional_router_key_only_read_for_enabled_repro_and_safe_fallback(self):
        source=EXAMPLE.read_text(encoding='utf8')
        for enabled,key in ((False,FAKE_ROUTER_KEY),(True,FAKE_ROUTER_KEY),(True,None),(True,b'\x00bad')):
            with self.subTest(enabled=enabled,key_ok=key==FAKE_ROUTER_KEY), tempfile.TemporaryDirectory() as directory:
                credentials=dict(FAKE_TG_SECRETS)
                if key is not None:
                    credentials["router-key"]=key
                path=write_test_config(Path(directory)/"fixture.toml",
                    source+f'\n[code_repro]\nenabled = {str(enabled).lower()}\n',credentials=credentials)
                with patch.object(secrets_store.SecretsStore,"read",autospec=True,side_effect=secrets_store.SecretsStore.read) as read:
                    value=load_config(path,{})
                self.assertEqual(enabled,any(call.args[1]=="router-key" for call in read.call_args_list))
                self.assertEqual(FAKE_ROUTER_KEY if enabled and key==FAKE_ROUTER_KEY else None,value.assistant.router_key)
                self.assertNotIn(FAKE_ROUTER_KEY,repr(value)+json.dumps(value.redacted()))


class CLITests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("tg_triage.__main__.validate_data_directories"))
        self.enterContext(patch("tg_triage.__main__.ProcessLock", return_value=contextlib.nullcontext()))

    def test_check_config_never_prints_credentials(self):
        output, errors = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = write_test_config(Path(directory) / "config.toml", EXAMPLE.read_text(encoding="utf-8"),
                                     credentials={**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN})
            with patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                code = main(["check-config", "--config", str(path)])
        self.assertEqual(code, 0)
        self.assertNotIn(FAKE_HASH, output.getvalue() + errors.getvalue())
        self.assertNotIn(FAKE_SECRET_TOKEN, output.getvalue() + errors.getvalue())
        self.assertEqual(json.loads(output.getvalue())["api_hash"], {"length": 32})
        self.assertNotIn("key_file", json.loads(output.getvalue())["model"])

    def test_check_config_invalid_returns_nonzero_and_safe_field_message(self):
        errors = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = write_test_config(Path(directory) / "config.toml", EXAMPLE.read_text(encoding="utf-8"),
                                     credentials={})
            with patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(errors):
                code = main(["check-config", "--config", str(path)])
        self.assertEqual(code, 2)
        self.assertIn("tg-api-id: missing", errors.getvalue())

    def test_export_command_writes_owner_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            path, out = Path(directory) / "db.sqlite3", Path(directory) / "review.csv"
            store = Store(path)
            store.claim(message())
            store.finish(message(), Decision("dry_run_issue", "model", classification()))
            store.close()
            self.assertEqual(main(["export-csv", "--db", str(path), "--out", str(out)]), 0)
            self.assertTrue(out.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertIn("owner_label", out.read_text(encoding="utf-8-sig"))

    def test_dry_run_cli_does_not_construct_github(self):
        with patch("tg_triage.__main__.load_config", return_value=config()), \
                patch("tg_triage.__main__.GitHubIssues") as github, \
                patch("tg_triage.telegram_io.run", new_callable=AsyncMock) as transport:
            self.assertEqual(main(["run"]), 0)
            github.assert_not_called()
            transport.assert_awaited_once()

    def test_m9_non_rules_startup_refuses_existing_active_intent_even_when_repro_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            db=Path(directory)/'parked.sqlite3'
            store=Store(db)
            try:
                park_fixture(store,RulesPendingStore(store))
            finally:
                store.close()
            before=db.read_bytes()
            output=io.StringIO()
            with patch("tg_triage.__main__.load_config",return_value=replace(config(),db_path=str(db))), \
                    patch("tg_triage.__main__.Store") as open_store, contextlib.redirect_stderr(output):
                self.assertEqual(2,main(["run"]))
            open_store.assert_not_called()
            self.assertIn("active code-repro creation intents require rules mode",output.getvalue())
            self.assertIn("Owner",output.getvalue())
            self.assertEqual(before,db.read_bytes())

    def test_m9_non_rules_startup_allows_terminal_only_intents(self):
        for state in ('done','escalated'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                db=Path(directory)/f'{state}.sqlite3'
                store=Store(db)
                try:
                    pending=RulesPendingStore(store)
                    owner=park_fixture(store,pending)
                    posting_fixture(store,pending,owner,kind='create' if state=='done' else 'escalation')
                    finish_intent_fixture(store,pending,owner,state)
                    self.assertEqual(state,store.connection.execute('SELECT state FROM rules_creation_intents').fetchone()[0])
                finally:
                    store.close()
                output=io.StringIO()
                with patch("tg_triage.__main__.load_config",return_value=replace(config(),db_path=str(db))), \
                        patch("tg_triage.telegram_io.run",new_callable=AsyncMock) as transport, \
                        contextlib.redirect_stderr(output):
                    self.assertEqual(0,main(["run"]))
                transport.assert_awaited_once()
                self.assertNotIn("require rules mode",output.getvalue())

    def test_export_command_does_not_recover_an_inflight_message(self):
        with tempfile.TemporaryDirectory() as directory:
            path, out = Path(directory) / "db.sqlite3", Path(directory) / "review.csv"
            store = Store(path)
            try:
                store.claim(message())
                store.start_classifying(message())
                store.reserve_github_call(message(), 20)
                self.assertEqual(main(["export-csv", "--db", str(path), "--out", str(out)]), 0)
                self.assertEqual(store.get(-1001234567890, 1)["decision"], "pending")
            finally:
                store.close()

    def test_terminal_transport_failure_returns_nonzero_without_raw_exception(self):
        with patch("tg_triage.__main__.load_config", return_value=config()), \
                patch("tg_triage.telegram_io.run", new_callable=AsyncMock, side_effect=RuntimeError("ghp_TEST")), \
                self.assertLogs("tg_triage.__main__", level="ERROR") as logs:
            self.assertEqual(main(["run"]), 1)
        self.assertNotIn(FAKE_TOKEN, "\n".join(logs.output))
