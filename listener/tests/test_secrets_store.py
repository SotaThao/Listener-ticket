"""Offline cut-over and secret storage acceptance tests."""

import contextlib
import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tg_triage import admin, codex_auth, secrets_store as secrets
from tg_triage.__main__ import main
from tg_triage.codex_model import format_choice, parse_choice
from tg_triage.config import ConfigError, _secrets_paths, _validate_admin_secret_stat, load_config
from tests.helpers import (EXAMPLE, FAKE_HASH, FAKE_MODEL_KEY, FAKE_READ_TOKEN, FAKE_ROUTER_KEY,
                           FAKE_SECRET_TOKEN, FAKE_TG_SECRETS, put_test_secret, write_test_config)


SCOPE = "deepseek|https://api.deepseek.com/"
NEXT = "GH_ROTATED_FAKE_FOR_TEST_ONLY"


class SecretFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "listener.toml"
        self.directory = self.root / "secrets"
        self.audit = self.root / "logs" / "secrets-audit.log"
        self.env_file = self.root / "listener.env"
        self.source = EXAMPLE.read_text(encoding="utf-8")
        self.enterContext(patch.object(secrets, "PLATFORM", secrets.Platform(unix=False, euid=lambda: 0)))
        self.enterContext(patch.object(secrets, "DEFAULT_ENV_FILE", self.env_file))
        # SecretsStore.status() without codex= falls back to codex_auth.read_status(), whose default
        # directory (/var/lib/tg-triage-secretd) is bound at def time. Re-point it at an empty temp dir
        # so a suite run as root on a configured host (gw-01) never reads real codex state.
        self.codex_state_dir = self.root / "secretd-state-empty"
        self.enterContext(patch.object(codex_auth.read_status, "__defaults__", (self.codex_state_dir,)))
        if os.name == "posix":
            # Platform(unix=False) leaves test files in the runner's own group, while the real
            # readers (agentfleet_common read_key, config._assistant_token) still resolve
            # "tglistener" on POSIX. Map that name to the runner's group so the suite behaves
            # the same on a host that has a real tglistener group (gw-01) and one that has none.
            import grp

            real_getgrnam = grp.getgrnam
            self.enterContext(patch("grp.getgrnam", lambda name: SimpleNamespace(gr_gid=os.getegid())
                                    if name == "tglistener" else real_getgrnam(name)))
        self.store = secrets.SecretsStore(secrets.SecretPaths(self.directory, self.audit))
        self.configure()

    def configure(self, source=None, *, credentials=None):
        write_test_config(self.config, self.source if source is None else source, credentials=credentials)

    def put(self, name, value):
        return put_test_secret(self.directory, name, value)

    def invoke(self, *args, value="", env=None):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"SUDO_USER": "owner-test", **(env or {})}, clear=True), \
                patch("sys.stdin", io.StringIO(value)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main([*args, "--config", str(self.config)])
        return rc, out.getvalue(), err.getvalue()

    def install(self, name, value, *args):
        return self.invoke("secrets", "set", name, "--stdin", *args, value=value + "\n")

    def manifest(self):
        return json.loads((self.directory / "manifest.json").read_bytes())

    def audit_lines(self):
        return [json.loads(line) for line in self.audit.read_bytes().splitlines()]

    def cloud_source(self):
        return (self.source.replace('provider = "ollama"', 'provider = "deepseek"')
                .replace("think = true", "think = false")
                .replace("cloud_consent = false",
                         'cloud_consent = true\nbase_url = "https://api.deepseek.com/"'))


class CodexModelStoreTests(SecretFixture):
    def test_model_is_optional_and_kept_out_of_credential_status(self):
        name = secrets.CODEX_MODEL_NAME
        required = secrets.required_names("live", proxy=True, hosted=True, router_live=True,
                                          admin=True, app_server=True)
        self.assertNotIn(name, required)
        self.assertEqual(secrets.CATALOG[name], "Model Code Repro (App Server)")
        with self.store.writer():
            self.store.set(name, secrets.format_value(name, "gpt-6.2-astra", None), actor="test", source="ui")
            self.store.set(name, secrets.format_value(name, "gpt-6.2-sol", None), actor="test", source="ui")
        self.assertEqual(self.store.path(name).read_bytes(), b"gpt-6.2-sol\n")
        self.assertEqual(parse_choice(self.store.read(name)), ("gpt-6.2-sol", None))
        self.assertEqual(self.store.previous_choice(), ("gpt-6.2-astra", None))
        self.assertEqual(self.store.previous_model(), "gpt-6.2-astra")
        self.assertNotIn(name, {row["name"] for row in self.store.status(required, metadata_only=True)})

    def test_current_and_previous_choice_can_store_the_longest_valid_pair(self):
        name = secrets.CODEX_MODEL_NAME
        pair = ("x" * 128, "medium")
        with self.store.writer():
            self.store.set(name, secrets.format_value(name, format_choice(*pair), None), actor="test", source="ui")
            self.assertEqual(self.store.path(name).read_bytes(), b"x" * 128 + b" medium\n")
            self.assertEqual(parse_choice(self.store.read(name)), pair)
            legacy = secrets.format_value(name, format_choice("fixture-model", None), None)
            self.store.set(name, legacy, actor="test", source="ui")
            self.assertEqual(self.store.path(name).read_bytes(), b"fixture-model\n")
        self.assertEqual(self.store.previous_choice(), pair)
        self.assertEqual(self.store.previous_model(), pair[0])

    def test_model_format_rejects_unframed_or_malformed_ids(self):
        name = secrets.CODEX_MODEL_NAME
        for value in ("", "a b", "a/b", "a\n", "é", "x" * 129, "a high\n",
                      "a low ", " a low", "a  low", "a\tlow", "a LOW",
                      "a xhigh", "a max", "a ultra", "a none", "a "):
            with self.subTest(value=value), self.assertRaisesRegex(secrets.SecretError, "bad_format"):
                secrets.format_value(name, value, None)
        self.assertEqual(secrets.format_value(name, "x" * 128, None).data, b"x" * 128 + b"\n")
        for content in (
            b"x" * 128 + b" medium\n\n", b"x" * 129 + b" medium\n",
            b"model", b"model high", b"model\r\n", b"model\n\n", b"wrong/path\n", b"\xff\n",
            b"model xhigh\n", b"model max\n", b"model ultra\n", b"model none\n", b"model High\n",
            b"model  low\n", b"model\tlow\n", b" model low\n", b"model low \n", b"model \n",
        ):
            self.store.path(name).write_bytes(content)
            with self.subTest(content=content), self.assertRaisesRegex(secrets.SecretError, "bad_format"):
                self.store.read(name)

    def test_audit_records_and_exposes_only_allowed_choice_values(self):
        with self.store.writer() as fd:
            for effort in (None, "xhigh", "high"):
                self.store.audit(fd, action="set", name=secrets.CODEX_MODEL_NAME, actor="test",
                                 source="ui", restart_result="not_requested", model="fixture-model",
                                 effort=effort)
        raw = self.audit_lines()
        history = list(reversed(self.store.history()))
        for rows in (raw, history):
            self.assertEqual(["fixture-model"] * 3, [row["model"] for row in rows])
            self.assertEqual([None, None, "high"], [row.get("effort") for row in rows])
        rejected = {**raw[-1], "effort": "private-effort"}
        self.assertNotIn("effort", secrets.audit_metadata(json.dumps(rejected).encode("utf-8")))


class AuditMigrationTests(SecretFixture):
    def setUp(self):
        super().setUp()
        fixture_log = self.audit
        self.audit = self.root / "var/lib/tg-triage-audit/secrets-audit.log"
        self.legacy_audit = self.root / "var/log/tg-triage/secrets-audit.log"
        self.marker = self.directory / secrets.AUDIT_CUTOVER_MARK
        self.legacy_audit.parent.mkdir(parents=True)
        old_setting = f'audit_log = {json.dumps(fixture_log.as_posix())}'
        self.config.write_text(self.config.read_text(encoding="utf-8").replace(old_setting, ""), encoding="utf-8")
        self.enterContext(patch.object(secrets, "DEFAULT_AUDIT_LOG", self.audit))
        self.enterContext(patch.object(secrets, "LEGACY_AUDIT_LOG", self.legacy_audit))
        self.enterContext(patch.object(secrets, "_legacy_audit_reader", self.fixture_reader))
        self.enterContext(patch.object(secrets, "_legacy_audit_fingerprint", self.fixture_fingerprint))
        self.logrotate_check = self.enterContext(patch.object(secrets, "check_legacy_logrotate"))
        self.store = secrets.SecretsStore(secrets.SecretPaths(self.directory, self.audit))
        self.event_id = "3ac5b60e-86df-4092-b014-261904a16000"
        entry = {"name": "gh-token", "actor": "owner-test", "ts": "2026-12-01T01:00:00+00:00",
                 "action": "set", "source": "cli", "restart_result": "ok", "event_id": self.event_id}
        self.original = (json.dumps(entry) + "\n").encode()
        self.legacy_audit.write_bytes(self.original)

    @contextlib.contextmanager
    def fixture_reader(self, path):
        # The Linux-native tests exercise directory descriptors, DAC and O_NOFOLLOW.
        self.assertEqual(path, self.legacy_audit)
        with path.open("rb") as handle:
            yield handle, self.fixture_fingerprint(path), lambda: None

    def fixture_fingerprint(self, path):
        self.assertEqual(path, self.legacy_audit)
        try:
            return secrets._audit_fingerprint(path.lstat())
        except FileNotFoundError:
            return None

    def migrate(self, *flags):
        with patch.object(sys, "platform", "linux"):
            return self.invoke("secrets", "migrate-audit", *flags)

    def test_round_e_default_and_legacy_override_converge_but_custom_path_stays_explicit(self):
        self.assertEqual(_secrets_paths({}).audit_log, self.audit)
        self.assertEqual(_secrets_paths({"secrets": {"audit_log": self.legacy_audit.as_posix()}}).audit_log, self.audit)
        other = self.root / "custom/audit"
        self.assertEqual(_secrets_paths({"secrets": {"audit_log": other.as_posix()}}).audit_log, other)

    def test_round_g_secrets_paths_reject_traversal_and_non_absolute_paths(self):
        for key in ("dir", "audit_log"):
            for path in ("/var/lib/tg-triage-audit/../tg-triage-audit/log", "relative/log", "//var/lib/log"):
                with self.subTest(key=key, path=path), self.assertRaisesRegex(ConfigError, rf"^secrets\.{key}:"):
                    _secrets_paths({"secrets": {key: path}})

    def test_round_g_retirement_restores_writes_only_from_matching_archive_and_blocks_reappearance(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        active = self.audit.read_bytes()
        archive = self.root / "archived.audit"
        self.legacy_audit.unlink()
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_changed")
        for mismatch in (b"!" + self.original[1:], self.original + b"unconfirmed\n", self.original[:-1]):
            archive.write_bytes(mismatch)
            self.assertIn("archive does not match", self.migrate("--retire-legacy", "--archive", str(archive))[2])
            self.assertEqual(self.marker.read_bytes(), before)
            self.assertEqual(self.audit.read_bytes(), active)
        archive.write_bytes(self.original)
        self.assertEqual(self.migrate("--retire-legacy", "--archive", str(archive)),
                         (0, "secrets: legacy audit retired\n", ""))
        self.assertTrue(json.loads(self.marker.read_bytes())["retired"])
        self.assertIsNone(self.store.audit_write_block_reason())
        with self.store.writer():
            self.assertEqual(self.audit.read_bytes(), active)
        self.assertEqual(self.migrate()[0], 0)
        self.legacy_audit.write_bytes(self.original)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_reappeared")
        self.assertIn("retired legacy audit reappeared", self.migrate()[2])
        self.assertIn("retired legacy audit reappeared", self.install("gh-token", NEXT)[2])
        self.assertEqual(archive.read_bytes(), self.original)

    def test_round_g_cli_checks_logrotate_and_requires_both_retirement_flags(self):
        archive = self.root / "archive"
        for flags in (("--retire-legacy",), ("--archive", str(archive))):
            with self.subTest(flags=flags):
                self.assertIn("must be used together", self.migrate(*flags)[2])
        self.logrotate_check.assert_not_called()
        self.logrotate_check.side_effect = secrets.AuditMigrationError("secrets: logrotate covers /var/log/tg-triage")
        self.assertIn("logrotate covers", self.migrate()[2])
        self.assertFalse(self.audit.exists())
        self.assertFalse(self.marker.exists())

    def test_round_h_confirm_short_new_history_after_retirement_needs_entire_file(self):
        self.assertEqual(self.migrate()[0], 0)
        archive = self.root / "archived.audit"
        self.legacy_audit.rename(archive)
        self.assertEqual(self.migrate("--retire-legacy", "--archive", str(archive))[0], 0)
        retired = self.marker.read_bytes()
        first, last = b'{"new":1}\n', b'{"new":2}\n'
        fresh = first + last
        self.assertLess(len(fresh), len(self.original))
        self.legacy_audit.write_bytes(fresh)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_reappeared")
        self.audit.write_bytes(self.original + last)
        expected = self.audit.read_bytes()
        self.assertIn("append the entire reviewed reappeared legacy audit", self.migrate("--confirm-reconciled")[2])
        self.assertEqual(self.marker.read_bytes(), retired)
        self.assertEqual(self.audit.read_bytes(), expected)
        self.audit.write_bytes(self.original + fresh)
        self.assertEqual(self.migrate("--confirm-reconciled"), (0, "secrets: audit ready\n", ""))
        self.assertIsNone(self.store.audit_write_block_reason())
        self.assertEqual(self.audit.read_bytes(), self.original + fresh)
        receipt = json.loads(self.marker.read_bytes())
        self.assertNotIn("retired", receipt)
        self.assertEqual(receipt["legacy_sha256"], hashlib.sha256(fresh).hexdigest())

    def test_round_i_confirm_rejects_double_append_with_or_without_ids(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        for suffix in (b'{"event_id":"3ac5b60e-86df-4092-b014-261904a16001"}\n', b'{"actor":"phase-one"}\n'):
            with self.subTest(has_id=b"event_id" in suffix):
                legacy = self.original + suffix
                active = legacy + suffix
                with self.store.writer_lock():
                    self.legacy_audit.write_bytes(legacy)
                    self.audit.write_bytes(active)
                self.assertEqual(self.migrate("--confirm-reconciled"), (
                    2, "", "ConfigError: secrets: reviewed rows already present earlier in the active audit; do not append twice\n"))
                self.assertEqual(self.marker.read_bytes(), before)
                self.assertEqual(self.audit.read_bytes(), active)
                self.assertEqual(self.legacy_audit.read_bytes(), legacy)

    def test_round_i_confirm_rejects_reappended_retired_prefix_and_accepts_suffix_only(self):
        self.assertEqual(self.migrate()[0], 0)
        archive = self.root / "archived.audit"
        self.legacy_audit.rename(archive)
        self.assertEqual(self.migrate("--retire-legacy", "--archive", str(archive))[0], 0)
        before = self.marker.read_bytes()
        suffix = b'{"event_id":"3ac5b60e-86df-4092-b014-261904a16001"}\n'
        legacy = self.original + suffix
        pre_append = self.original + b'{"active_only":true}\n'
        with self.store.writer_lock():
            self.legacy_audit.write_bytes(legacy)
            self.audit.write_bytes(pre_append + legacy)
        rc, _, err = self.migrate("--confirm-reconciled")
        self.assertEqual(rc, 2)
        self.assertIn("reviewed rows already present earlier in the active audit", err)
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertEqual(self.audit.read_bytes(), pre_append + legacy)
        self.assertEqual(self.legacy_audit.read_bytes(), legacy)
        with self.store.writer_lock():
            self.audit.write_bytes(pre_append + suffix)
        self.assertEqual(self.migrate("--confirm-reconciled"), (0, "secrets: audit ready\n", ""))
        self.assertEqual(self.audit.read_bytes(), pre_append + suffix)
        self.assertIsNone(self.store.audit_write_block_reason())

    def test_round_i_confirm_accepts_single_append_adjacent_to_original_retired_prefix(self):
        self.assertEqual(self.migrate()[0], 0)
        archive = self.root / "archived.audit"
        self.legacy_audit.rename(archive)
        self.assertEqual(self.migrate("--retire-legacy", "--archive", str(archive))[0], 0)
        # The previous prefix is still at the end of active, but was not appended twice.
        suffix = b'{"event_id":"3ac5b60e-86df-4092-b014-261904a16001"}\n{"actor":"phase-one"}\n'
        with self.store.writer_lock():
            self.legacy_audit.write_bytes(self.original + suffix)
            with self.audit.open("ab") as active:
                active.write(suffix)
        self.assertEqual(self.migrate("--confirm-reconciled"), (0, "secrets: audit ready\n", ""))
        self.assertEqual(self.audit.read_bytes(), self.original + suffix)
        self.assertIsNone(self.store.audit_write_block_reason())

    def test_round_i_confirm_checks_all_batches_and_matches_event_id_not_payload(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        # The conflicting ID is in the second batch and several MB before the reviewed block.
        later = b'{"name":"other","actor":"active-only"}\n' * 100_000
        suffix = b'{"old":1}\n{"old":2}\n' + json.dumps({"event_id": self.event_id, "actor": "different"}).encode() + b"\n"
        active = self.original + later + suffix
        with self.store.writer_lock():
            self.legacy_audit.write_bytes(self.original + suffix)
            self.audit.write_bytes(active)
        with patch.object(secrets, "_AUDIT_RECONCILE_BATCH", 2):
            rc, _, err = self.migrate("--confirm-reconciled")
        self.assertEqual(rc, 2)
        self.assertIn("reviewed rows already present earlier in the active audit", err)
        self.assertNotIn(self.event_id, err)
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertEqual(self.audit.read_bytes(), active)

    def test_round_i_confirm_refuses_oversized_row_with_fixed_diagnostic(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        oversized = b"PRIVATE_SENTINEL" * secrets._AUDIT_LINE + b"\n"
        active = self.original + oversized
        with self.store.writer_lock():
            self.legacy_audit.write_bytes(active)
            self.audit.write_bytes(active)
        self.assertEqual(self.migrate("--confirm-reconciled"), (
            2, "", "ConfigError: secrets: cannot verify reconciliation with an oversized or incomplete audit row\n"))
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertEqual(self.audit.read_bytes(), active)

    def test_round_g_oserror_is_unsafe_not_append_only_change(self):
        self.assertEqual(self.migrate()[0], 0)
        with patch.object(secrets, "_legacy_audit_fingerprint", side_effect=PermissionError("PRIVATE_SENTINEL")):
            self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_unsafe")
            rc, out, err = self.migrate("--confirm-reconciled")
            self.assertEqual((rc, out, err),
                             (2, "", "ConfigError: " + secrets.AUDIT_BLOCK_MESSAGES["audit_legacy_unsafe"] + "\n"))


    def test_round_f_ordinary_writers_fail_until_explicit_migration_and_history_continues(self):
        self.assertFalse(self.audit.parent.exists())
        self.assertEqual(self.store.audit_write_block_reason(), "audit_migration_required")
        legacy_info = self.legacy_audit.stat()
        error = "ConfigError: " + secrets.AUDIT_BLOCK_MESSAGES["audit_migration_required"] + "\n"
        with patch.object(secrets, "_legacy_audit_reader", side_effect=AssertionError("ordinary writer imported audit")), \
                patch("tg_triage.__main__._input_secret", side_effect=AssertionError("prompted before the gate")):
            for args in (("set", "gh-token"), ("rollback", "gh-token"), ("migrate", "--apply")):
                with self.subTest(args=args):
                    self.assertEqual(self.invoke("secrets", *args), (2, "", error))
            with self.assertRaisesRegex(secrets.AuditMigrationError, "run sudo .*migrate-audit"), self.store.writer():
                self.fail("writer opened before explicit audit migration")
        self.assertFalse(self.audit.exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.migrate(), (0, "secrets: audit ready\n", ""))
        self.assertEqual(self.audit.read_bytes(), self.original)
        self.assertTrue(self.marker.is_file())
        self.assertIsNone(self.store.audit_write_block_reason())
        self.assertEqual(json.loads(self.marker.read_bytes()), {
            "version": 1, "legacy": list(secrets._audit_fingerprint(legacy_info)),
            "legacy_sha256": hashlib.sha256(self.original).hexdigest()})
        self.assertNotEqual(self.audit.stat().st_ino, legacy_info.st_ino)
        with patch.object(secrets, "_legacy_audit_reader", side_effect=AssertionError("re-imported legacy audit")):
            self.assertEqual(self.install("gh-token", NEXT), (0, "gh-token: OK\n", ""))
        self.assertTrue(self.audit.read_bytes().startswith(self.original))
        entries = self.store.history()
        self.assertEqual([entry["result"] for entry in entries], ["saved_next_start", "ok_restarted"])
        self.assertEqual(self.audit_lines()[0]["event_id"], self.event_id)
        self.assertEqual(self.legacy_audit.read_bytes(), self.original)
        self.assertEqual(self.legacy_audit.stat().st_mtime_ns, legacy_info.st_mtime_ns)

    def test_round_e_explicit_migration_is_idempotent_and_conflict_never_overwrites(self):
        self.assertEqual(self.migrate(), (0, "secrets: audit ready\n", ""))
        inode = self.audit.stat().st_ino
        self.assertEqual(self.migrate(), (0, "secrets: audit ready\n", ""))
        self.assertEqual(self.audit.stat().st_ino, inode)
        self.assertEqual(self.audit.read_bytes(), self.original)
        different = b"DIFFERENT_AUDIT_SENTINEL\n"
        self.audit.write_bytes(different)
        self.marker.write_bytes(b"")  # The empty receipt from Round E must not authorize writes.
        expected = (2, "", "ConfigError: secrets: audit destination differs from the legacy log or is not empty\n")
        self.assertEqual(self.migrate(), expected)
        with self.assertRaisesRegex(secrets.AuditMigrationError, "audit not initialized"), self.store.writer():
            self.fail("writer opened an unrelated audit")
        self.assertEqual(self.audit.read_bytes(), different)
        self.assertEqual(self.legacy_audit.read_bytes(), self.original)
        self.assertEqual(self.marker.read_bytes(), b"")
        self.assertEqual(self.store.audit_write_block_reason(), "audit_migration_required")
        self.audit.write_bytes(self.original)
        self.assertEqual(self.migrate()[0], 0)
        self.assertIsNone(self.store.audit_write_block_reason())
        self.assertEqual(self.audit.stat().st_ino, inode)

    def test_round_e_failed_copy_leaves_no_destination_and_fresh_install_works(self):
        def fail_after_write(_source, target, _limit):
            target.write(b"partial")
            raise OSError("AUDIT_COPY_SENTINEL")

        with patch.object(secrets.shutil, "copyfileobj", side_effect=fail_after_write):
            self.assertEqual(self.migrate(), (2, "", "ConfigError: secrets: local file operation failed\n"))
        self.assertFalse(self.marker.exists())
        self.assertEqual(list(self.audit.parent.iterdir()), [])
        self.assertEqual(self.legacy_audit.read_bytes(), self.original)
        self.legacy_audit.unlink()
        self.assertIn("legacy audit missing or unreadable", self.migrate()[2])
        self.assertFalse(self.audit.exists())
        self.audit.write_bytes(b"unknown previous data\n")
        self.assertIn("destination differs", self.migrate("--no-legacy")[2])
        self.assertFalse(self.marker.exists())
        self.audit.write_bytes(b"")
        self.assertEqual(self.migrate("--no-legacy"), (0, "secrets: audit ready\n", ""))
        self.assertEqual(self.audit.read_bytes(), b"")
        self.assertIsNone(json.loads(self.marker.read_bytes())["legacy"])

    def test_round_f_legacy_change_blocks_all_writers_and_confirmation_does_not_append(self):
        self.assertIn("--no-legacy refused", self.migrate("--no-legacy")[2])
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.migrate()[0], 0)
        marker = self.marker.read_bytes()
        self.assertEqual(self.install("gh-token", NEXT)[0], 0)
        active = self.audit.read_bytes()
        self.assertEqual(self.migrate()[0], 0, "a repeat does not compare the active audit's legitimate tail")
        late = b'{"late":"old writer"}\n'
        self.legacy_audit.write_bytes(self.original + late)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_changed")
        with patch.object(secrets, "_legacy_audit_reader", side_effect=AssertionError("ordinary writer opened legacy")):
            self.assertIn("legacy audit changed", self.install("gh-token", NEXT)[2])
            with self.assertRaisesRegex(secrets.AuditMigrationError, "legacy audit changed"), self.store.writer():
                self.fail("writer opened after the legacy log changed")
        self.assertIn("legacy audit changed", self.migrate()[2])
        self.assertIn("append the reviewed legacy audit suffix", self.migrate("--confirm-reconciled")[2])
        self.assertEqual(self.audit.read_bytes(), active)
        self.assertEqual(self.marker.read_bytes(), marker)
        self.audit.write_bytes(active + late)  # In the runbook, Owner appends under writer_lock.
        self.assertEqual(self.migrate("--confirm-reconciled"), (0, "secrets: audit ready\n", ""))
        self.assertEqual(self.audit.read_bytes(), active + late)
        self.assertIsNone(self.store.audit_write_block_reason())
        self.assertEqual(self.legacy_audit.read_bytes(), self.original + late)
        # A second rollback must work even though old and new appends are now interleaved.
        another = b'{"late":"second rollback"}\n'
        self.legacy_audit.write_bytes(self.original + late + another)
        self.audit.write_bytes(active + late + another)
        self.assertEqual(self.migrate("--confirm-reconciled")[0], 0)
        self.assertEqual(self.audit.read_bytes(), active + late + another)
        self.assertIsNone(self.store.audit_write_block_reason())
        # Matching sizes and an apparent suffix are not enough if old bytes were rewritten.
        self.legacy_audit.write_bytes(b"!" + self.original[1:] + late + another)
        self.assertIn("not an append-only continuation", self.migrate("--confirm-reconciled")[2])

    def test_round_e_publish_cannot_overwrite_a_destination_that_appears_during_copy(self):
        native_link = os.link
        competing = b"existing destination must remain\n"

        def publish(source, destination, *, follow_symlinks):
            self.assertFalse(follow_symlinks)
            self.assertEqual(Path(source).read_bytes(), self.original)
            destination.write_bytes(competing)
            return native_link(source, destination, follow_symlinks=follow_symlinks)

        with patch.object(secrets.os, "link", side_effect=publish):
            self.assertEqual(self.migrate(), (2, "", "ConfigError: secrets: local file operation failed\n"))
        self.assertFalse(self.marker.exists())
        self.assertEqual(list(self.audit.parent.iterdir()), [self.audit])
        self.assertEqual(self.audit.read_bytes(), competing)
        self.assertEqual(self.legacy_audit.read_bytes(), self.original)

    def test_round_e_missing_active_log_after_cutover_is_not_reimported(self):
        self.assertEqual(self.migrate()[0], 0)
        self.audit.unlink()
        rc, out, err = self.migrate()
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("migrated audit is missing", err)
        self.assertFalse(self.audit.exists())
        with patch.object(secrets, "_legacy_audit_reader", side_effect=AssertionError("re-imported legacy audit")):
            with self.store.writer():
                self.assertEqual(self.audit.read_bytes(), b"")
        self.assertEqual(self.legacy_audit.read_bytes(), self.original)

    def test_round_e_migration_rejects_nonroot_before_touching_audit(self):
        with patch.object(secrets, "PLATFORM", secrets.Platform(unix=False, euid=lambda: 1000)):
            self.assertEqual(self.migrate(), (2, "", "ConfigError: secrets: run write commands with sudo\n"))
        self.assertFalse(self.audit.parent.exists())
        self.assertFalse(self.marker.exists())


class AuditLogrotateTests(unittest.TestCase):
    def test_round_g_logrotate_debug_detects_directory_and_glob_even_when_log_is_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "logrotate.conf"
            config.touch()
            with patch.object(secrets, "LOGROTATE_CONFIG", config), patch.object(secrets.subprocess, "run") as run:
                for rule in ("/var/log/tg-triage/secrets-audit.log", "/var/log/tg-triage/*", "/var/log/*/*.log"):
                    with self.subTest(rule=rule):
                        run.return_value = SimpleNamespace(stderr=f"rotating pattern: {rule} daily\n", stdout="")
                        with self.assertRaisesRegex(secrets.AuditMigrationError, "logrotate covers"):
                            secrets.check_legacy_logrotate()
                self.assertEqual(run.call_args.args[0], [
                    "/usr/sbin/logrotate", "--debug", "--state", "/dev/null", str(config)])
                self.assertTrue(run.call_args.kwargs["check"])
                run.return_value = SimpleNamespace(stderr="rotating pattern: /var/log/tg-triage-other/*.log daily\n", stdout="")
                secrets.check_legacy_logrotate()
                run.side_effect = subprocess.CalledProcessError(1, [], stderr="PRIVATE_SENTINEL")
                with self.assertRaisesRegex(secrets.AuditMigrationError, "^secrets: cannot verify logrotate rules"):
                    secrets.check_legacy_logrotate()


class CutoverTests(SecretFixture):
    def test_ac1_new_files_only_and_every_old_declaration_warns(self):
        old_path = self.root / "must-not-read"
        source = (self.cloud_source().replace("[model]\n", f"[model]\nkey_file = {json.dumps(old_path.as_posix())}\n")
                  .replace("[assistant]\n", "[assistant]\nenabled = true\nmode = \"live\"\n"
                           "router_key_file = false\ngithub_token_file = 12\n")
                  .replace('host = ""', 'host = "proxy.invalid"') + "\n[admin]\npassword_hash_file = false\n"
                  + "\n[code_repro]\nenabled = true\n")
        self.configure(source, credentials={
            **FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN, "tg-proxy-secret": "PROXY_FAKE_TEST_ONLY",
            "router-key": FAKE_ROUTER_KEY, "assistant-github-token": FAKE_READ_TOKEN,
            "model-key.json": json.dumps({"scope": SCOPE, "key": FAKE_MODEL_KEY}),
            "admin-password": admin._encode_password_hash("ADMIN_FAKE_TEST_ONLY"),
        })
        env = {"GH_REPO": "sandbox/triage", "TG_TRIAGE_MODE": "live", "GH_TOKEN": "OLD_TOKEN_FAKE_ONLY",
               "TG_API_ID": "678901", "TG_API_HASH": "f" * 32, "TG_PROXY_SECRET": "OLD_PROXY_FAKE_ONLY",
               "AGENTFLEET_KEY_SCOPE": "LEGACY_SCOPE_FAKE_ONLY", "AGENTFLEET_API_KEY": "LEGACY_MODEL_FAKE_ONLY"}
        settings = load_config(self.config, env, include_admin=True)
        self.assertEqual((settings.api_id, settings.api_hash, settings.telegram.proxy.secret),
                         (123, FAKE_HASH, "PROXY_FAKE_TEST_ONLY"))
        self.assertEqual((settings.mode, settings.gh_repo, settings.gh_token),
                         ("live", "sandbox/triage", FAKE_SECRET_TOKEN))
        self.assertEqual((settings.assistant.router_key, settings.assistant.github_token),
                         (FAKE_ROUTER_KEY, FAKE_READ_TOKEN))
        self.assertEqual(Path(settings.model.key_file), self.directory / "model-key.json")
        self.assertEqual(settings.admin.password_hash_file, self.directory / "admin-password")
        rc, out, err = self.invoke("check-config", env=env)
        self.assertEqual(rc, 0, err)
        warnings = {line.split(": ")[1] for line in err.splitlines() if line.startswith("WARNING: ")}
        self.assertEqual(warnings, {*secrets.LEGACY_ENV, *secrets.MODEL_ENV_OVERRIDES,
                                   *(f"{table}.{key}" for table, key in secrets.LEGACY_TOML)})
        self.assertEqual(json.loads(out)["api_id"], {"length": 3})
        self.assertNotIn("key_file", json.loads(out)["model"])
        for value in (FAKE_HASH, FAKE_SECRET_TOKEN, FAKE_READ_TOKEN, FAKE_ROUTER_KEY, FAKE_MODEL_KEY,
                      env["GH_TOKEN"], env["TG_PROXY_SECRET"], env["AGENTFLEET_KEY_SCOPE"],
                      env["AGENTFLEET_API_KEY"], old_path.as_posix()):
            self.assertNotIn(value, out + err)

    def test_ac2_missing_and_bad_format_return_safe_exit_2(self):
        (self.directory / "tg-api-id").unlink()
        rc, out, err = self.invoke("check-config", env={"TG_API_ID": "123"})
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("tg-api-id: missing", err)
        self.assertIn("secrets migrate", err)
        self.put("tg-api-id", "123")
        self.put("tg-api-hash", "HASH_FAKE_BUT_MALFORMED")
        self.assertEqual(self.invoke("check-config"), (2, "", "ConfigError: tg-api-hash: bad_format\n"))

    def test_validate_only_checks_schema_without_touching_keys(self):
        self.configure(self.cloud_source() + "\n[admin]\n", credentials={})
        with patch.object(secrets.SecretsStore, "read", side_effect=AssertionError("credential read")):
            settings = load_config(self.config, {"TG_TRIAGE_MODE": "bad"}, validate_only=True, include_admin=True)
        self.assertEqual(settings.mode, "dry-run")
        self.assertTrue({"model-key.json", "admin-password"} <= settings.required_secrets)

    def test_model_scope_is_exact_and_an_env_key_cannot_rescue_a_mismatch(self):
        self.configure(self.cloud_source())
        self.put("model-key.json", json.dumps({"scope": SCOPE.rstrip("/"), "key": FAKE_MODEL_KEY}))
        with patch.dict(os.environ, {"AGENTFLEET_KEY_SCOPE": SCOPE, "AGENTFLEET_API_KEY": "MODEL_ENV_FAKE_ONLY"}):
            with self.assertRaisesRegex(ConfigError, "^model-key.json: bad_format$"):
                load_config(self.config)
        self.assertEqual(self.install("model-key.json", FAKE_MODEL_KEY)[0], 0)
        self.assertEqual(json.loads((self.directory / "model-key.json").read_bytes()),
                         {"scope": SCOPE, "key": FAKE_MODEL_KEY})

    def test_ac5_plan_read_only_apply_copies_eight_without_deleting_legacy(self):
        env_path = self.root / "legacy.env"
        env_path.write_text(f'GH_TOKEN="{FAKE_SECRET_TOKEN}"\nTG_API_ID=123\nTG_API_HASH={FAKE_HASH}\n'
                            "TG_PROXY_SECRET=PROXY_FAKE_TEST_ONLY\nGH_REPO=sandbox/triage\n", encoding="utf-8")
        old_values = {
            "model-key.json": json.dumps({"scope": SCOPE, "key": FAKE_MODEL_KEY}),
            "router-key": FAKE_ROUTER_KEY, "assistant-github-token": FAKE_READ_TOKEN,
            "admin-password": admin._encode_password_hash("ADMIN_FAKE_TEST_ONLY"),
        }
        old = {name: put_test_secret(self.root / "legacy", name, value) for name, value in old_values.items()}
        source = self.cloud_source() + "\n[admin]\n"
        for (table, key), name in secrets.LEGACY_TOML.items():
            source = source.replace(f"[{table}]\n", f"[{table}]\n{key} = {json.dumps(old[name].as_posix())}\n")
        for file in self.directory.iterdir():
            file.unlink()
        self.directory.rmdir()
        self.configure(source, credentials={})
        before = {file: file.read_bytes() for file in (env_path, *old.values())}
        args = ("secrets", "migrate", "--env-file", str(env_path))
        rc, plan, err = self.invoke(*args)
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.directory.exists())
        self.assertFalse(self.audit.exists())
        # The App Server account and model have no legacy credential sources.
        files = set(secrets.CATALOG) - {secrets.CODEX_NAME, secrets.CODEX_MODEL_NAME}
        for name in files:
            self.assertRegex(plan, rf"(?m)^  {name} [0-9]+$")
        for file in old.values():
            self.assertIn(str(file), plan)
        self.assertIn("GH_TOKEN", plan)
        self.assertNotIn("GH_REPO", plan)
        for value in (FAKE_HASH, FAKE_SECRET_TOKEN, FAKE_READ_TOKEN, FAKE_MODEL_KEY, FAKE_ROUTER_KEY,
                      "PROXY_FAKE_TEST_ONLY", "scrypt$"):
            self.assertNotIn(value, plan + err)
        self.assertEqual(self.invoke(*args, "--apply")[0], 0)
        self.assertEqual(set(self.manifest()), files)
        self.assertEqual({row["name"] for row in self.audit_lines()}, files)
        self.assertEqual({row["source"] for row in self.audit_lines()}, {"migrate"})
        self.assertEqual((self.directory / "admin-password").read_bytes(), before[old["admin-password"]])
        self.assertEqual({file: file.read_bytes() for file in before}, before)
        self.put("gh-token", NEXT)
        self.assertEqual(self.invoke(*args, "--apply")[0], 0)
        self.assertEqual(self.store.read("gh-token"), NEXT)

    def test_migrate_skips_mismatched_model_scope_only_when_optional(self):
        old_model = put_test_secret(self.root / "legacy", "model-key.json",
                                    json.dumps({"scope": "openai|https://api.openai.com/v1",
                                                "key": FAKE_MODEL_KEY}))
        before = old_model.read_bytes()
        self.env_file.write_text(f"TG_API_ID=321\nTG_API_HASH={FAKE_HASH}\n"
                                 "TG_PROXY_SECRET='UNTERMINATED_PROXY_FAKE_ONLY\n", encoding="utf-8")
        for name in FAKE_TG_SECRETS:
            (self.directory / name).unlink()
        legacy = f"[model]\nkey_file = {json.dumps(old_model.as_posix())}\n"
        self.configure(self.source.replace("[model]\n", legacy), credentials={})
        rc, plan, err = self.invoke("secrets", "migrate")
        self.assertEqual((rc, err), (0, ""))
        for name in ("model-key.json", "tg-proxy-secret"):
            self.assertIn(f"WARNING: {name}: bad_format", plan)
        self.assertIn("tg-api-id 3", plan)
        self.assertNotIn(FAKE_MODEL_KEY, plan)
        self.assertNotIn("UNTERMINATED_PROXY_FAKE_ONLY", plan)
        self.assertFalse((self.directory / "tg-api-id").exists())
        self.assertEqual(self.invoke("secrets", "migrate", "--apply")[0], 0)
        self.assertEqual(self.store.read("tg-api-id"), "321")
        self.assertFalse((self.directory / "model-key.json").exists())
        self.assertEqual(old_model.read_bytes(), before)

        self.configure(self.cloud_source().replace("[model]\n", legacy), credentials={})
        audit_before = self.audit.read_bytes()
        self.assertEqual(self.invoke("secrets", "migrate", "--apply"),
                         (2, "", "ConfigError: model-key.json: bad_format\n"))
        self.assertEqual(self.audit.read_bytes(), audit_before)

    def test_migrate_uses_env_file_mode_to_classify_an_unusable_gh_source(self):
        self.env_file.write_text("GH_REPO=sandbox/triage\nTG_TRIAGE_MODE=live\nGH_TOKEN=FAKE\n",
                                 encoding="utf-8")
        self.assertEqual(self.invoke("secrets", "migrate", "--apply"),
                         (2, "", "ConfigError: gh-token: bad_format\n"))
        self.assertFalse(self.audit.exists())
        rc, plan, err = self.invoke("secrets", "migrate", env={"TG_TRIAGE_MODE": "dry-run"})
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("WARNING: gh-token: bad_format", plan)


class StorageTests(SecretFixture):
    def test_round_c_audit_rejects_unknown_codes_without_leaking_values(self):
        with self.store.writer() as fd:
            common = {"action": "set", "name": "gh-token", "actor": "owner", "source": "cli"}
            for invalid in ({"restart_result": NEXT}, {"restart_result": "ok", "outcome": NEXT}):
                with self.subTest(fields=tuple(invalid)):
                    with self.assertRaises(secrets.AuditError) as raised:
                        self.store.audit(fd, **common, **invalid)
                    self.assertFalse(raised.exception.uncertain)
                    self.assertNotIn(NEXT, str(raised.exception))
            self.assertEqual(self.audit.read_bytes(), b"")

    def test_ac3_set_audits_only_metadata_and_rollback_swaps_one_previous_copy(self):
        self.assertEqual(self.install("gh-token", FAKE_SECRET_TOKEN, "--expires", "2026-12-03")[0], 0)
        self.assertEqual(self.install("gh-token", NEXT + "\nline ignored")[0], 0)
        previous = self.directory / ".prev" / "gh-token"
        self.assertEqual(self.store.read("gh-token"), NEXT)
        self.assertEqual(previous.read_text().strip(), FAKE_SECRET_TOKEN)
        fields = self.manifest()["gh-token"]
        self.assertEqual(set(fields), {"updated_at", "updated_by", "length", "source", "expires_at"})
        self.assertEqual((fields["updated_by"], fields["length"], fields["source"]), ("owner-test", len(NEXT), "cli"))
        self.assertEqual(self.invoke("secrets", "rollback", "gh-token")[0], 0)
        self.assertEqual(self.store.read("gh-token"), FAKE_SECRET_TOKEN)
        self.assertEqual(previous.read_text().strip(), NEXT)
        self.assertEqual(self.manifest()["gh-token"]["expires_at"], "2026-12-03")
        rows = self.audit_lines()
        self.assertEqual([row["action"] for row in rows], ["set", "set", "rollback"])
        self.assertEqual(set(rows[0]), {"ts", "action", "name", "actor", "source", "length", "restart_result",
                                        "event_id", "outcome"})
        self.assertEqual(len({row["event_id"] for row in rows}), 3)
        self.assertEqual({row["actor"] for row in rows}, {"owner-test"})
        combined = (self.directory / "manifest.json").read_bytes() + self.audit.read_bytes()
        self.assertNotIn(NEXT.encode(), combined)
        self.assertNotIn(FAKE_SECRET_TOKEN.encode(), combined)
        self.assertFalse(list(self.directory.rglob(".tmp-*")))

    def test_ac3_fsync_chown_chmod_same_directory_before_replace(self):
        events = []
        target = self.put("gh-token", FAKE_SECRET_TOKEN)
        old = target.read_bytes()
        real_replace = os.replace

        def chown(path, uid, gid):
            self.assertEqual((path.parent, uid, gid), (target.parent, 0, 314))
            self.assertNotEqual(path, target)
            self.assertEqual(target.read_bytes(), old)
            events.append("chown")

        def chmod(fd, mode):
            self.assertEqual(mode, 0o640)
            events.append("chmod")

        def rename(path, destination):
            self.assertEqual((path.parent, destination), (target.parent, target))
            events.append("replace")
            real_replace(path, destination)

        platform = secrets.Platform(unix=True, group_id=lambda: 314, chown=chown, fchmod=chmod)
        with patch.object(secrets.os, "fsync", side_effect=lambda fd: events.append("fsync")), \
                patch.object(secrets.os, "replace", side_effect=rename):
            secrets.SecretsStore(self.store.paths, platform=platform)._atomic(target, NEXT.encode(), private=False)
        self.assertEqual(events[:5], ["fsync", "chown", "chmod", "fsync", "replace"])
        self.assertEqual(target.read_bytes(), NEXT.encode())

    def test_permission_policy_and_type_errors_keep_safe_kinds(self):
        platform = secrets.Platform(unix=True, group_id=lambda: 42)
        for mode, gid, error in ((stat.S_IFREG | 0o600, 9, None), (stat.S_IFREG | 0o640, 42, None),
                                 (stat.S_IFREG | 0o640, 9, "bad_owner"), (stat.S_IFREG | 0o644, 42, "bad_mode"),
                                 (stat.S_IFREG | 0o660, 42, "bad_mode"), (stat.S_IFDIR | 0o640, 42, "bad_mode")):
            with self.subTest(mode=mode, gid=gid):
                info = SimpleNamespace(st_mode=mode, st_gid=gid)
                if error:
                    with self.assertRaisesRegex(secrets.SecretError, f"^gh-token: {error}$"):
                        _validate_admin_secret_stat(info, name="gh-token", platform=platform)
                else:
                    _validate_admin_secret_stat(info, name="gh-token", platform=platform)

    def test_admin_password_overwrite_reuses_scrypt(self):
        name = "admin-password"
        for password in ("ADMIN_OLD_FAKE_TEST_ONLY", "ADMIN_NEW_FAKE_TEST_ONLY"):
            self.assertEqual(self.install(name, password)[0], 0)
        for path, password in ((self.directory / name, "ADMIN_NEW_FAKE_TEST_ONLY"),
                               (self.directory / ".prev" / name, "ADMIN_OLD_FAKE_TEST_ONLY")):
            salt, n, r, p, digest = admin._read_password_hash(path)
            self.assertEqual(admin._scrypt(password.encode(), salt, n, r, p), digest)
            self.assertNotIn(password.encode(), path.read_bytes() + self.audit.read_bytes())

    def test_rollback_may_restore_a_token_equal_to_the_other_github_token(self):
        # Owner decision 2026-11-27: gh-token and assistant-github-token may share one value.
        self.assertEqual(self.install("gh-token", FAKE_SECRET_TOKEN)[0], 0)
        self.assertEqual(self.install("gh-token", NEXT)[0], 0)
        self.assertEqual(self.install("assistant-github-token", FAKE_SECRET_TOKEN)[0], 0)
        rc, _, err = self.invoke("secrets", "rollback", "gh-token")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(self.store.read("gh-token"), FAKE_SECRET_TOKEN)
        self.assertEqual(self.store.read("assistant-github-token"), FAKE_SECRET_TOKEN)

    def test_migrate_strips_whitespace_around_legacy_keys_but_secrets_dir_stays_strict(self):
        # gw-01 case 2026-11-27: the old router key file was " <key>\n"; the old loader stripped it.
        env_path = self.root / "legacy.env"
        env_path.write_text(f'GH_TOKEN="  {FAKE_SECRET_TOKEN} "\nTG_API_HASH=" {FAKE_HASH}"\n', encoding="utf-8")
        legacy = {"router-key": FAKE_ROUTER_KEY, "assistant-github-token": FAKE_READ_TOKEN}
        old = {name: put_test_secret(self.root / "legacy", name, value) for name, value in legacy.items()}
        for name, path in old.items():
            with open(path, "r+b") as stream:  # Same file, so owner and mode are unchanged.
                stream.write(f" \t{legacy[name]}  \n".encode())
                stream.truncate()
        source = self.source
        for (table, key), name in secrets.LEGACY_TOML.items():
            if name in old:
                source = source.replace(f"[{table}]\n", f"[{table}]\n{key} = {json.dumps(old[name].as_posix())}\n")
        self.assertNotEqual(source, self.source)
        for file in self.directory.iterdir():
            file.unlink()
        self.directory.rmdir()
        self.configure(source, credentials={})
        rc, plan, err = self.invoke("secrets", "migrate", "--env-file", str(env_path), "--apply")
        self.assertEqual((rc, err), (0, ""))
        self.assertRegex(plan, rf"(?m)^  router-key {len(FAKE_ROUTER_KEY)}$")
        self.assertEqual(self.store.read("router-key"), FAKE_ROUTER_KEY)
        self.assertEqual(self.store.read("assistant-github-token"), FAKE_READ_TOKEN)
        self.assertEqual(self.store.read("gh-token"), FAKE_SECRET_TOKEN)
        self.assertEqual(self.store.read("tg-api-hash"), FAKE_HASH)
        for value in (FAKE_ROUTER_KEY, FAKE_READ_TOKEN, FAKE_SECRET_TOKEN, FAKE_HASH):
            self.assertNotIn(value, plan + err)
        # Strictness after cut-over is unchanged: a padded file in the secrets dir is rejected.
        self.put("router-key", " " + FAKE_ROUTER_KEY)
        with self.assertRaisesRegex(secrets.SecretError, "^router-key: bad_format$"):
            self.store.read("router-key")

    def test_migrate_copies_a_github_token_shared_by_env_and_assistant_file(self):
        # gw-01 case 2026-11-27: GH_TOKEN and [assistant] github_token_file hold the same value.
        env_path = self.root / "legacy.env"
        env_path.write_text(f'GH_TOKEN="{FAKE_SECRET_TOKEN}"\n', encoding="utf-8")
        old = put_test_secret(self.root / "legacy", "assistant-github-token", FAKE_SECRET_TOKEN)
        source = self.source.replace("[assistant]\n", f"[assistant]\ngithub_token_file = {json.dumps(old.as_posix())}\n")
        self.assertNotEqual(source, self.source)
        for file in self.directory.iterdir():
            file.unlink()
        self.directory.rmdir()
        self.configure(source, credentials={})
        rc, _, err = self.invoke("secrets", "migrate", "--env-file", str(env_path), "--apply")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(self.store.read("gh-token"), FAKE_SECRET_TOKEN)
        self.assertEqual(self.store.read("assistant-github-token"), FAKE_SECRET_TOKEN)
        self.assertEqual(old.read_text(encoding="utf-8").strip(), FAKE_SECRET_TOKEN)

    def test_github_tokens_may_be_shared_and_invalid_shapes_are_rejected(self):
        self.put("gh-token", FAKE_SECRET_TOKEN)
        rc, _, err = self.install("assistant-github-token", FAKE_SECRET_TOKEN)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(self.store.read("assistant-github-token"), FAKE_SECRET_TOKEN)
        config = load_config(self.config, {})
        self.assertEqual(config.assistant.github_token, config.gh_token)
        for name, bad in (("gh-token", "NO"), ("assistant-github-token", "FAKE TOKEN WITH SPACES HERE"),
                          ("tg-api-id", "-1"), ("tg-api-id", "0"), ("tg-api-hash", "g" * 32),
                          ("tg-proxy-secret", "FAKE\tPROXY"), ("router-key", "\x00FAKE"),
                          ("model-key.json", ""), ("admin-password", "")):
            with self.subTest(name=name), self.assertRaisesRegex(secrets.SecretError, f"^{name}: bad_format$"):
                secrets.format_value(name, bad, SCOPE)
