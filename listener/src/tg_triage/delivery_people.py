"""Live merge authority across the Admin/worker uid boundary.

The worker never reads password hashes. Only Admin owns the setgid revoke directory.
A grant generation contributes to the immutable command id: a later grant cannot
authorise an older click, even after removal and re-grant in the same second.
"""
from contextlib import contextmanager
import os
import re
import socket
import socketserver
import threading

from . import admin_people as people, delivery_files as files
from .delivery_profiles import NEXORA

SOCKET = "people.sock"


class Pending(Exception):
    """No authoritative reply. Keep the approval but do not write to GitHub."""


def command_id(store, action, ticket, revision, payload, actor, grant=None):
    fields = [str(store), action, str(ticket), str(revision), files.canonical(payload).decode()]
    if actor != people.OWNER and action in ("execute", "approve_patch", "merge"):
        fields.extend((actor, grant or "manual"))
    return files.digest("|".join(fields))


def can_merge(paths, approval, target=None):
    """Return a decision or raise Pending if Admin could not make one."""
    if not approval:
        return False
    actor = approval["actor"]
    if actor == people.OWNER:
        return True
    if target not in (None, "staging"):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(0.75)
            conn.connect(os.fspath(paths.revoke / SOCKET))
            conn.sendall((actor + ":" + approval["command_id"]).encode("ascii"))
            conn.shutdown(socket.SHUT_WR)
            answer = conn.recv(2)
    except (AttributeError, OSError, ValueError, KeyError, TypeError):
        raise Pending() from None
    if answer not in (b"0", b"1"):
        raise Pending()
    return answer == b"1"


def all_can_merge(paths, approvals):
    # A linked PR carries one copy of the same command per ticket.
    seen = set()
    for approval in approvals:
        if not approval:
            return False
        key = approval["actor"], approval["command_id"]
        if key not in seen and not can_merge(paths, approval):
            return False
        seen.add(key)
    return bool(seen)


@contextmanager
def serve(accounts, paths, project):
    """One bit per request. The socket inherits the worker group of revoke/."""
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                self.connection.settimeout(0.5)
                request = self.rfile.read(87)
                if not re.fullmatch(rb"admin-ui\.[a-f0-9]{12}:[a-f0-9]{64}", request):
                    return
                actor, key = request.decode().split(":")
                c = files.read_json(paths.commands / (key + ".json"), 16384)
                person = accounts.person(actor, strict=True)
                target = c["payload"].get("target")
                if (actor == people.OWNER or actor != c["actor"] or c["action"] not in ("merge", "execute", "approve_patch")
                        or project == NEXORA and c["action"] != "merge"
                        or not people.allowed(person, "merge", project, target)):
                    self.connection.sendall(b"0")
                    return
                expected = command_id(c["store"], c["action"], c["ticket"], c["revision"], c["payload"],
                                      actor, person["merge"][project])
                self.connection.sendall(b"1" if key == expected == c["command_id"] else b"0")
            except (people.Unavailable, OSError, TypeError, KeyError, ValueError, AttributeError, RecursionError):
                return

    address = paths.revoke / SOCKET
    if address.is_socket():
        address.unlink()
    with socketserver.UnixStreamServer(os.fspath(address), Handler) as server:
        os.chmod(address, 0o660)
        thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()
            address.unlink(missing_ok=True)
