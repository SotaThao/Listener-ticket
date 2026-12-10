"""scripts/replay-assistant-decide.py over the App Server: live-database protection (aliases included), the
read-only copy, what a result row may hold, and the explicit remote-call gate.

Only temporary fixtures, fake runtimes and a fake App Server chat are used. Nothing here reaches OpenAI,
DeepSeek, Telegram or GitHub, and no real data is replayed.
"""
import contextlib
import importlib.util
from contextlib import closing
import io
import json
import os
import sqlite3
import stat
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path, PurePosixPath
from unittest.mock import Mock, patch

from tg_triage.__main__ import _load_decision_rules
from tg_triage.assistant_contract import PHASE_DECIDE
from tg_triage.config import AssistantAppServerConfig, AssistantConfig
from tg_triage.router_transport import RouterError
from tg_triage.store import Store
from tests import helpers
from tests import test_assistant_app_server_wiring as wiring

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "replay-assistant-decide.py"
SENTINEL = "SENTINEL-CHAT-TEXT-NEVER-IN-OUTPUT"
RULES_FINGERPRINT = _load_decision_rules().fingerprint  # a baseline is comparable only under the same rules


def load_script():
    spec = importlib.util.spec_from_file_location("replay_assistant_decide_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def batch_rows(path):
    """The rows of replayed batches (every pass also closes with one summary row)."""
    return [row for row in read_rows(path) if not row.get("pass_summary")]


def summaries(path):
    return [row for row in read_rows(path) if row.get("pass_summary")]


def live_form(path):
    """The way the script compares a path to LIVE_ROOT: POSIX, no drive, case-folded on Windows."""
    posix = Path(path).resolve().as_posix()
    if Path(path).drive:
        posix = posix.removeprefix(Path(path).drive.replace("\\", "/")).casefold()
    return PurePosixPath(posix)


class Base(unittest.TestCase):
    def setUp(self):
        self.replay = load_script()
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def copy(self, name="copy.sqlite3", *, text=SENTINEL, states=("CHAT",), extra=None, same_chat=False):
        """A SQLite copy with one decide-phase run per state (messages 10, 11, ...). `extra[number]` may carry
        `run` (column overrides of the run) and `message` (keyword overrides of the message).

        By default every message starts its own chat (message 10 keeps the default chat).
        `same_chat=True` puts the cases in one chat to exercise history reconstruction."""
        source = self.directory / name
        store = Store(str(source))
        try:
            for number, state in enumerate(states, 10):
                over = (extra or {}).get(number, {})
                chat = {} if same_chat or number == 10 else dict(chat_id=helpers.message(10).chat_id - number)
                message = helpers.message(number, text=text, **{**chat, **over.get("message", {})})
                store.enqueue(message)
                run = {**dict(phase=PHASE_DECIDE, batch_fingerprint=f"batch-{number}", id_space="message",
                              message_ids=json.dumps([number]), final_state=state, ticket_ref=None,
                              outcomes_json="[]", image_ids="[]", rules_fingerprint=RULES_FINGERPRINT),
                       **over.get("run", {})}
                with store.connection:
                    store.connection.execute(
                        """INSERT INTO classification_runs
                           (created_at, turn_key, phase, batch_fingerprint, chat_id, message_ids, id_space,
                            rules_fingerprint, final_state, ticket_ref, outcomes_json, image_ids)
                           VALUES (0, 'fixture', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (run["phase"], run["batch_fingerprint"], message.chat_id, run["message_ids"],
                         run["id_space"], run["rules_fingerprint"], run["final_state"], run["ticket_ref"],
                         run["outcomes_json"], run["image_ids"]))
        finally:
            store.close()
        return source

    def config(self, *, consent=True, model="app-model", provider="ollama"):
        base = helpers.config()
        return replace(base, model=replace(base.model, cloud_consent=consent, provider=provider),
                       assistant=AssistantConfig(app_server=AssistantAppServerConfig(model=model)))

    def synthetic_evidence(self, *, ids=None):
        """Inject known-equivalent artificial inputs for the gate mechanics tests."""
        real_select = self.replay.select_cohort

        def select(*args, **kwargs):
            cohort = real_select(*args, **kwargs)
            cohort.diagnostic, candidates = [], cohort.diagnostic
            for run, sources, context, history in candidates:
                if ids is not None and any(m.message_id not in ids for m in sources):
                    cohort.diagnostic.append((run, sources, context, history))
                    continue
                cohort.eligible.append((run, sources, context, "proven"))
                cohort.excluded["input_not_provable"] -= 1
                state = cohort.state(run["final_state"])
                state["eligible"] += 1
                state["excluded"]["input_not_provable"] -= 1
            return cohort

        return patch.object(self.replay, "select_cohort", side_effect=select)

    def run_main(self, source, extra=(), *, config=None, synthetic=False):
        output = self.directory / "result.jsonl"
        out, err = io.StringIO(), io.StringIO()
        with (self.synthetic_evidence() if synthetic else contextlib.nullcontext()), \
             patch.object(self.replay.p8, "offline_config", return_value=config or self.config()), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = self.replay.main(["--db", str(source), "--config", "unused.toml", "--out", str(output), *extra])
        return status, out.getvalue(), err.getvalue(), output


class LiveProtectionTests(Base):
    def test_every_spelling_of_the_live_root_is_refused_before_a_file_is_opened(self):
        spellings = ["/var/lib/agentfleet/tg/db.sqlite3", "/var/lib/agentfleet/tg/../tg/db.sqlite3",
                     "/var/lib/agentfleet/tg/./sub/../db.sqlite3"]
        if os.name == "nt":  # drive letters and case-insensitive names are Windows spellings of the same place
            spellings += ["C:/var/lib/agentfleet/tg/db.sqlite3", "C:/var/lib/AgentFleet/TG/db.sqlite3",
                          "/VAR/LIB/AGENTFLEET/TG/db.sqlite3"]
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                with patch.object(self.replay.sqlite3, "connect") as connect, \
                     patch.object(self.replay.Path, "is_file", side_effect=AssertionError("looked at the file")):
                    status, _, err, _ = self.run_main(spelling)
                connect.assert_not_called()
                self.assertEqual(status, 2)
                self.assertIn("refuses the live database", err)

    def test_a_symlink_or_alias_that_resolves_into_the_live_root_is_refused(self):
        live = self.directory / "live"
        live.mkdir()
        (live / "db.sqlite3").write_bytes(b"SQLite format 3\0")
        alias = self.directory / "alias"
        try:
            os.symlink(live, alias, target_is_directory=True)
        except (OSError, NotImplementedError):
            # Windows without symlink rights: a directory junction is the same kind of alias and needs none.
            junction = subprocess.run(["cmd", "/c", "mklink", "/J", str(alias), str(live)],
                                      capture_output=True) if os.name == "nt" else None
            if junction is None or junction.returncode != 0:
                self.skipTest("this host cannot create a symlink or junction")
        with patch.object(self.replay, "LIVE_ROOT", live_form(live)):
            for spelling in (alias / "db.sqlite3", live / "db.sqlite3", alias / ".." / "alias" / "db.sqlite3"):
                with self.subTest(spelling=str(spelling)), self.assertRaises(self.replay.ReplayInputError) as caught:
                    self.replay._copy_path(spelling)
                self.assertIn("refuses the live database", str(caught.exception))
            # A copy outside the live root is accepted.
            copy = self.copy()
            self.assertEqual(self.replay._copy_path(copy), copy.resolve())

    def test_a_copy_with_pending_wal_is_refused(self):
        source = self.copy()
        Path(str(source) + "-wal").write_bytes(b"x")
        with self.assertRaises(self.replay.ReplayInputError):
            self.replay._copy_path(source)

    def test_the_output_must_be_apart_from_the_database_its_sidecars_the_config_and_any_alias(self):
        source = self.copy()
        config = self.directory / "unused.toml"
        config.write_text("x", encoding="utf-8")
        for name in ("-wal", "-shm", "-journal"):
            Path(str(source) + name).write_bytes(b"")
        alias = self.directory / "hardlink.jsonl"
        try:
            os.link(source, alias)
        except (OSError, NotImplementedError):
            alias = None
        targets = [source, config, *(Path(str(source) + name) for name in ("-wal", "-shm", "-journal"))]
        targets += [alias] if alias is not None else []
        for target in targets:
            with self.subTest(target=target.name), self.assertRaises(self.replay.ReplayInputError):
                self.replay._output_path(target, source, config)
        with patch.object(self.replay, "LIVE_ROOT", live_form(self.directory)):
            with self.assertRaises(self.replay.ReplayInputError):
                self.replay._output_path(self.directory / "elsewhere.jsonl", source, config)


    def hard_link(self, source, name):
        alias = self.directory / name
        try:
            os.link(source, alias)
        except (OSError, NotImplementedError):
            self.skipTest("this host cannot create a hard link")
        return alias

    def test_an_input_with_a_second_name_is_refused_without_opening_it_or_printing_data(self):
        source = self.copy(text=SENTINEL)
        alias = self.hard_link(source, "other-name.sqlite3")  # could be the live file under another name
        for candidate in (source, alias):
            with self.subTest(candidate=candidate.name):
                with patch.object(self.replay.sqlite3, "connect") as connect:
                    status, out, err, output = self.run_main(candidate)
                connect.assert_not_called()
                self.assertEqual(status, 2)
                self.assertIn("independent SQLite copy", err)
                self.assertIn("hard link", err)
                self.assertNotIn(SENTINEL, out + err)
                self.assertFalse(output.exists())
        alias.unlink()  # back to one name: the same file is an acceptable copy again
        self.assertEqual(self.replay._copy_path(source), source.resolve())

    def test_an_existing_output_with_several_names_is_refused_and_left_untouched(self):
        source = self.copy()
        existing = self.directory / "result.jsonl"
        existing.write_text("kept\n", encoding="utf-8")
        alias = self.hard_link(existing, "elsewhere.jsonl")
        config = self.directory / "unused.toml"
        with self.assertRaises(self.replay.ReplayInputError) as caught:
            self.replay._output_path(existing, source, config)
        self.assertIn("hard link", str(caught.exception))
        status, _, err, _ = self.run_main(source)
        self.assertEqual(status, 2)
        self.assertIn("several names", err)
        self.assertEqual((existing.read_text(encoding="utf-8"), alias.read_text(encoding="utf-8")), ("kept\n", "kept\n"))
        alias.unlink()
        # With one name the path check passes, but the file is still never opened for writing: see ResultFile.
        self.assertEqual(self.replay._output_path(existing, source, config), existing.resolve())

    def test_a_new_output_path_is_accepted_by_the_path_check(self):
        source = self.copy()
        config = self.directory / "unused.toml"
        self.assertEqual(self.replay._output_path(self.directory / "new.jsonl", source, config),
                         (self.directory / "new.jsonl").resolve())


class RemoteGateTests(Base):
    def test_a_live_run_needs_consent_a_model_and_an_explicit_go_ahead(self):
        source = self.copy()
        for label, config in (("no consent", self.config(consent=False)), ("no model", self.config(model=""))):
            with self.subTest(label):
                with patch.object(self.replay.p8, "decide_runtime", side_effect=AssertionError("ran")):
                    status, _, err, output = self.run_main(source, ["--confirm-remote"], config=config)
                self.assertEqual(status, 2)
                self.assertFalse(output.exists())
        with patch.object(self.replay.p8, "decide_runtime", side_effect=AssertionError("ran")):
            status, _, err, output = self.run_main(source)
        self.assertEqual(status, 2)
        self.assertFalse(output.exists())  # nothing was opened for writing either
        for part in ("OpenAI", "/run/tg-triage-codex-app/app.sock", "app-model", "--confirm-remote",
                     "DeepSeek, the router, Telegram and GitHub are never called"):
            self.assertIn(part, err)

    def test_a_confirmed_live_run_says_what_it_sends_and_uses_the_app_server_adapter_alone(self):
        source = self.copy()
        binder = wiring.Binder(wiring.reply(10))
        seen = {}
        real = self.replay.p8.real_decide_runtime

        def spy(config, store, pack_text, **options):
            seen["provider"] = config.model.provider
            return real(config, store, pack_text, **options)

        # The default adapter is replaced by the scripted chat: no socket is opened and nothing leaves the machine.
        with patch("tg_triage.assistant_extractor.assistant_app_server.bind_decide_chat", binder), \
             patch.object(self.replay.p8, "real_decide_runtime", spy):
            status, out, err, output = self.run_main(source, ["--confirm-remote"],
                                                     config=self.config(provider="deepseek"), synthetic=True)
        self.assertEqual(status, 0, err)
        self.assertIn("REMOTE CALLS", err)
        self.assertIn("up to 200 unique recorded batches", err)
        self.assertEqual(seen["provider"], "ollama")  # the hosted fallback is switched off for this tool
        self.assertEqual(len(binder.binds), 1)
        row, = batch_rows(output)
        self.assertEqual([call["provider"] for call in row["calls"]], ["app_server"])

    def test_an_injected_runtime_or_chat_is_offline_and_prints_no_remote_notice(self):
        source = self.copy()
        binder = wiring.Binder(wiring.reply(10))
        output = self.directory / "result.jsonl"
        err = io.StringIO()
        with self.synthetic_evidence(), patch.object(self.replay.p8, "offline_config", return_value=self.config()), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.replay.run_replay(db=source, config="unused.toml", out=output, bind=binder)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(len(binder.binds), 1)


class ReplayOutputTests(Base):
    def replayed(self, *, states=("CHAT", "CHAT"), min_agreement=None, min_samples=None, replies=None):
        for item in list(self.directory.iterdir()):  # every call starts from a fresh copy
            item.unlink()
        source = self.copy(states=states)
        # The newest batch is replayed first.
        binder = wiring.Binder(*(replies or [wiring.reply(11), wiring.reply(10)]))
        before = (source.read_bytes(), source.stat().st_mtime_ns)
        output = self.directory / "result.jsonl"
        out, err = io.StringIO(), io.StringIO()
        github = Mock()
        with self.synthetic_evidence(), patch.object(self.replay.p8, "offline_config", return_value=self.config()), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                self.replay.run_replay(db=source, config="unused.toml", out=output, bind=binder,
                                       min_agreement=min_agreement, min_samples=min_samples, limit=2)
                gate = None
            except self.replay.ReplayGateError as error:
                gate = error
        self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns), before)  # the copy is untouched
        self.assertEqual({item.name for item in self.directory.iterdir()}, {source.name, output.name})
        github.assert_not_called()
        return output, out.getvalue(), err.getvalue(), binder, gate

    def test_rows_hold_ids_decisions_and_per_call_metadata_only(self):
        output, out, err, binder, _ = self.replayed()
        text = output.read_text(encoding="utf-8")
        rows = batch_rows(output)
        self.assertEqual(len(rows), 2)
        closing_row, = summaries(output)
        self.assertLessEqual(set(closing_row), self.replay.SUMMARY_FIELDS)
        self.assertEqual((closing_row["status"], closing_row["sent"], closing_row["evaluated"]), ("complete", 2, 2))
        for row in rows:
            self.assertLessEqual(set(row), self.replay.ROW_FIELDS)
            self.assertTrue(row["passed"])
            self.assertEqual([call["provider"] for call in row["calls"]], ["app_server"])
            self.assertEqual(set(row["calls"][0]), {"link", "provider", "model", "error_class", "prompt_tokens",
                                                    "completion_tokens", "cached_tokens", "latency_ms"})
        # The chat text the batches carried (and the prompts the fake chat saw) is nowhere in what was written.
        self.assertTrue(any(SENTINEL in json.dumps(call[1]) for call in binder.calls))
        for produced in (text, out, err):
            self.assertNotIn(SENTINEL, produced)
        self.assertIn("Provider calls (failed)", out)
        self.assertIn("app_server\t2 (0)", out)
        self.assertIn("Exact state + template", out)

    def test_compare_writes_both_passes_through_the_one_file_the_invocation_created(self):
        source = self.copy(states=("CHAT",))
        binder = wiring.Binder(wiring.reply(10), wiring.reply(10))
        real = self.replay.run_replay
        files = []

        def run(**options):
            files.append(options["out"])
            return real(**options, bind=binder)

        with patch.object(self.replay, "run_replay", side_effect=run):
            status, out, err, output = self.run_main(source, ["--compare", "--limit", "1"], synthetic=True)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(files), 2)
        self.assertIs(files[0], files[1])  # the same ResultFile, not a second open by path
        self.assertEqual([row["pack_mode"] for row in batch_rows(output)], ["full", "core"])
        self.assertEqual([(row["pack_mode"], row["status"]) for row in summaries(output)],
                         [("full", "complete"), ("core", "complete")])
        self.assertEqual(output.stat().st_nlink, 1)

    def test_a_row_with_an_unexpected_field_is_refused(self):
        source = self.copy()
        output = self.directory / "result.jsonl"

        def comparison(groups, row, repo):
            return dict(leaked_text="boom")

        with self.synthetic_evidence(), patch.object(self.replay.p8, "offline_config", return_value=self.config()), \
             patch.object(self.replay, "_comparison", comparison), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(self.replay.ReplayInputError):
            self.replay.run_replay(db=source, config="unused.toml", out=output,
                                   bind=wiring.Binder(wiring.reply(10)), limit=1)
        self.assertEqual(batch_rows(output), [])  # nothing was written for the refused row
        closing_row, = summaries(output)  # but the file says what happened to the pass
        self.assertEqual((closing_row["status"], closing_row["error"]), ("aborted", "ReplayInputError"))

    def test_the_agreement_gate_has_no_default_and_only_the_caller_s_number_decides(self):
        replies = [wiring.reply(11), wiring.reply(10)]
        output, _, _, _, gate = self.replayed(states=("CHAT", "READY"), replies=replies)
        self.assertIsNone(gate)  # no threshold given: never a gate
        _, _, _, _, gate = self.replayed(states=("CHAT", "READY"), replies=replies, min_agreement=0.5,
                                         min_samples=2)
        self.assertIsNone(gate)  # 1 of 2 agrees, exactly the threshold
        _, _, _, _, gate = self.replayed(states=("CHAT", "READY"), replies=replies, min_agreement=0.9,
                                         min_samples=2)
        self.assertIsNotNone(gate)
        self.assertIn("below the threshold", str(gate))

    def test_main_exits_3_when_the_threshold_is_missed_and_0_otherwise(self):
        source = self.copy(states=("CHAT", "READY"))
        for threshold, expected in (("0.4", 0), ("0.9", 3)):
            with self.subTest(threshold=threshold):
                binder = wiring.Binder(wiring.reply(11), wiring.reply(10))
                real = self.replay.run_replay
                with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
                    status, _, err, output = self.run_main(source, ["--min-agreement", threshold,
                                                                    "--min-samples", "2", "--limit", "2"], synthetic=True)
                self.assertEqual(status, expected, err)
                output.unlink()


class GateValidationTests(Base):
    """Finding 5: the gate numbers are finite and in range before any sample is read or anything leaves."""

    def test_the_threshold_must_be_a_finite_number_in_the_unit_interval(self):
        bad = (float("nan"), float("inf"), float("-inf"), -0.01, 1.01, 2, "nan", "inf", "abc", None.__class__)
        for value in bad:
            with self.subTest(value=repr(value)), self.assertRaises(self.replay.ReplayInputError):
                self.replay.validate_gate(value, 5, 10)
        for value in (0, 0.0, 0.5, 1, 1.0, "0.75"):
            self.assertEqual(self.replay.validate_gate(value, 5, 10), (float(value), 5))

    def test_the_sample_floor_and_the_limit_must_be_whole_numbers_of_at_least_one(self):
        for value in (0, -3, 1.5, True, "x", float("nan")):
            with self.subTest(floor=repr(value)), self.assertRaises(self.replay.ReplayInputError):
                self.replay.validate_gate(0.9, value, 10)
        for value in (0, -1, 2.5, True):
            with self.subTest(limit=repr(value)), self.assertRaises(self.replay.ReplayInputError):
                self.replay.validate_gate(0.9, 5, value)

    def test_a_gate_needs_both_numbers_and_has_no_default_for_either(self):
        self.assertEqual(self.replay.validate_gate(None, None, 10), (None, None))  # no gate at all
        for pair in ((0.9, None), (None, 5)):
            with self.subTest(pair=pair), self.assertRaises(self.replay.ReplayInputError) as caught:
                self.replay.validate_gate(*pair, 10)
            self.assertIn("both", str(caught.exception))
        parser_source = SCRIPT.read_text(encoding="utf-8")
        self.assertRegex(parser_source, r"--min-agreement[^\n]*\n?[^\n]*default=None")
        self.assertRegex(parser_source, r"--min-samples[^\n]*\n?[^\n]*default=None")

    def test_the_api_refuses_before_the_copy_is_opened_or_a_provider_could_be_called(self):
        source = self.copy()
        for value in (float("nan"), float("inf"), -1, 1.5):
            with self.subTest(value=value), patch.object(self.replay.sqlite3, "connect") as connect, \
                 patch.object(self.replay.p8, "offline_config", side_effect=AssertionError("read config")), \
                 patch.object(self.replay.p8, "decide_runtime", side_effect=AssertionError("provider")):
                with self.assertRaises(self.replay.ReplayInputError):
                    self.replay.run_replay(db=source, config="unused.toml", out=self.directory / "r.jsonl",
                                           bind=wiring.Binder(), min_agreement=value, min_samples=3)
                connect.assert_not_called()
        self.assertFalse((self.directory / "r.jsonl").exists())

    def test_the_cli_refuses_a_bad_gate_with_exit_2_and_touches_nothing(self):
        source = self.copy()
        for extra in (["--min-agreement", "nan", "--min-samples", "3"], ["--min-agreement", "inf", "--min-samples", "3"],
                      ["--min-agreement", "1.5", "--min-samples", "3"], ["--min-agreement", "0.9"],
                      ["--min-samples", "3"], ["--min-agreement", "0.9", "--min-samples", "0"]):
            with self.subTest(extra=extra), patch.object(self.replay.sqlite3, "connect") as connect, \
                 contextlib.redirect_stderr(io.StringIO()):
                try:
                    status = self.run_main(source, extra)[0]
                except SystemExit as stop:  # argparse's own refusal of an invalid number
                    status = stop.code
                self.assertEqual(status, 2)
                connect.assert_not_called()
        self.assertFalse((self.directory / "result.jsonl").exists())


class CohortTests(Base):
    """Finding 5: one explicit cohort, fixed from the copy before any provider call, with stated reasons."""

    def select(self, source, **options):
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
            original.row_factory = sqlite3.Row
            return self.replay.select_cohort(original, _load_decision_rules(), **options)

    def test_each_kind_of_batch_is_counted_under_its_own_reason(self):
        states = ("CHAT", "READY", "HOLD", "SUPERSEDED", "MULTI", "APPEND", "CHAT", "CHAT", "CHAT", "CHAT", "CHAT",
                  "ESCALATED", "CHAT", None)
        extra = {
            16: dict(run=dict(ticket_ref="https://github.com/o/r/issues/5")),
            17: dict(run=dict(image_ids='["17"]')),
            18: dict(message=dict(reply_to_id=3)),
            19: dict(run=dict(outcomes_json=json.dumps([dict(recent_ticket_candidates=[dict(number=4)])]))),
            20: dict(run=dict(id_space="topic_ref")),
            22: dict(run=dict(message_ids="[999]")),  # its source message is not in the copy
        }
        source = self.copy(states=states, extra=extra)
        cohort = self.select(source)
        self.assertEqual(cohort.unique_batches, len(states))
        self.assertEqual(dict(cohort.excluded), {
            "baseline_not_a_decision": 2, "superseded": 1, "multi_group_baseline": 1,
            "append_needs_ticket_evidence": 1, "needs_ticket_evidence": 2, "image_case_without_pixels": 1,
            "needs_reply_target_evidence": 1, "legacy_id_space": 1, "missing_source": 1, "baseline_missing": 1,
            "input_not_provable": 2})
        self.assertEqual(cohort.eligible, [])
        self.assertEqual([item[0]["final_state"] for item in cohort.diagnostic], ["READY", "CHAT"])

    def test_a_batch_counts_once_and_its_latest_run_is_the_baseline(self):
        source = self.copy(states=("CHAT",))
        store = Store(str(source))
        try:
            with store.connection:  # two earlier tries of the same batch, then the final one is a HOLD
                for state in ("READY", "CHAT"):
                    store.connection.execute(
                        """INSERT INTO classification_runs (created_at, turn_key, phase, batch_fingerprint, chat_id,
                           message_ids, id_space, rules_fingerprint, final_state, image_ids)
                           VALUES (0, 'fixture', ?, 'batch-10', ?, '[10]', 'message', ?, ?, '[]')""",
                        (PHASE_DECIDE, helpers.message(10).chat_id, RULES_FINGERPRINT, state))
                store.connection.execute(
                    """INSERT INTO classification_runs (created_at, turn_key, phase, batch_fingerprint, chat_id,
                       message_ids, id_space, rules_fingerprint, final_state, image_ids)
                       VALUES (0, 'fixture', ?, 'batch-10', ?, '[10]', 'message', ?, 'HOLD', '[]')""",
                    (PHASE_DECIDE, helpers.message(10).chat_id, RULES_FINGERPRINT))
        finally:
            store.close()
        cohort = self.select(source)
        self.assertEqual((cohort.scanned_runs, cohort.unique_batches), (4, 1))
        self.assertEqual(dict(cohort.excluded), {"baseline_not_a_decision": 1})  # the earlier decisions do not count
        self.assertEqual(cohort.eligible, [])

    def test_other_phases_are_not_baselines_and_are_reported(self):
        source = self.copy(states=("CHAT", "CHAT"), extra={11: dict(run=dict(phase="extract"))})
        cohort = self.select(source)
        self.assertEqual((cohort.scanned_runs, cohort.other_phase_runs, cohort.unique_batches), (2, 1, 1))
        self.assertEqual((len(cohort.eligible), len(cohort.diagnostic)), (0, 1))

    def test_cohort_only_reports_counts_and_reasons_and_does_nothing_else(self):
        source = self.copy(states=("CHAT", "HOLD", "APPEND"))
        before = (source.read_bytes(), source.stat().st_mtime_ns)
        with patch.object(self.replay.p8, "decide_runtime", side_effect=AssertionError("provider")):
            status, out, err, output = self.run_main(source, ["--cohort-only", "--confirm-remote"])
        self.assertEqual((status, err), (0, ""))
        self.assertFalse(output.exists())  # no result file
        self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns), before)
        for part in ("scanned_runs\t3", "unique_batches\t3", "eligible\t0", "selected\t0", "coverage\t0.0",
                     "baseline_not_a_decision\t1", "append_needs_ticket_evidence\t1"):
            self.assertIn(part, out)
        self.assertNotIn(SENTINEL, out)

    def test_out_is_needed_for_a_run_but_not_for_the_cohort_report(self):
        source = self.copy()
        out, err = io.StringIO(), io.StringIO()
        with patch.object(self.replay.p8, "offline_config", return_value=self.config()),              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(self.replay.main(["--db", str(source), "--config", "unused.toml", "--cohort-only"]), 0)
            self.assertIn("selected\t0", out.getvalue())
            self.assertEqual(self.replay.main(["--db", str(source), "--config", "unused.toml"]), 2)
        self.assertIn("--out is required", err.getvalue())
        self.assertEqual({item.name for item in self.directory.iterdir()}, {source.name})  # nothing was created

    def test_cohort_only_needs_no_consent_and_no_go_ahead_because_nothing_leaves(self):
        source = self.copy()
        status, _, err, _ = self.run_main(source, ["--cohort-only"], config=self.config(consent=False, model=""))
        self.assertEqual((status, err), (0, ""))

    def test_the_selection_is_capped_by_the_limit_newest_first(self):
        source = self.copy(states=("CHAT", "CHAT", "CHAT"))
        binder = wiring.Binder(wiring.reply(12), wiring.reply(11))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, out, err, output = self.run_main(source, ["--limit", "2"], synthetic=True)
        self.assertEqual(status, 0, err)
        rows = batch_rows(output)
        self.assertEqual([row["message_ids"] for row in rows], [[12], [11]])  # the two newest of three
        self.assertIn("eligible\t3", out)
        self.assertIn("selected\t2", out)

    def test_coverage_agreement_and_the_gate_use_unique_replayed_batches(self):
        source = self.copy(states=("CHAT", "READY", "HOLD", "CHAT"))
        binder = wiring.Binder(wiring.reply(13), wiring.reply(11), wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, out, err, _ = self.run_main(source, ["--min-agreement", "0.6", "--min-samples", "3"], synthetic=True)
        # 3 eligible of 4 unique (the HOLD is a baseline that is not a decision); 2 of 3 agree (READY vs CHAT).
        self.assertEqual(status, 0, err)
        for part in ("unique_batches\t4", "eligible\t3", "selected\t3", "coverage\t0.75", "sent\t3",
                     "evaluated\t3", "baseline_not_a_decision\t1"):
            self.assertIn(part, out)
        self.assertIn("agreement (state+template)\t66.7%", out)

    def test_a_cohort_below_the_sample_floor_fails_the_gate_before_any_provider_call(self):
        source = self.copy(states=("CHAT", "HOLD"))
        binder = wiring.Binder(wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, _, err, output = self.run_main(source, ["--min-agreement", "0.1", "--min-samples", "5"])
        self.assertEqual(status, 3)
        self.assertIn("fewer than the minimum 5", err)
        self.assertEqual((binder.binds, binder.calls), ([], []))  # decided from the copy alone
        self.assertFalse(output.exists())

    def test_batches_that_were_never_graded_cannot_leave_a_lucky_sample_standing(self):
        # Four selected; three end on infrastructure, so nothing was decided for them: they are reported, not
        # graded, and ONE graded batch can never satisfy a floor of two.
        source = self.copy(states=("CHAT",) * 4)
        binder = wiring.Binder(wiring.reply(13), RouterError("transient"), RouterError("transient"),
                               RouterError("transient"))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, out, err, output = self.run_main(source, ["--min-agreement", "0.5", "--min-samples", "2"], synthetic=True)
        self.assertEqual(status, 3)
        self.assertIn("only 1 comparable samples, fewer than the minimum 2", err)
        closing_row, = summaries(output)
        self.assertEqual((closing_row["selected"], closing_row["evaluated"]), (4, 1))
        self.assertEqual(sum(closing_row["skipped_by_reason"].values()), 3)
        self.assertTrue(all(reason.startswith(("not_sent_", "no_decision_"))
                            for reason in closing_row["skipped_by_reason"]))

    def test_model_failures_that_were_graded_lower_the_agreement(self):
        # Sent turns whose model OUTPUT failed (an unusable answer after the repair) are graded as misses.
        source = self.copy(states=("CHAT",) * 3)
        bad = replace(wiring.reply(), content="not json")
        binder = wiring.Binder(wiring.reply(12), bad, bad, bad, bad)
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, out, err, output = self.run_main(source, ["--min-agreement", "0.5", "--min-samples", "2"], synthetic=True)
        rows = batch_rows(output)
        self.assertEqual([row["comparable"] for row in rows], [True, True, True])
        self.assertEqual(status, 3)
        self.assertIn("agreement 33.3% is below the threshold 50.0%", err)


class ResultFileTests(Base):
    """Finding 8: a new, private, regular file; never an overwrite or an append by path."""

    def result(self, name="out.jsonl"):
        source = self.copy()
        return self.replay.ResultFile(self.directory / name, source, self.directory / "unused.toml")

    def test_a_new_file_is_created_exclusively_private_regular_and_with_one_name(self):
        result = self.result()
        self.assertFalse(result.path.exists())  # nothing is created until the first row
        result.write({"a": 1})
        info = result.path.stat()
        self.assertTrue(stat.S_ISREG(info.st_mode))
        self.assertEqual(info.st_nlink, 1)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_uid, os.geteuid())
        result.write({"b": 2})
        handle = result.file()
        self.assertIs(handle, result.file())  # one descriptor for every pass
        result.close()
        self.assertEqual([json.loads(line) for line in result.path.read_text(encoding="utf-8").splitlines()],
                         [{"a": 1}, {"b": 2}])

    def test_an_existing_regular_file_is_never_truncated_or_appended_to(self):
        result = self.result()
        result.path.write_text("keep me\n", encoding="utf-8")
        with self.assertRaises(self.replay.ReplayInputError) as caught:
            result.write({"x": 1})
        self.assertIn("already exists", str(caught.exception))
        self.assertEqual(result.path.read_text(encoding="utf-8"), "keep me\n")

    def test_a_symlink_or_junction_at_the_path_is_refused_and_its_target_untouched(self):
        target = self.directory / "target.txt"
        target.write_text("target\n", encoding="utf-8")
        link = self.directory / "link.jsonl"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("this host cannot create a symlink")
        with self.assertRaises(self.replay.ReplayInputError):
            self.result("link.jsonl").write({"x": 1})
        self.assertEqual(target.read_text(encoding="utf-8"), "target\n")
        dangling = self.directory / "dangling.jsonl"
        os.symlink(self.directory / "does-not-exist.txt", dangling)
        with self.assertRaises(self.replay.ReplayInputError):
            self.result("dangling.jsonl").write({"x": 1})
        self.assertFalse((self.directory / "does-not-exist.txt").exists())  # no file was created through it

    def test_a_directory_junction_or_directory_at_the_path_is_refused(self):
        folder = self.directory / "folder.jsonl"
        folder.mkdir()
        with self.assertRaises(self.replay.ReplayInputError):
            self.result("folder.jsonl").write({"x": 1})
        junction = self.directory / "junction.jsonl"
        if os.name == "nt":
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(folder)], capture_output=True)
            if made.returncode == 0:
                with self.assertRaises(self.replay.ReplayInputError):
                    self.result("junction.jsonl").write({"x": 1})

    def make_dir_link(self, link, target):
        """A directory alias: a symlink where the host allows it, else a junction on Windows; None when neither."""
        try:
            os.symlink(target, link, target_is_directory=True)
            return True
        except (OSError, NotImplementedError):
            pass
        if os.name == "nt":
            return subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                  capture_output=True).returncode == 0
        return False

    def snapshot(self):
        return sorted(str(path.relative_to(self.directory)) for path in self.directory.rglob("*"))

    def test_the_exclusive_create_gets_the_users_final_name_in_the_real_directory(self):
        # Portable: the path handed to os.open keeps the lexical basename the user gave.
        seen = []
        real_open = os.open

        def spy(path, flags, mode=0o777, **kw):
            seen.append((Path(path), flags))
            raise OSError("stop here")

        result = self.result("chosen-name.jsonl")
        with patch.object(os, "open", side_effect=spy), self.assertRaises(self.replay.ReplayInputError):
            result.write({"x": 1})
        (opened, flags), = seen
        self.assertEqual(opened.name, "chosen-name.jsonl")
        self.assertEqual(opened.parent, self.directory.resolve())
        self.assertTrue(flags & os.O_EXCL)
        if hasattr(os, "O_NOFOLLOW"):
            self.assertTrue(flags & os.O_NOFOLLOW)
        self.assertIs(real_open, os.open)

    def test_a_dangling_link_at_the_name_is_refused_and_nothing_is_created_at_its_target(self):
        gone = self.directory / "gone"
        gone.mkdir()
        dangling = self.directory / "dangling-dir.jsonl"
        if not self.make_dir_link(dangling, gone):
            self.skipTest("this host can create neither a directory symlink nor a junction")
        gone.rmdir()  # now the link leads nowhere
        self.copy()  # the SQLite copy the replay needs
        before = self.snapshot()
        with self.assertRaises(self.replay.ReplayInputError):
            self.result("dangling-dir.jsonl").write({"x": 1})
        self.assertFalse(gone.exists())  # no file or directory was created at the target
        self.assertEqual(self.snapshot(), before)

    def test_a_link_to_a_protected_file_is_refused_even_when_it_is_dangling_or_not(self):
        source = self.copy()
        link = self.directory / "to-the-copy.jsonl"
        try:
            os.symlink(source, link)
        except (OSError, NotImplementedError):
            self.skipTest("this host cannot create a file symlink")
        before = source.read_bytes()
        with self.assertRaises(self.replay.ReplayInputError):
            self.replay.ResultFile(link, source, self.directory / "unused.toml").write({"x": 1})
        self.assertEqual(source.read_bytes(), before)

    def test_a_path_given_through_a_directory_alias_creates_the_file_in_the_real_directory(self):
        real = self.directory / "real"
        real.mkdir()
        alias = self.directory / "alias-dir"
        if not self.make_dir_link(alias, real):
            self.skipTest("this host can create neither a directory symlink nor a junction")
        source = self.copy()
        result = self.replay.ResultFile(alias / "out.jsonl", source, self.directory / "unused.toml")
        result.write({"a": 1})
        result.close()
        self.assertEqual(json.loads((real / "out.jsonl").read_text(encoding="utf-8")), {"a": 1})
        self.assertEqual(result.path.parent, real.resolve())

    def test_an_alias_of_the_live_root_as_the_directory_is_refused_before_anything_is_created(self):
        # The resolved directory decides the protected-zone check, so an alias cannot smuggle the file in.
        source = self.copy()
        with patch.object(self.replay, "LIVE_ROOT", PurePosixPath(self.directory.resolve().as_posix()
                                                                   .removeprefix(self.directory.resolve().drive)
                                                                   .casefold() + "/real")):
            real = self.directory / "real"
            real.mkdir()
            alias = self.directory / "alias-live"
            if not self.make_dir_link(alias, real):
                self.skipTest("this host can create neither a directory symlink nor a junction")
            before = self.snapshot()
            with self.assertRaises(self.replay.ReplayInputError):
                self.replay.ResultFile(alias / "out.jsonl", source, self.directory / "unused.toml")
            self.assertEqual(self.snapshot(), before)

    def test_a_hard_link_to_an_existing_file_is_refused_and_both_names_are_untouched(self):
        existing = self.directory / "old.jsonl"
        existing.write_text("old\n", encoding="utf-8")
        alias = self.directory / "alias.jsonl"
        try:
            os.link(existing, alias)
        except (OSError, NotImplementedError):
            self.skipTest("this host cannot create a hard link")
        for name in ("old.jsonl", "alias.jsonl"):
            with self.subTest(name=name), self.assertRaises(self.replay.ReplayInputError):
                self.result(name).write({"x": 1})
        self.assertEqual((existing.read_text(encoding="utf-8"), alias.read_text(encoding="utf-8")), ("old\n", "old\n"))

    def test_a_replay_that_cannot_open_its_file_fails_before_the_first_provider_call(self):
        source = self.copy()
        (self.directory / "result.jsonl").write_text("keep\n", encoding="utf-8")
        binder = wiring.Binder(wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, _, err, output = self.run_main(source, synthetic=True)
        self.assertEqual(status, 2)
        self.assertIn("already exists", err)
        self.assertEqual(binder.calls, [])
        self.assertEqual(output.read_text(encoding="utf-8"), "keep\n")

    def test_two_invocations_never_share_a_file(self):
        source = self.copy()
        for attempt in range(2):
            binder = wiring.Binder(wiring.reply(10))
            real = self.replay.run_replay
            with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
                status, _, _, output = self.run_main(source, synthetic=True)
            self.assertEqual(status, 0 if attempt == 0 else 2)  # the second finds the first one's file and stops


if __name__ == "__main__":
    unittest.main()
