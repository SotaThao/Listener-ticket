"""Command-line entry point. Diagnostics never reflect raw exceptions."""

import argparse
import asyncio
import getpass
import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import time
import warnings
from collections import ChainMap
from pathlib import Path

from . import assistant_pack, secret_rotation, secret_verify, secrets_store
from .attachments import GhCliUploader
from .classifier import load_prompt
from .codex_model import CODEX_MODEL_NAME
from .config import (ConfigError, load_admin_config, load_config, load_database_path,
                     load_secrets_setup)
from .decision_rules import RulesError, RulesSnapshot
from .rules_pending_store import RulesHalt, check_before_recovery
from .github_issues import GitHubError, GitHubIssues
from .pipeline import Pipeline
from .provider import build_provider
from .store import Store
from .usage import UsageRecorder
from .runtime import AlreadyRunning, ProcessLock, validate_data_directories
from .ticket_templates import TemplateError, load_templates


_DEFAULT_CONFIG = "/etc/tg-triage/listener.toml"
_HEALTH_WAIT = secret_rotation.HEALTH_WAIT
_SECRET_IO_ERROR = "secrets: local file operation failed"


def _load_decision_rules():
    source = Path(__file__).resolve().parents[2]
    installed = Path(sys.prefix) / 'share' / 'tg-triage'
    rules_dir = source / 'rules' if (source / 'rules').is_dir() else installed / 'rules'
    templates_dir = source / 'templates' / 'github-ticket'
    if not templates_dir.is_dir():
        templates_dir = installed / 'templates' / 'github-ticket'
    return RulesSnapshot(rules_dir, templates_dir, extensions=True)


def _load_assistant_pack(*, pack_mode='full'):
    source = Path(__file__).resolve().parents[2]
    installed = Path(sys.prefix) / 'share' / 'tg-triage'
    directory = source / 'assistant' if (source / 'assistant').is_dir() else installed / 'assistant'
    rules_dir = source / 'rules' if (source / 'rules').is_dir() else installed / 'rules'
    return assistant_pack.load(directory, rules_dir, pack_mode=pack_mode)


def _build_classifier(config, store):
    # Validate installed assets without treating the default prompt as a custom override.
    load_prompt('topics.md')
    if config.thinking_enabled:
        load_prompt('thinking-topics.md')
    if config.autonomous_enabled:
        load_prompt('autonomous.md')
    return build_provider(config, usage=UsageRecorder(store, config))


def _runtime_assets(config):
    templates = load_templates()
    decision_rules = _load_decision_rules() if config.decision_rules_enabled else None
    pack = _load_assistant_pack(pack_mode=config.assistant.pack_mode) if decision_rules is not None else None
    return templates, decision_rules, pack


def _checked_config(path, *, environ=None, warn_legacy=None):
    config = load_config(path, environ=environ, include_admin=True, warn_legacy=warn_legacy)
    return config, *_runtime_assets(config)


def _secret_name(value):
    if value in (secrets_store.CODEX_NAME, CODEX_MODEL_NAME):
        raise argparse.ArgumentTypeError(f"manage {value} in the admin UI")
    if value not in secrets_store.CATALOG:
        raise argparse.ArgumentTypeError("unknown secret name; see secrets status")
    return value


def _add_secrets_commands(commands):
    group = commands.add_parser("secrets", help="check or rotate Listener credentials")
    group.add_argument("--config", default=_DEFAULT_CONFIG)
    group.add_argument("--env-file", type=Path, default=secrets_store.DEFAULT_ENV_FILE,
                       help="systemd EnvironmentFile (default: %(default)s)")
    actions = group.add_subparsers(dest="secret_action", required=True)
    for name in ("status", "set", "rollback", "migrate", "migrate-audit", "verify"):
        action = actions.add_parser(name)
        action.add_argument("--config", default=argparse.SUPPRESS)
        action.add_argument("--env-file", type=Path, default=argparse.SUPPRESS,
                            help="systemd EnvironmentFile")
        if name in ("set", "rollback", "verify"):
            action.add_argument("name", type=_secret_name, metavar="NAME")
        if name in ("set", "rollback"):
            action.add_argument("--restart", action="store_true")
        if name == "status":
            action.add_argument("--json", action="store_true")
        if name == "set":
            action.add_argument("--stdin", action="store_true")
            action.add_argument("--expires", metavar="YYYY-MM-DD")
            action.add_argument("--verify", action="store_true")
        if name == "migrate":
            action.add_argument("--apply", action="store_true")
        if name == "migrate-audit":
            options = action.add_mutually_exclusive_group()
            options.add_argument("--no-legacy", action="store_true", help="initialize a fresh install without a legacy log")
            options.add_argument("--confirm-reconciled", action="store_true", help="verify a legacy suffix appended by the Owner")
            options.add_argument("--retire-legacy", action="store_true", help="retire the verified archived legacy log")
            action.add_argument("--archive", type=Path, help="protected archive file, required with --retire-legacy")


def _input_secret(name, *, stdin):
    try:
        if stdin:
            value = sys.stdin.readline().removesuffix("\n").removesuffix("\r")
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass(f"Nhập {name}: ")
                if value != getpass.getpass(f"Nhập lại {name}: "):
                    raise secrets_store.SecretError(name, "bad_format")
        return value
    except (OSError, EOFError, getpass.GetPassWarning):
        raise ConfigError(f"{name}: bad_format (use a private terminal or --stdin)") from None


_health_command = secret_rotation.health_command
_github_verify = secret_verify.github_verify


def _restart_secret_unit(unit, *, run=None, wait=None, now=None, **options):
    return secret_rotation.restart_unit(
        unit, run=_health_command if run is None else run,
        wait=time.sleep if wait is None else wait, now=now, **options,
    )


def _verify_value(name, value, config, *, allow_unconfirmed=False):
    verdict = secret_verify.verify_value(name, value, config, github=_github_verify, legacy_cloud=True)
    if verdict == "write_unconfirmed" and not allow_unconfirmed:
        raise ConfigError(f"{name}: {secret_verify.WRITE_UNCONFIRMED}")
    if verdict == "verified":
        return {"gh-token": "đọc được issue, scope và quyền repo phù hợp để ghi",
                "assistant-github-token": "đọc được issue", "model-key.json": "model phản hồi",
                "router-key": "router phản hồi"}.get(name, "đã kiểm tra")
    return {"format_only": "chỉ kiểm định dạng",
            "write_unconfirmed": "đọc được issue, chưa xác nhận quyền ghi"}.get(verdict, "đã kiểm tra")


def _report_rotation(name, outcome):
    code, kind = outcome.code, outcome.error_type
    unit = secret_rotation.ADMIN_UNIT if name == "admin-password" else secret_rotation.BOT_UNIT
    if code == "saved_next_start":
        print(f"{name}: OK")
        return 0
    if code == "ok_restarted":
        print(f"{name}: OK ({unit}, PID {outcome.pid})")
        return 0
    if code == "config_invalid_rolled_back":
        print(f"{name}: kiểm cấu hình thất bại ({kind}), đã khôi phục, không restart", file=sys.stderr)
    elif code == "rollback_failed":
        print(f"{name}: bản trước chưa được khôi phục hoàn chỉnh ({kind}), cần xử lý thủ công", file=sys.stderr)
    elif code == "restart_failed_rolled_back":
        print(f"{name}: health check lỗi, đã rollback về key trước và restart {unit}", file=sys.stderr)
    elif code == "restart_interrupted":
        print(f"{name}: đã khôi phục key trước, nhưng restart {unit} bị gián đoạn. "
              f"Nếu {unit} còn chạy, tiến trình có thể vẫn dùng key MỚI. "
              f"Chạy sudo tg-triage secrets status và kiểm tra thủ công bằng systemctl status {unit}. "
              f"Chỉ chạy systemctl start {unit} nếu unit đang dừng và đã có GO.",
              file=sys.stderr)
    elif code == "rollback_restart_failed":
        print(f"{name}: đã khôi phục key, {unit} chưa qua health check", file=sys.stderr)
    elif code == "no_previous":
        raise secrets_store.SecretError(name, "missing")
    elif code == "bad_format":
        raise secrets_store.SecretError(name, kind or "bad_format")
    elif code == "write_failed_rolled_back" and not outcome.interrupted:
        raise ConfigError(_SECRET_IO_ERROR)
    if outcome.audit_failed:
        print(f"ConfigError: {_SECRET_IO_ERROR}", file=sys.stderr)
    return 130 if outcome.interrupted else 2


def _secrets_command(args):
    action = args.secret_action
    writing = action in ("set", "rollback", "migrate-audit") or (action == "migrate" and args.apply)
    if writing and secrets_store.PLATFORM.euid() != 0:
        raise ConfigError("secrets: run write commands with sudo")
    if action == "migrate-audit" and sys.platform != "linux":
        raise ConfigError("secrets: audit migration requires Linux root")
    if action == "migrate-audit" and args.retire_legacy != (args.archive is not None):
        raise ConfigError("secrets: --retire-legacy and --archive must be used together")
    try:
        environ = secrets_store.service_environment(args.env_file, os.environ)
        config, data = load_secrets_setup(args.config, environ=environ)
        store = secrets_store.SecretsStore(config.secrets)
        if action == "migrate-audit":
            secrets_store.check_legacy_logrotate()
            store.migrate_audit(no_legacy=args.no_legacy, confirm_reconciled=args.confirm_reconciled, archive=args.archive)
            print("secrets: legacy audit retired" if args.retire_legacy else "secrets: audit ready")
            return 0
        if writing:
            store.require_audit_write_ready()
        scope = secrets_store.model_scope(config.model)
        actor = secrets_store.sudo_actor(os.environ)
        if action == "status":
            store.check_status_directory()
            rows = store.status(config.required_secrets, scope)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                print("Key | Mô tả | Bắt buộc | Trạng thái | Ngày thay | Người thay | Hết hạn")
                for item in rows:
                    print(" | ".join((item["name"], item["description"], "Có" if item["required"] else "Không",
                                      item["status"], item["updated_at"] or "—", item["updated_by"] or "—",
                                      item["expires_at"] or "—")))
            return 2 if any(row["required"] and row["state"] in (
                "missing", "bad_mode", "bad_owner", "bad_format") for row in rows) else 0
        if action == "migrate":
            items, cleanup, skipped = secrets_store.migration_plan(
                data, args.env_file, store, scope, required=config.required_secrets)
            print("Kế hoạch migrate (tên, độ dài)")
            for name, kind in skipped:
                print(f"WARNING: {name}: {kind} (bỏ qua nguồn cũ không bắt buộc)")
            for item in items:
                print(f"  {item.name} {item.value.length}")
            print("Dòng env hoặc file cũ Owner có thể dọn sau cut-over")
            for entry in cleanup:
                print(f"  {entry}")
            if args.apply and items:
                with store.writer() as audit:
                    secrets_store.apply_migration(store, items, audit, actor=actor, scope=scope)
            return 0
        name = args.name
        if action == "verify":
            print(f"{name}: {_verify_value(name, store.read(name, scope), config)}")
            return 0
        candidate = None
        if action == "set":
            secret_rotation.expiry_for(name, args.expires)
            value = _input_secret(name, stdin=args.stdin)

            def verify(secret_name, secret_value):
                print(f"{secret_name}: {_verify_value(secret_name, secret_value, config, allow_unconfirmed=True)}")
                return "verified"

            candidate = secret_rotation.prepare(name, value, scope, args.expires,
                                                verify=verify if args.verify else None)
            del value
        with store.writer() as audit:
            outcome = secret_rotation.rotate(
                store, audit, action=action, name=name, actor=actor, source="cli",
                restart=args.restart, validate=lambda: _checked_config(args.config, environ=environ),
                run_restart=_restart_secret_unit,
                make_candidate=lambda _: candidate,
            )
        return _report_rotation(name, outcome)
    except secrets_store.SecretError as error:
        if action == "status" and error.kind == "unreadable":
            label = secrets_store.STATUS_LABELS["unreadable"]
            print(json.dumps({"state": "unreadable", "status": label}, ensure_ascii=False)
                  if args.json else label)
            return 2
        raise ConfigError(str(error)) from None
    except secrets_store.AuditMigrationError as error:
        raise ConfigError(str(error)) from None
    except OSError:
        raise ConfigError(_SECRET_IO_ERROR) from None


def main(argv=None, *, editor_factory=None) -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="tg-triage")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "login", "export-csv", "usage-daily", "check-config", "trace", "legacy-preflight", "legacy-transition", "legacy-release", "admin"):
        command = commands.add_parser(name)
        command.add_argument("--config", default=_DEFAULT_CONFIG)
        if name == "check-config":
            command.add_argument("--env-file", type=Path,
                                 help="read GH_REPO and TG_TRIAGE_MODE here if unset")
        if name == "export-csv":
            command.add_argument("--out", required=True)
            command.add_argument("--db")
        if name == 'usage-daily':
            command.add_argument('--db')
            command.add_argument('--days', type=int, default=30)
            command.add_argument('--tz', default='+07:00')
        if name == "legacy-preflight":
            command.add_argument("--db", required=True)
            command.add_argument("--attachment-evidence", action="store_true")
        if name in ("legacy-transition", "legacy-release"):
            command.add_argument("--db", required=True)
            command.add_argument("--manifest", required=True)
        if name == "trace":
            command.add_argument("--repo")
            command.add_argument("--issue", type=int)
            command.add_argument("--chat-id", type=int)
            command.add_argument("--message-id", type=int)
            command.add_argument("--limit", type=int, default=100)
            command.add_argument("--include-text", action="store_true")
    codex = commands.add_parser("codex", help="manage saved App Server accounts as Linux root")
    actions = codex.add_subparsers(dest="operation", required=True)
    for action, help_text in {
        "list": "list masked accounts", "status": "show the active account",
        "add": "pair a new account by device code", "login": "sign in to an existing account again",
        "check": "verify the active account or a named account without switching",
        "use": "verify and switch for the next connection", "remove": "forget an inactive account locally",
    }.items():
        command = actions.add_parser(action, help=help_text)
        if action == "check":
            command.add_argument("alias", nargs="?", help="defaults to the active account")
        elif action not in ("list", "status"):
            command.add_argument("alias")
    daemon = commands.add_parser("secretd", help="serve local Admin credential requests")
    daemon.add_argument("--config", default=_DEFAULT_CONFIG)
    recovery = daemon.add_mutually_exclusive_group()
    recovery.add_argument("--ack-recovery", metavar="JOB_ID", help="acknowledge a recovery job as Linux root")
    recovery.add_argument("--list-recovery", action="store_true", help="list latched recovery jobs as Linux root")
    commands.add_parser("secretd-probe", help=argparse.SUPPRESS)
    gd2 = commands.add_parser("gd2-worker", help="separate Webapp reproduction worker (reads, never writes, the Listener DB)")
    gd2.add_argument("--config", default=_DEFAULT_CONFIG)
    gd2.add_argument("--once", action="store_true", help="run one sweep and exit")
    gd2.add_argument("--project-id", type=int, help="live Telegram project (numeric GitHub repository ID)")
    gd2.add_argument("--project-source", help="trusted Git clone for that project")
    gd2.add_argument("--project-evidence", help="optional Playwright run for the same Git revision")
    gd2.add_argument("--project-state", help="project QA state root (default /var/lib/tg-gd2/projects)")
    passwd = commands.add_parser("admin-passwd")
    passwd.add_argument("--out", required=True)
    _add_secrets_commands(commands)
    args, extra = parser.parse_known_args(argv)
    if extra:
        parser.error("unexpected secrets arguments" if args.command in ("secrets", "secretd", "secretd-probe", "codex")
                     else "unrecognized arguments: " + " ".join(extra))
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "secrets":
            return _secrets_command(args)
        if args.command == "codex":
            from .secretd import codex_command
            return codex_command(_DEFAULT_CONFIG, args.operation, getattr(args, "alias", None))
        if args.command == "secretd":
            from .secretd import run_service
            return run_service(args.config, _checked_config, acknowledge=args.ack_recovery,
                               list_recovery=args.list_recovery)
        if args.command == "gd2-worker":
            if any(v is not None for v in (args.project_id, args.project_source, args.project_evidence,
                                           args.project_state)):
                if not (args.project_id and args.project_id > 0 and args.project_source):
                    parser.error("project QA requires --project-id and --project-source")
                from .project_gd2 import run_project
                return run_project(load_config(args.config), args.project_id, args.project_source,
                                   args.project_evidence, state=args.project_state, once=args.once)
            from .gd2_worker import main as gd2_main
            return gd2_main(load_config(args.config), once=args.once)
        if args.command == "secretd-probe":
            return secret_verify.probe_main(sys.stdin.buffer, sys.stdout)
        if args.command == "admin":
            from .admin import serve
            serve(load_admin_config(args.config), load_database_path(args.config))
            return 0
        if args.command == "admin-passwd":
            from .admin import write_password_hash
            write_password_hash(Path(args.out))
            return 0
        if args.command in ('legacy-transition','legacy-release'):
            from .legacy_reconciliation import transition_pristine, release_pristine
            try:
                manifest=json.loads(Path(args.manifest).read_text(encoding='utf-8'))
            except (OSError,ValueError,UnicodeError):
                raise RulesHalt('cannot read offline transition attestation') from None
            action=transition_pristine if args.command=='legacy-transition' else release_pristine
            print(json.dumps(action(args.db,manifest),ensure_ascii=False,indent=2))
            return 0
        if args.command == 'legacy-preflight':
            from .legacy_preflight import inspect
            report=inspect(args.db,include_attachment_evidence=args.attachment_evidence)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.command == "trace":
            from .trace import trace, validate_repo
            repo = validate_repo(args.repo or os.environ.get("GH_REPO", ""))
            store = Store(load_database_path(args.config), read_only=True)
            try:
                print(json.dumps(trace(store, repo=repo, issue=args.issue, chat_id=args.chat_id,
                                       message_id=args.message_id, limit=args.limit,
                                       include_text=args.include_text), ensure_ascii=False, indent=2))
            finally:
                store.close()
            return 0
        if args.command == 'usage-daily':
            from .classification_log import daily_summary
            db_path = args.db or load_database_path(args.config)
            store = Store(db_path, read_only=True)
            try:
                try:
                    report = daily_summary(store.connection, args.days, args.tz)
                except ValueError as error:
                    raise ConfigError(str(error)) from None
                print(json.dumps(report, ensure_ascii=False, indent=2))
            finally:
                store.close()
            return 0
        if args.command == "export-csv":
            db_path = args.db or load_database_path(args.config)
            store = Store(db_path, read_only=True)
            try:
                store.export_csv(args.out)
            finally:
                store.close()
            return 0
        if args.command == "check-config":
            from .codex_model import effective_model

            def warn_legacy(name):
                command = "secrets set model-key.json" if name in secrets_store.MODEL_ENV_OVERRIDES else "secrets migrate"
                print(f"WARNING: {name}: legacy declaration ignored; use {command}", file=sys.stderr)

            environ = None if args.env_file is None else ChainMap(
                os.environ, secrets_store.service_environment(args.env_file, os.environ))
            config, templates, decision_rules, pack = _checked_config(
                args.config, environ=environ, warn_legacy=warn_legacy)
            result = config.redacted()
            result['assistant']['pack_fingerprint'] = pack.fingerprint if pack is not None else None
            if pack is not None and pack.core is not None:
                result['assistant']['core_pack_fingerprint'] = pack.core.fingerprint
            result['templates'] = {'fingerprint': templates.fingerprint}
            if decision_rules is not None:
                result['rules'] = {'fingerprint': decision_rules.fingerprint}
            app = config.code_repro.app_server
            choice = effective_model(app, secrets_store.SecretsStore(config.secrets))
            app_result = result["code_repro"]["app_server"]
            app_result.update(effective_model=choice.model, model_source=choice.source,
                              effective_effort=choice.effort, effort_source=choice.effort_source,
                              model_override_state=choice.state)
            if choice.state not in ("none", "ok"):
                print(f"WARNING: code_repro.app_server model override {choice.state}; using default",
                      file=sys.stderr)
            problem = None
            if config.code_repro.transport == "app_server":
                has_unix = hasattr(socket, "AF_UNIX")
                app_result.update(socket_exists=os.path.exists(app.socket), af_unix=has_unix)
                if config.code_repro.enabled and not has_unix:
                    problem = "code_repro.transport: app_server needs AF_UNIX, which this platform lacks"
                elif config.code_repro.enabled and not app_result["socket_exists"]:
                    problem = f"code_repro.app_server.socket: {app.socket} does not exist"
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if problem is not None:
                print(f"ConfigError: {problem}", file=sys.stderr)
                return 2
            return 0
        if args.command == "run":
            # The shared model transport otherwise prefers a matching ambient override.
            # This is a dedicated service process; its only source is the configured file.
            for name in secrets_store.MODEL_ENV_OVERRIDES:
                if name in os.environ:
                    del os.environ[name]
        config = load_config(args.config)
        if args.command == "login":
            validate_data_directories(config)
            from .telegram_io import login
            with ProcessLock(Path(config.db_path).parent):
                asyncio.run(login(config))
        else:
            templates, decision_rules, pack = _runtime_assets(config)
            logging.getLogger(__name__).info('templates fingerprint=%s', templates.fingerprint)
            if decision_rules is not None:
                logging.getLogger(__name__).info('rules fingerprint=%s', decision_rules.fingerprint)
                logging.getLogger(__name__).info('assistant pack fingerprint=%s', pack.fingerprint)
                if pack.core is not None:
                    logging.getLogger(__name__).info('assistant core pack fingerprint=%s', pack.core.fingerprint)
            validate_data_directories(config)
            # Lock before opening the store: a second process must not recover
            # another process's in-flight records.
            with ProcessLock(Path(config.db_path).parent):
                check_before_recovery(config.db_path, rules_mode=decision_rules is not None,
                                      allow_preview=config.mode == 'dry-run' and config.code_repro.enabled)
                store = Store(config.db_path)
                store.assistant_pack_fingerprint = pack.fingerprint if pack is not None else None
                pipeline = None
                try:
                    if decision_rules is not None:
                        from .code_repro_store import recover_orphan_jobs

                        with store.transaction() as connection:
                            recover_orphan_jobs(connection, now=store.clock())
                    if config.topic_memory_enabled or config.autonomous_enabled:
                        store.enable_topic_registry()
                    from .telegram_io import run
                    # Fail at startup, not per window, when the topics prompt is not installed.
                    classifier = _build_classifier(config, store)
                    github = (GitHubIssues(config.gh_repo, config.gh_token)
                              if config.mode == "live" else None)
                    # GĐ1 uses the CLI uploader unless a test injects an editor.
                    editor = uploader = None
                    if config.mode == "live":
                        if editor_factory is None:
                            uploader = GhCliUploader(config.gh_repo, config.gh_token)
                        else:
                            editor = editor_factory(store, config)
                            from .editor_supervisor import SupervisedEditor
                            if (not isinstance(editor, SupervisedEditor) or editor.store is not store
                                    or editor.rehearsal or editor.repo != config.gh_repo):
                                raise ValueError("A verified live editor supervisor is required")
                            # Local lifecycle recovery never retries an external operation.
                            editor.recover()
                    pipeline_options = {'rules_snapshot': decision_rules, 'assistant_pack': pack} if decision_rules is not None else {}
                    if github is not None and config.code_repro.enabled:
                        try:
                            private_chat_allowed = github.private_creation_destination_verified() is True
                        except GitHubError:
                            private_chat_allowed = False
                        if not private_chat_allowed:
                            logging.getLogger(__name__).warning(
                                'Private ticket destination not verified; applying TG-31 chat redaction')
                        pipeline_options['private_chat_allowed'] = private_chat_allowed
                    pipeline = Pipeline(config, store, classifier, github, uploader=uploader, editor=editor, **pipeline_options)
                    asyncio.run(run(config, pipeline))
                finally:
                    if pipeline is not None and pipeline.assistant_runtime is not None:
                        pipeline.assistant_runtime.close()
                    try:
                        from .classification_log import flush
                        flush(store)
                    except Exception as error:
                        logging.getLogger(__name__).warning('Classification shutdown flush failed exception=%s',
                                                            type(error).__name__)
                    store.close()
        return 0
    except KeyboardInterrupt:
        return 130
    except (ConfigError, secrets_store.SecretError) as error:
        print(f"ConfigError: {error}", file=sys.stderr)
        return 2
    except TemplateError as error:
        print(f"TemplateError: {error}", file=sys.stderr)
        return 2
    except (RulesError, assistant_pack.AssistantPackError) as error:
        print(f"RulesError: {error}", file=sys.stderr)
        return 2
    except RulesHalt as error:
        print(f"RulesHalt: {error}", file=sys.stderr)
        return 2
    except AlreadyRunning:
        print("AlreadyRunning: Telegram triage service is already running", file=sys.stderr)
        return 3
    except Exception as error:
        logging.getLogger(__name__).error("Command failed exception=%s", type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
