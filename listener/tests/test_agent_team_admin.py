"""The five bots on Admin, over the real HTTP server. The last tests also use the real program of agent-team."""
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

from tests.test_admin_service import PASSWORD, _hash_file
from tg_triage import admin, agent_team_admin

PROGRAM = Path(__file__).resolve().parents[2] / "agent-team" / "core" / "owner.mjs"
NODE = shutil.which("node")
READY = bool(NODE) and subprocess.run([NODE, "-e", "require('node:sqlite')"], capture_output=True).returncode == 0
PATH = "/api/agent-team/commands"


class Fake:
    """Answers what it is told to, and keeps what it was asked."""

    def __init__(self, home):
        self.home, self.asked, self.answer = home, [], {"ok": True}

    def ask(self, **request):
        self.asked.append(request)
        if self.answer is None:
            raise agent_team_admin.Unavailable()
        return dict(self.answer)


class AgentTeamAdminTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        _hash_file(self.root / "passwd")
        self.now = 1_800_000_000.0

    def serve(self, team):
        server = admin.AdminServer(("127.0.0.1", 0), self.root / "x.sqlite3", self.root / "passwd", clock=lambda: self.now, agent_team=team)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        for clean in (thread.join, server.server_close, server.shutdown):
            self.addCleanup(clean)
        self.address = server.server_address
        return team

    def request(self, path, body=None, headers=None):
        connection = http.client.HTTPConnection(*self.address, timeout=30)
        try:
            connection.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body).encode(),
                               dict(headers or {}, **({} if body is None else {"Content-Type": "application/json"})))
            response = connection.getresponse()
            data = response.read()
            return response.status, json.loads(data) if data else {}, response.headers
        finally:
            connection.close()

    def session(self):
        cookie = self.request("/api/login", {"password": PASSWORD})[2]["Set-Cookie"].split(";", 1)[0]
        token = self.request("/api/agent-team", headers={"Cookie": cookie})[1].get("csrf_token", "")
        return {"Cookie": cookie, "Origin": "http://%s:%s" % self.address, "X-CSRF-Token": token}

    def command(self, headers, action="duyet", password=None, **more):
        body = dict({"action": action, "id": 1, "seen": 3, "data": {}}, **more)
        if password:
            body["confirm_password"] = password
        return self.request(PATH, body, headers)[:2]

    def test_without_the_five_bots_admin_only_says_so(self):
        self.assertIsNone(agent_team_admin.configured({}))
        self.serve(None)
        headers = self.session()
        self.assertEqual(self.request("/api/agent-team", headers=headers)[:2], (200, {"configured": False}))
        self.assertEqual(self.request("/api/agent-team/tickets/1", headers=headers)[:2], (200, {"configured": False}))
        self.assertEqual(self.request(PATH, {}, headers)[0], 403)  # it gave no token

    def test_nothing_is_read_or_done_without_login_and_token(self):
        team = self.serve(Fake(self.root))
        headers = self.session()
        team.asked.clear()
        for path in ("/api/agent-team", "/api/agent-team/tickets/1"):
            self.assertEqual(self.request(path)[0], 401)
        self.assertEqual(self.command({})[0], 401)
        for change in ({"X-CSRF-Token": "0" * 64}, {"Origin": "http://evil.example"}):
            self.assertEqual(self.command(dict(headers, **change), password=PASSWORD)[0], 403)
        self.assertEqual(team.asked, [])

    def test_the_password_is_asked_and_kept_only_for_steps_of_a_ticket(self):
        team = self.serve(Fake(self.root))
        headers = self.session()
        team.asked.clear()
        self.assertEqual(self.command(headers), (401, {"error": "reauth_required"}))
        self.assertEqual(self.command(headers, password="wrong"), (401, {"error": "reauth_failed"}))
        self.assertEqual(team.asked, [])
        self.assertEqual(self.command(headers, password=PASSWORD), (202, {"accepted": True}))
        self.assertEqual(self.command(headers)[0], 202)
        self.assertEqual(team.asked[0], {"op": "do", "actor": team.asked[0]["actor"], "action": "duyet", "id": 1, "seen": 3, "data": {}})
        self.assertNotIn(PASSWORD, json.dumps(team.asked))
        done = len(team.asked)
        for action in agent_team_admin.ALWAYS_ASK:
            self.assertEqual(self.command(headers, action)[0], 400, action)
        self.assertEqual(len(team.asked), done)

    def test_the_request_has_exactly_one_shape(self):
        team = self.serve(Fake(self.root))
        headers = self.session()
        team.asked.clear()
        for more in ({"op": "view"}, {"actor": "other"}, {"action": 1}):
            self.assertEqual(self.command(headers, password=PASSWORD, **more)[0], 400, more)
        self.assertEqual(self.request(PATH, {"action": "duyet", "confirm_password": PASSWORD}, headers)[0], 400)
        self.assertEqual(team.asked, [])

    def test_a_refusal_keeps_its_words_and_a_dead_program_is_unavailable(self):
        team = self.serve(Fake(self.root))
        headers = self.session()
        team.answer = {"ok": False, "code": "behind", "message": "Ticket vừa thay đổi."}
        self.assertEqual(self.command(headers, password=PASSWORD), (409, {"error": "refused", "message": "Ticket vừa thay đổi."}))
        self.assertEqual(self.request("/api/agent-team/tickets/9", headers=headers)[0], 404)
        for path in ("/api/agent-team/tickets/0", "/api/agent-team/tickets/1/x", "/api/agent-team/other"):
            team.answer = {"ok": True}
            self.assertEqual(self.request(path, headers=headers)[0], 404, path)
        team.answer = None
        self.assertEqual(self.request("/api/agent-team", headers=headers)[0], 503)
        self.assertEqual(self.command(headers, password=PASSWORD)[0], 503)
        broken = agent_team_admin.AgentTeam(self.root / "x", self.root / "none.mjs", os.fspath(self.root / "no-node"))
        with self.assertLogs("tg_triage.agent_team_admin", "WARNING"), self.assertRaises(agent_team_admin.Unavailable):
            broken.ask(op="view")

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_a_ticket_is_approved_through_the_real_program(self):
        file = self.root / "team.sqlite"
        subprocess.run([NODE, "--input-type=module", "-e", """
            const { openTeam } = await import(process.argv[1]); const team = openTeam(process.argv[2])
            const { id } = team.create('owner', { du_an: 'demo', so: 7, tieu_de: 'Đổi màu', noi_dung: 'Đổi màu nút' })
            const says = (bot, event, data) => { const claim = team.claim(bot, 'x'); team.event(bot, id, event, data, claim.key) }
            says('ba', 'ro-viec', { tom_tat: 'Đổi màu nút', pham_vi: 'Nút mua', tieu_chi: ['Nút xanh'], uu_tien: 2, do_kho: 'de' })
            says('dev', 'de-xuat', { main: 'a'.repeat(40), nguyen_nhan: 'a', cach_sua: 'b', tep: ['a.css'], ke_hoach: { checks: ['TC-1: Nút xanh'] } }); team.close()
            """, PROGRAM.with_name("team.mjs").as_uri(), os.fspath(file)], check=True, capture_output=True)
        progress = self.root / "projects" / "demo" / "progress" / "dev"
        progress.mkdir(parents=True)
        (progress / "ticket-7.json").write_text(json.dumps({"issue_number": 7, "ticket_key": "1", "status": "done", "updated_at": 5, "model": "m", "usage": {}, "trace_steps": []}), encoding="utf-8")
        self.serve(agent_team_admin.configured({"AGENT_TEAM_FILE": os.fspath(file), "AGENT_TEAM_PROGRAM": os.fspath(PROGRAM), "AGENT_TEAM_NODE": NODE}))
        headers = self.session()
        self.assertEqual(self.request("/api/agent-team", headers=headers)[1]["ticket"][0]["trang_thai"], "cho-duyet")
        seen = self.request("/api/agent-team/tickets/1", headers=headers)[1]
        self.assertEqual((seen["ticket"]["tieu_de"], seen["tien_do"]["model"]), ("Đổi màu", "m"))
        self.assertEqual(self.command(headers, seen=seen["da_xem"] - 1, password=PASSWORD)[0], 409)
        self.assertEqual(self.command(headers, seen=seen["da_xem"])[0], 202)
        after = self.request("/api/agent-team/tickets/1", headers=headers)[1]
        self.assertEqual((after["ticket"]["trang_thai"], after["lich_su"][-1]["ten_vai"]), ("san-sang", "Owner"))


if __name__ == "__main__":
    unittest.main()
