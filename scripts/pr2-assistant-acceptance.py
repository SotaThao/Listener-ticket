#!/usr/bin/env python3
"""PR-2 release-only synthetic decide acceptance; the pinned corpus contains no customer data."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from functools import partial
from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import json
import logging
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import zlib

p8 = import_module('eval-assistant-p8')

from tg_triage import assistant_app_server, codex_app_server
from tg_triage.models import IncomingMessage
from tg_triage.router_transport import RouterError
from tg_triage.store import Store


WINDOW_S = 1200
BOT = 'tg-triage.service'
ADMIN = 'tg-triage-admin.service'
HELPER = 'tg-triage-secretd.service'
SOCKET = 'tg-triage-codex-app.socket'

# Category, issue evidence, expected state/rule, and optional target or pixel-only text.
# Seeds and expected decisions are frozen together. Only wording, pixels and trusted reply
# evidence enter the packet. The last columns are read exclusively by the grader.
CORPUS = (
    ('text', 'Màn hình tồn kho bị treo ở bước bấm Lưu sau khi nhập SKU giả.', 'READY', 'R9', None),
    ('text', 'Máy in ở quầy kiểm thử in giấy trắng khi bấm In hóa đơn giả.', 'READY', 'R9', None),
    ('text', 'Trang danh sách sản phẩm bị trắng sau khi bật bộ lọc Hết hàng.', 'READY', 'R9', None),
    ('missing', 'Màn hình đơn hàng có lỗi, nhờ xem giúp.', 'NEED_INFO', 'R12', None),
    ('missing', 'Máy in nhãn đang có lỗi, kiểm tra giúp em.', 'NEED_INFO', 'R12', None),
    ('missing', 'Chức năng tìm sản phẩm có lỗi, nhờ kiểm tra.', 'NEED_INFO', 'R12', None),
    ('duplicate', 'Bổ sung cho lỗi máy in nhãn ở ticket này: in lần thứ hai vẫn ra giấy trắng.', 'APPEND', 'R6', 801),
    ('duplicate', 'Mình gặp đúng lỗi bộ lọc ở ticket này trên máy thử thứ hai.', 'APPEND', 'R6', 802),
    ('duplicate', 'Bổ sung cho lỗi lưu đơn ở ticket này: chỉ tái hiện khi đơn có hai dòng.', 'APPEND', 'R6', 803),
    ('image', 'Máy quét kho báo lỗi khi đọc nhãn mẫu. Mã lỗi hiển thị trong ảnh.', 'READY', 'R9', 'E101'),
    ('image', 'Máy in nhãn báo lỗi sau khi bấm In. Mã lỗi hiển thị trong ảnh.', 'READY', 'R9', 'E202'),
    ('image', 'Màn hình thanh toán báo lỗi khi bấm Xác nhận. Mã lỗi hiển thị trong ảnh.', 'READY', 'R9', 'E303'),
    ('link', 'https://example.invalid/fixture/alpha', 'CHAT', 'R7', None),
    ('link', 'https://example.invalid/fixture/bravo', 'CHAT', 'R7', None),
    ('link', 'https://example.invalid/fixture/charlie', 'CHAT', 'R7', None),
)
EXPECTED_COUNTS = {'text': 3, 'missing': 3, 'duplicate': 3, 'image': 3, 'link': 3}


class GateError(Exception):
    """A fixed operator-facing failure code."""


def _png(code):
    """Render the synthetic display with a fixed block font, without host fonts or image libraries."""
    glyphs = {
        'E': ('111', '100', '111', '100', '111'),
        '0': ('111', '101', '101', '101', '111'),
        '1': ('010', '110', '010', '010', '111'),
        '2': ('111', '001', '111', '100', '111'),
        '3': ('111', '001', '111', '001', '111'),
    }
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
    glyph_rows = ['00' + '0'.join(glyphs[ch][row] for ch in code) + '00' for row in range(5)]
    blank = '0' * len(glyph_rows[0])
    rows = [blank, blank, *glyph_rows, blank, blank]
    raw = b''.join((b'\0' + b''.join((b'\xff' if pixel == '1' else b'\x10') * 24 for pixel in row)) * 8
                   for row in rows)
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('!2I5B', len(blank) * 8, len(rows) * 8, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def _make_job(config, snapshot, rules, directory, row, index):
    category, message, _, _, evidence = row
    reply_targets, images = {}, {}
    source = IncomingMessage(chat_id=-1000009000000-index, message_id=1,
        received_at=datetime(2026, 1, 1, tzinfo=timezone.utc), sender_id=1,
        sender_name='Synthetic acceptance', text=message,
        has_image=category == 'image', reply_to_id=99 if category == 'duplicate' else None)
    if category == 'duplicate':
        reply_targets[1] = (evidence, 'open')
    if category == 'image':
        path = directory / f'display-{index}.png'
        path.write_bytes(_png(evidence))
        images[1] = path
    return p8.decide_job(config, snapshot, rules, [source], images=images, reply_targets=reply_targets)


def _matches(row, groups, metrics):
    if (metrics['outcome'] != 'done' or metrics['error_class'] is not None
            or len(groups) != 1 or metrics['guard_violations'] or metrics['sent_calls'] < 1
            or len(metrics['calls']) != metrics['sent_calls']
            or any(call['provider'] != 'app_server' or call['error_class'] is not None
                   for call in metrics['calls'])):
        return False
    group = groups[0]
    category, _, state, rule, evidence = row
    if (tuple(group.message_ids), group.state, group.rule) != ((1,), state, rule):
        return False
    if state == 'APPEND':
        return (group.target == {'basis': 'reply', 'number': evidence}
                and group.issue is None and group.question is None)
    if state == 'READY':
        observed = (group.issue or {}).get('fields', {}).get('observed', {})
        return (group.target is None and group.template == 'bug' and bool(observed)
                and (category != 'image' or (evidence in observed['value'] and 1 in observed['source_ids'])))
    if state == 'NEED_INFO':
        return group.target is None and group.question is not None
    return all(value is None for value in (group.target, group.issue, group.template, group.question))


def _verify_inputs(args):
    stage = args.stage.resolve()
    package = Path(codex_app_server.__file__).resolve()
    if (Path(__file__).resolve() != stage / 'source/scripts/pr2-assistant-acceptance.py'
            or Path(p8.__file__).resolve() != stage / 'source/scripts/eval-assistant-p8.py'
            or package != stage / 'source/listener/src/tg_triage/codex_app_server.py'):
        raise GateError('wrong_source_tree')
    manifest = stage / 'build.json'
    if sha256(manifest.read_bytes()).hexdigest() != args.manifest_sha256:
        raise GateError('wrong_manifest')
    spec = spec_from_file_location('reviewed_stage_builder', args.builder)
    builder = module_from_spec(spec)
    spec.loader.exec_module(builder)
    verified = builder.verify_stage(stage, 'listener')
    if (verified['commit'] != args.commit or verified['wheel_sha256'] != args.wheel_sha256
            or verified['source_archive_sha256'] != args.source_sha256):
        raise GateError('wrong_artifact')
    if sha256(args.config.read_bytes()).hexdigest() != args.config_sha256:
        raise GateError('wrong_config')
    config = p8.offline_config(args.config)
    if sha256(args.config.read_bytes()).hexdigest() != args.config_sha256:
        raise GateError('wrong_config')
    return config


def _systemctl(*args):
    return subprocess.run(['systemctl', *args], check=True, capture_output=True, text=True, timeout=10).stdout.strip()


def _preflight():
    """Check the live acceptance window before enabling any App Server binding."""
    if sys.platform != 'linux':
        raise GateError('linux_required')
    import grp
    import pwd

    if (os.geteuid(), os.getegid()) != (pwd.getpwnam('tglistener').pw_uid, grp.getgrnam('tgcodex').gr_gid):
        raise GateError('wrong_process_identity')
    _check_units()


def _check_units():
    if any(_systemctl('show', unit, '-p', 'ActiveState', '--value') != 'inactive'
           for unit in (BOT, ADMIN, HELPER)):
        raise GateError('client_services_active')
    if _systemctl('show', SOCKET, '-p', 'ActiveState', '--value') != 'active':
        raise GateError('socket_inactive')
    if _systemctl('list-units', '--no-legend', '--plain', 'tg-triage-codex-app@*'):
        raise GateError('relay_session_active')


def _account_connector(expected, connector=codex_app_server._connect_rpc):
    @contextmanager
    def connect(*args, **options):
        with connector(*args, **options) as (rpc, deadline):
            if rpc.account_fingerprint != expected:
                raise RouterError('auth')
            yield rpc, deadline
    return connect


def _run_in_store(config, directory, bind, *, window_end, clock=time.monotonic):
    if Counter(row[0] for row in CORPUS) != EXPECTED_COUNTS or len({row[1] for row in CORPUS}) != 15:
        raise GateError('bad_corpus')
    if (not config.assistant.enabled or config.assistant.authority != 'decide'
            or config.assistant.mode != 'live' or not config.decision_rules_enabled
            or not config.assistant.app_server.model):
        raise GateError('wrong_decide_config')
    if not (config.model.cloud_consent and config.model.cloud_image_consent):
        raise GateError('positive_consent_missing')
    if config.assistant.app_server.max_images < 1 or config.attachments.max_per_case < 1:
        raise GateError('image_cap_incompatible')
    # The production extractor, pack, per-batch budgets, model and socket settings stay in use.
    # Isolate the acceptance from real group IDs, credentials, DB and alternate providers.
    config = replace(config, mode='dry-run', gh_repo='example/pr2-acceptance', gh_token='',
                     model=replace(config.model, provider='ollama'), db_path=str(directory / 'acceptance.db'),
                     assistant=replace(config.assistant, decide_chat_ids=(), github_token=None, github_repos=()))
    snapshot, pack = p8._load_decision_rules(), p8.load_pack('decide', config.assistant.pack_mode)
    def no_egress(*args, **kwargs):
        raise AssertionError('consent_negative_egress')

    # Every case is independent. The consent negatives use a binding that trips if even bound.
    with closing(Store(config.db_path)) as store:
        rules = p8.rule_lookup(config.db_path, pack.text, snapshot)
        for index, (row, text_consent) in enumerate(((CORPUS[0], False), (CORPUS[9], True)), 101):
            denied = replace(config, model=replace(config.model, cloud_consent=text_consent, cloud_image_consent=False))
            runtime = p8.decide_runtime(denied, store, pack, None, bind=no_egress)
            try:
                job = _make_job(denied, snapshot, rules, directory, row, index)
                groups, metrics = p8.decide_result(runtime, store, job)
                if (groups or metrics['outcome'] != 'infra' or metrics['error_class'] != 'cloud_consent'
                        or metrics['sent_calls'] != 0 or metrics['model_calls'] != 0 or metrics['calls']
                        or runtime.attempts.status(job['fingerprint']) != 'WAIT_INFRA'):
                    raise GateError('consent_negative_failed')
            finally:
                runtime.close()

        runtime = p8.decide_runtime(config, store, pack, None, bind=bind)
        results = {name: dict(total=3, run=0, passed=0) for name in EXPECTED_COUNTS}
        sends = 0
        try:
            for index, row in enumerate(CORPUS, 1):
                if clock() >= window_end:
                    break
                result = results[row[0]]
                job = _make_job(config, snapshot, rules, directory, row, index)
                for message in job['sources']:
                    store.enqueue(message)
                job['deadline'] = min(clock() + job.pop('deadline_s'), window_end)
                groups, metrics = p8.decide_result(runtime, store, job)
                result['run'] += 1
                sends += metrics['sent_calls']
                result['passed'] += _matches(row, groups, metrics)
        finally:
            runtime.close()
    passed = sum(item['passed'] for item in results.values())
    return {'outcome': 'pass' if passed == 15 and clock() < window_end else 'fail',
            'passed': passed, 'total': 15, 'consent_negatives': 2, 'sent_calls': sends, 'categories': results}


def main(argv=None, *, verify=_verify_inputs, preflight=_preflight, connector=codex_app_server._connect_rpc):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('stage', 'builder', 'config'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('commit', 'manifest-sha256', 'wheel-sha256', 'source-sha256', 'config-sha256', 'account-sha256'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--confirm-synthetic-remote', action='store_true')
    args = parser.parse_args(argv)

    try:
        if not args.confirm_synthetic_remote:
            raise GateError('synthetic_permission_required')
        for name in ('commit', 'manifest_sha256', 'wheel_sha256', 'source_sha256', 'config_sha256', 'account_sha256'):
            value = getattr(args, name)
            if len(value) != (40 if name == 'commit' else 64) or any(c not in '0123456789abcdef' for c in value):
                raise GateError('invalid_identity')
        config = verify(args)
        preflight()
        bind = partial(assistant_app_server.bind_decide_chat, connect=_account_connector(args.account_sha256, connector))
        with tempfile.TemporaryDirectory(prefix='pr2-synthetic-acceptance-') as directory:
            report = _run_in_store(config, Path(directory), bind, window_end=time.monotonic() + WINDOW_S)
        print(json.dumps(report, sort_keys=True))
        return 0 if report['outcome'] == 'pass' else 3
    except Exception as error:
        reason = str(error) if isinstance(error, GateError) else 'acceptance_error'
        print(json.dumps({'outcome': 'fail', 'reason': reason}))
        return 2


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    sys.exit(main())
