"""Private Admin-to-Listener socket. Both systemd units run as tglistener."""

import asyncio
import json
import logging
import os
import socket
import struct
import time
from pathlib import Path

from . import secret_ipc
from .projects import ProjectError

LOG = logging.getLogger(__name__)
OPERATIONS = {"list", "scan", "freeze", "check", "save", "drafts", "main-preview"}
# Only the dedicated Owner endpoints may issue these, never the generic /api/secrets/projects/* proxy.
TICKET_OPERATIONS = {"manual-capability", "create-ticket", "confirm-analysis"}
CONTROL = Path("/run/tg-triage-main/control.sock")
REQUEST_LIMIT = 32768
RESPONSE_LIMIT = 2**21


def socket_path(db_path):
    return Path(db_path).parent / "projects.sock"


def verify_peer(conn, *, admin, control=False):
    # Other units run under the same Unix user. Pin the opposite systemd unit
    # and its primary group, just as the existing credentials service does.
    import grp

    if control:
        import pwd
        uid = 0 if admin else pwd.getpwnam("tglistener").pw_uid
        cgroup = b"0::/system.slice/tg-triage-secretd.service" if admin else b"0::/system.slice/tg-triage.service"
        group = secret_ipc.ADMIN_GROUP if admin else "tglistener"
        return secret_ipc.Peer.connect(conn, uid=uid, gid=grp.getgrnam(group).gr_gid, cgroup=cgroup)
    group = secret_ipc.ADMIN_GROUP if admin else "tglistener"
    cgroup = secret_ipc.ADMIN_CGROUP if admin else b"0::/system.slice/tg-triage.service"
    return secret_ipc.Peer.connect(conn, uid=os.getuid(), gid=grp.getgrnam(group).gr_gid, cgroup=cgroup)


def request(db_path, op, args):
    if not hasattr(socket, "AF_UNIX"):
        raise OSError("Unix socket unavailable")
    deadline = time.monotonic() + 45
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(2)
        conn.connect(str(socket_path(db_path)))
        with verify_peer(conn, admin=False):
            secret_ipc.send_frame(conn, dict(op=op, args=args), deadline, REQUEST_LIMIT)
            return secret_ipc.read_frame(conn, deadline, RESPONSE_LIMIT)


def control_request(op, args, *, pid=None):
    deadline = time.monotonic() + 2
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(1)
        conn.connect(str(CONTROL))
        with verify_peer(conn, admin=False, control=True) as peer:
            if pid is not None and pid != peer.pid:
                raise PermissionError("wrong bot instance")
            secret_ipc.send_frame(conn, dict(op=op, args=args), deadline, REQUEST_LIMIT)
            return secret_ipc.read_frame(conn, deadline, RESPONSE_LIMIT)


async def serve(db_path, command, *, control=False):
    path = CONTROL if control else socket_path(db_path)
    if path.is_socket():
        path.unlink()  # The process lock is held by this Listener.

    async def handle(reader, writer):
        try:
            with verify_peer(writer.get_extra_info("socket"), admin=True, control=control) as peer:
                async with asyncio.timeout(5):
                    size, = struct.unpack("!I", await reader.readexactly(4))
                    if not 1 <= size <= REQUEST_LIMIT:
                        return
                    message = secret_ipc.decode_object(await reader.readexactly(size))
                    if await reader.read(1):
                        return
                peer.check()
            try:
                permitted = {"take", "ready"} if control else OPERATIONS | TICKET_OPERATIONS
                if message.get("op") not in permitted or not isinstance(message.get("args"), dict):
                    raise ProjectError("bad_request")
                response = await command(message["op"], message["args"])
            except ProjectError as exc:
                response = {"error": str(exc)}
            except Exception as exc:
                LOG.warning("Project command failed exception=%s", type(exc).__name__)
                response = {"error": "unavailable"}
            frame = json.dumps(response, ensure_ascii=False).encode()
            if len(frame) > RESPONSE_LIMIT:
                frame = b'{"error":"limit"}'
            writer.write(struct.pack("!I", len(frame)) + frame)
            await asyncio.wait_for(writer.drain(), 5)
        except (OSError, TypeError, ValueError, asyncio.IncompleteReadError, secret_ipc.RemoteError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_unix_server(handle, path=str(path), start_serving=False)
    try:
        path.chmod(0o666 if control else 0o600)  # Both endpoints authenticate the peer unit.
        await server.start_serving()
        return server
    except BaseException:
        server.close()
        raise
