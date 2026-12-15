"""Egress CONNECT proxy for the bug canary (stdlib only, Python >= 3.12).

Started by systemd socket activation (listening AF_UNIX socket on fd 3):

    /usr/bin/python3 -I -B /opt/agentfleet/tg-bug/proxy.py --policy github|nexora

Only ``CONNECT host:443`` is served.  Every decision is a pure function so it can
be tested without sockets; the socket code below only wires them together.
Payload bytes are never logged.
"""

import argparse
import ipaddress
import logging
import os
import re
import selectors
import signal
import socket
import struct
import sys
import threading
from dataclasses import dataclass

# listener/editor/live.mjs:11-12 (cdn + statics sets) and listener/editor/boundary.mjs:4-5.
GITHUB_HOSTS = frozenset({
    'github.com',
    'github-production-user-asset-6210df.s3.amazonaws.com',
    'objects.githubusercontent.com',
    'private-user-images.githubusercontent.com',
    'user-images.githubusercontent.com',
    'github.githubassets.com',
    'avatars.githubusercontent.com',
})
# listener/editor/capture.mjs:11 (web, api).
NEXORA_HOSTS = frozenset({'nexoratouch.com', 'api.nexoratouch.com'})

ALLOWED_PORT = 443
MAX_HEADER = 8192
MAX_TUNNELS = 16
CONNECT_TIMEOUT = 10.0
HEADER_TIMEOUT = 10.0
IDLE_TIMEOUT = 120.0
CHUNK = 65536


@dataclass(frozen=True)
class Policy:
    name: str
    hosts: frozenset
    uid: int


POLICIES = {
    'github': Policy('github', GITHUB_HOSTS, 994),   # tglistener
    'nexora': Policy('nexora', NEXORA_HOSTS, 966),   # tg-bug-gd2play
}

REASONS = {200: 'Connection Established', 400: 'Bad Request', 403: 'Forbidden', 405: 'Method Not Allowed',
           431: 'Request Header Fields Too Large', 502: 'Bad Gateway', 503: 'Service Unavailable'}

_AUTHORITY = re.compile(r'([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?):([0-9]{1,5})')
_HEADER_LINE = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+:[^\x00-\x08\x0a-\x1f\x7f]*")

log = logging.getLogger('tg-bug-proxy')


class Refusal(Exception):
    """A request refused with an HTTP status."""

    def __init__(self, status, decision):
        super().__init__(decision)
        self.status, self.decision = status, decision


def uid_allowed(policy, uid):
    return type(uid) is int and uid == policy.uid


def admit(active, limit=MAX_TUNNELS):
    """True when one more tunnel fits under the concurrency limit."""
    return active < limit


def host_allowed(policy, host):
    return host in policy.hosts


def parse_connect(data):
    """Parse the bytes received up to the first blank line into (host, port).

    Raises Refusal(status, decision).  ``data`` may include bytes after the blank line.
    """
    end = data.find(b'\r\n\r\n')
    if end < 0:
        if len(data) >= MAX_HEADER:
            raise Refusal(431, 'header-too-large')
        raise Refusal(400, 'bad-request')
    if end + 4 > MAX_HEADER:
        raise Refusal(431, 'header-too-large')
    try:
        lines = data[:end].decode('ascii').split('\r\n')
    except UnicodeDecodeError:
        raise Refusal(400, 'bad-request') from None
    parts = lines[0].split(' ')
    if parts[0] != 'CONNECT':
        raise Refusal(405, 'method')
    if len(parts) != 3 or parts[2] != 'HTTP/1.1':
        raise Refusal(400, 'bad-request')
    found = _AUTHORITY.fullmatch(parts[1])
    if not found or any(not _HEADER_LINE.fullmatch(line) for line in lines[1:]):
        raise Refusal(400, 'bad-request')
    host, port = found.group(1).lower(), int(found.group(2))
    if port != ALLOWED_PORT:
        raise Refusal(403, 'port')
    return host, port


def address_refused(address):
    """True for anything that is not a plain global unicast address."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def addresses_ok(addresses):
    """Every resolved address must be acceptable; an empty answer is refused."""
    return bool(addresses) and not any(address_refused(a) for a in addresses)


def reply(status):
    if status == 200:
        return b'HTTP/1.1 200 Connection Established\r\n\r\n'
    return ('HTTP/1.1 %d %s\r\nConnection: close\r\nContent-Length: 0\r\n\r\n' % (status, REASONS[status])).encode('ascii')


def peer_uid(conn):
    option = getattr(socket, 'SO_PEERCRED', 17)
    _pid, uid, _gid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, option, struct.calcsize('3i')))
    return uid


def read_head(conn):
    conn.settimeout(HEADER_TIMEOUT)
    data = b''
    while b'\r\n\r\n' not in data and len(data) < MAX_HEADER:
        chunk = conn.recv(MAX_HEADER - len(data))
        if not chunk:
            break
        data += chunk
    return data


def resolve(host):
    infos = socket.getaddrinfo(host, ALLOWED_PORT, type=socket.SOCK_STREAM)
    return [(info[0], info[4][0]) for info in infos]


def open_upstream(host):
    """Resolve, vet every address, then connect to a vetted address (no re-resolution)."""
    try:
        resolved = resolve(host)
    except OSError:
        raise Refusal(502, 'resolve-failed') from None
    if not addresses_ok([address for _, address in resolved]):
        raise Refusal(403, 'address')
    for family, address in resolved:
        upstream = socket.socket(family, socket.SOCK_STREAM)
        try:
            upstream.settimeout(CONNECT_TIMEOUT)
            upstream.connect((address, ALLOWED_PORT))
            return upstream
        except OSError:
            upstream.close()
    raise Refusal(502, 'connect-failed')


def splice(a, b, idle=IDLE_TIMEOUT):
    """Copy bytes both ways until both sides close or nothing moves for ``idle`` seconds.

    Returns (bytes a->b, bytes b->a).
    """
    sizes = {a: 0, b: 0}
    peer = {a: b, b: a}
    selector = selectors.DefaultSelector()
    for sock in (a, b):
        sock.settimeout(idle)
        selector.register(sock, selectors.EVENT_READ)
    try:
        while selector.get_map():
            events = selector.select(idle)
            if not events:
                break
            for key, _ in events:
                src = key.fileobj
                try:
                    chunk = src.recv(CHUNK)
                    if chunk:
                        peer[src].sendall(chunk)
                        sizes[src] += len(chunk)
                        continue
                except OSError:
                    pass
                selector.unregister(src)
                try:
                    peer[src].shutdown(socket.SHUT_WR)
                except OSError:
                    pass
    finally:
        selector.close()
    return sizes[a], sizes[b]


class Server:
    def __init__(self, policy, listener):
        self.policy, self.listener = policy, listener
        self.active = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()

    def serve(self):
        self.listener.settimeout(1.0)
        while not self.stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                if self.stop.is_set():
                    break
                raise
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()

    def handle(self, conn):
        uid, host, decision, moved, counted = -1, '-', 'error', 0, False
        upstream = None
        try:
            uid = peer_uid(conn)
            if not uid_allowed(self.policy, uid):
                decision = 'deny-uid'
                return
            with self.lock:
                counted = admit(self.active)
                if counted:
                    self.active += 1
            if not counted:
                decision = 'busy'
                conn.sendall(reply(503))
                return
            data = read_head(conn)
            host, _ = parse_connect(data)
            if not host_allowed(self.policy, host):
                raise Refusal(403, 'host')
            upstream = open_upstream(host)
            conn.sendall(reply(200))
            rest = data[data.find(b'\r\n\r\n') + 4:]
            if rest:
                upstream.sendall(rest)
            out, back = splice(conn, upstream)
            moved = len(rest) + out + back
            decision = 'allow'
        except Refusal as refusal:
            decision = refusal.decision
            try:
                conn.sendall(reply(refusal.status))
            except OSError:
                pass
        except Exception:
            decision = 'error'
        finally:
            if counted:
                with self.lock:
                    self.active -= 1
            for sock in (upstream, conn):
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
            log.info('uid=%s host=%s decision=%s bytes=%d', uid, host, decision, moved)


def listener_from_systemd(environ=os.environ):
    if environ.get('LISTEN_PID') != str(os.getpid()) or environ.get('LISTEN_FDS') != '1':
        raise SystemExit('expected exactly one socket-activated fd (LISTEN_PID/LISTEN_FDS)')
    return socket.socket(fileno=3)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--policy', required=True, choices=sorted(POLICIES))
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format='%(message)s')
    server = Server(POLICIES[args.policy], listener_from_systemd())
    signal.signal(signal.SIGTERM, lambda *_: server.stop.set())
    server.serve()
    server.listener.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
