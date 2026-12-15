"""Decision functions of the bug-canary egress proxy; socket parts are Linux-only."""

import socket
import sys
import threading
import unittest

from .bug_canary import proxy


def connect(target='github.com:443', method='CONNECT', version='HTTP/1.1', extra=''):
    return ('%s %s %s\r\nHost: %s\r\n%s\r\n' % (method, target, version, target, extra)).encode('ascii')


class AllowlistTests(unittest.TestCase):
    def test_github_policy_hosts_are_exact(self):
        policy = proxy.POLICIES['github']
        self.assertEqual(policy.uid, 994)
        self.assertEqual(policy.hosts, frozenset({
            'github.com', 'github-production-user-asset-6210df.s3.amazonaws.com',
            'objects.githubusercontent.com', 'private-user-images.githubusercontent.com',
            'user-images.githubusercontent.com', 'github.githubassets.com', 'avatars.githubusercontent.com'}))

    def test_nexora_policy_hosts_are_exact(self):
        policy = proxy.POLICIES['nexora']
        self.assertEqual(policy.uid, 966)
        self.assertEqual(policy.hosts, frozenset({'nexoratouch.com', 'api.nexoratouch.com'}))

    def test_policies_do_not_cross(self):
        github, nexora = proxy.POLICIES['github'], proxy.POLICIES['nexora']
        self.assertTrue(proxy.host_allowed(github, 'github.com'))
        self.assertFalse(proxy.host_allowed(nexora, 'github.com'))
        self.assertTrue(proxy.host_allowed(nexora, 'api.nexoratouch.com'))
        self.assertFalse(proxy.host_allowed(github, 'api.nexoratouch.com'))

    def test_lookalike_and_ip_hosts_are_not_allowed(self):
        github = proxy.POLICIES['github']
        for host in ('github.com.evil.test', 'evilgithub.com', 'api.github.com', '140.82.112.3', 'github.com.', ''):
            self.assertFalse(proxy.host_allowed(github, host), host)


class ParseConnectTests(unittest.TestCase):
    def test_valid_request_is_lowercased(self):
        self.assertEqual(proxy.parse_connect(connect('GitHub.com:443')), ('github.com', 443))

    def test_extra_headers_and_trailing_bytes_are_accepted(self):
        data = connect(extra='Proxy-Connection: keep-alive\r\nUser-Agent: Chrome/1\r\n') + b'\x16\x03\x01'
        self.assertEqual(proxy.parse_connect(data), ('github.com', 443))

    def refusal(self, data):
        with self.assertRaises(proxy.Refusal) as caught:
            proxy.parse_connect(data)
        return caught.exception.status, caught.exception.decision

    def test_other_methods_are_405(self):
        for method in ('GET', 'POST', 'HEAD', 'connect'):
            self.assertEqual(self.refusal(connect(method=method)), (405, 'method'), method)
        self.assertEqual(self.refusal(b'GET http://github.com/ HTTP/1.1\r\n\r\n'), (405, 'method'))

    def test_wrong_port_is_403(self):
        for port in ('80', '8443', '0', '65535'):
            self.assertEqual(self.refusal(connect('github.com:' + port)), (403, 'port'), port)

    def test_header_over_8kb_is_431(self):
        self.assertEqual(self.refusal(connect(extra='X-Pad: ' + 'a' * 9000 + '\r\n')), (431, 'header-too-large'))
        self.assertEqual(self.refusal(b'CONNECT github.com:443 HTTP/1.1\r\n' + b'a' * proxy.MAX_HEADER), (431, 'header-too-large'))

    def test_header_just_under_limit_is_accepted(self):
        pad = 'X-Pad: ' + 'a' * 100 + '\r\n'
        data = connect(extra=pad)
        room = proxy.MAX_HEADER - len(data) - 7
        data = connect(extra='X-Pad: ' + 'a' * room + '\r\n')
        self.assertLessEqual(len(data), proxy.MAX_HEADER)
        self.assertEqual(proxy.parse_connect(data), ('github.com', 443))

    def test_malformed_requests_are_400(self):
        cases = (b'', b'CONNECT github.com:443 HTTP/1.1\r\n', b'CONNECT github.com:443\r\n\r\n',
                 b'CONNECT github.com HTTP/1.1\r\n\r\n', b'CONNECT :443 HTTP/1.1\r\n\r\n',
                 b'CONNECT github.com:443 HTTP/1.0\r\n\r\n', b'CONNECT github.com:443  HTTP/1.1\r\n\r\n',
                 b'CONNECT [::1]:443 HTTP/1.1\r\n\r\n', b'CONNECT github.com:443abc HTTP/1.1\r\n\r\n',
                 b'CONNECT git hub.com:443 HTTP/1.1\r\n\r\n', b'CONNECT github.com:443 HTTP/1.1\r\nno-colon\r\n\r\n',
                 b'CONNECT github.com:443 HTTP/1.1\r\nX: a\x00b\r\n\r\n', 'CONNECT githüb.com:443 HTTP/1.1\r\n\r\n'.encode('utf8'))
        for data in cases:
            self.assertEqual(self.refusal(data), (400, 'bad-request'), data)


class AddressTests(unittest.TestCase):
    def test_non_global_addresses_are_refused(self):
        for address in ('10.0.0.1', '172.16.5.5', '192.168.1.1', '127.0.0.1', '169.254.169.254', '100.64.0.1',
                        '224.0.0.1', '240.0.0.1', '0.0.0.0', '::1', 'fe80::1', 'fc00::1', 'ff02::1', '::',
                        '::ffff:10.0.0.1', '::ffff:127.0.0.1', 'not-an-ip'):
            self.assertTrue(proxy.address_refused(address), address)

    def test_public_addresses_are_accepted(self):
        for address in ('140.82.112.3', '8.8.8.8', '2606:50c0:8000::154', '::ffff:8.8.8.8'):
            self.assertFalse(proxy.address_refused(address), address)

    def test_one_bad_address_refuses_the_whole_answer(self):
        self.assertTrue(proxy.addresses_ok(['140.82.112.3', '8.8.8.8']))
        self.assertFalse(proxy.addresses_ok(['140.82.112.3', '10.0.0.1']))
        self.assertFalse(proxy.addresses_ok([]))

    def test_resolved_private_address_is_403_without_connecting(self):
        original_resolve, original_socket = proxy.resolve, proxy.socket.socket
        proxy.resolve = lambda host: [(socket.AF_INET, '203.0.113.5'), (socket.AF_INET, '10.1.2.3')]
        proxy.socket.socket = lambda *a, **k: self.fail('must not connect')
        try:
            with self.assertRaises(proxy.Refusal) as caught:
                proxy.open_upstream('github.com')
        finally:
            proxy.resolve, proxy.socket.socket = original_resolve, original_socket
        self.assertEqual((caught.exception.status, caught.exception.decision), (403, 'address'))


class GateTests(unittest.TestCase):
    def test_uid_gate_per_policy(self):
        github, nexora = proxy.POLICIES['github'], proxy.POLICIES['nexora']
        self.assertTrue(proxy.uid_allowed(github, 994))
        self.assertFalse(proxy.uid_allowed(github, 966))
        self.assertTrue(proxy.uid_allowed(nexora, 966))
        self.assertFalse(proxy.uid_allowed(nexora, 994))
        for uid in (0, -1, 1000, None, '994', 994.0, True):
            self.assertFalse(proxy.uid_allowed(github, uid), repr(uid))

    def test_concurrency_limit(self):
        self.assertEqual(proxy.MAX_TUNNELS, 16)
        self.assertTrue(proxy.admit(0))
        self.assertTrue(proxy.admit(15))
        self.assertFalse(proxy.admit(16))
        self.assertFalse(proxy.admit(17))

    def test_replies(self):
        self.assertTrue(proxy.reply(200).startswith(b'HTTP/1.1 200 '))
        self.assertTrue(proxy.reply(200).endswith(b'\r\n\r\n'))
        for status in (400, 403, 405, 431, 502, 503):
            self.assertTrue(proxy.reply(status).startswith(b'HTTP/1.1 %d ' % status))


class SpliceTests(unittest.TestCase):
    def test_bytes_move_both_ways_and_close_ends_the_tunnel(self):
        client, near = socket.socketpair()
        far, server = socket.socketpair()
        self.addCleanup(lambda: [s.close() for s in (client, near, far, server)])
        result = []
        thread = threading.Thread(target=lambda: result.append(proxy.splice(near, far, idle=5)))
        # near/far are the proxy's two ends; client and server are the outside peers.
        thread.start()
        client.sendall(b'hello')
        self.assertEqual(server.recv(10), b'hello')
        server.sendall(b'world!')
        self.assertEqual(client.recv(10), b'world!')
        client.shutdown(socket.SHUT_WR)
        server.shutdown(socket.SHUT_WR)
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [(5, 6)])

    def test_idle_timeout_ends_the_tunnel(self):
        client, near = socket.socketpair()
        far, server = socket.socketpair()
        self.addCleanup(lambda: [s.close() for s in (client, near, far, server)])
        result = []
        thread = threading.Thread(target=lambda: result.append(proxy.splice(near, far, idle=0.3)))
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [(0, 0)])


@unittest.skipUnless(sys.platform.startswith('linux'), 'SO_PEERCRED and AF_UNIX peer credentials exist only on Linux')
class PeerCredentialTests(unittest.TestCase):
    def test_peer_uid_reports_own_uid(self):
        import os
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(lambda: (a.close(), b.close()))
        self.assertEqual(proxy.peer_uid(a), os.getuid())


@unittest.skipUnless(sys.platform.startswith('linux'), 'end-to-end uid gate needs AF_UNIX SO_PEERCRED (Linux)')
class ServerGateTests(unittest.TestCase):
    def serve_one(self, policy):
        import os
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(lambda: (a.close(), b.close()))
        server = proxy.Server(policy, None)
        thread = threading.Thread(target=server.handle, args=(b,))
        thread.start()
        a.settimeout(5)
        return a, thread, os.getuid()

    def test_foreign_uid_is_closed_without_reply(self):
        import os
        policy = proxy.Policy('github', proxy.GITHUB_HOSTS, os.getuid() + 1)
        client, thread, _ = self.serve_one(policy)
        thread.join(5)
        self.assertFalse(thread.is_alive())  # closed on the peer check alone, before any request
        try:
            client.sendall(connect())
            reply = client.recv(100)
        except (BrokenPipeError, ConnectionResetError):
            reply = b''
        self.assertEqual(reply, b'')

    def test_disallowed_host_is_403_for_own_uid(self):
        import os
        policy = proxy.Policy('github', proxy.GITHUB_HOSTS, os.getuid())
        client, thread, _ = self.serve_one(policy)
        client.sendall(connect('example.com:443'))
        self.assertTrue(client.recv(100).startswith(b'HTTP/1.1 403 '))
        thread.join(5)


if __name__ == '__main__':
    unittest.main()
