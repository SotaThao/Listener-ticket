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
        for data in ({"tin": 4}, {"tin": 4, "da_toi": 0}, {"tin": 4, "da_toi": "false"}, None):
            self.assertEqual(self.command(headers, "tin", PASSWORD, data=data)[0], 400, data)
        self.assertEqual(team.asked, [])

    def test_a_refusal_keeps_its_words_and_a_dead_program_is_unavailable(self):
        team = self.serve(Fake(self.root))
        headers = self.session()
        team.answer = {"ok": False, "code": "behind", "message": "Ticket vừa thay đổi."}
        self.assertEqual(self.command(headers, password=PASSWORD), (409, {"error": "refused", "message": "Ticket vừa thay đổi."}))
        self.assertEqual(self.request("/api/agent-team/tickets/9", headers=headers)[0], 404)
        for path in ("/api/agent-team/tickets/0", "/api/agent-team/tickets/1/x", "/api/agent-team/other", "/api/agent-team/kpi/8", "/api/agent-team/kpi", "/api/agent-team/machine-guide/dos"):
            team.answer = {"ok": True}
            self.assertEqual(self.request(path, headers=headers)[0], 404, path)
        team.answer = None
        self.assertEqual(self.request("/api/agent-team", headers=headers)[0], 503)
        self.assertEqual(self.command(headers, password=PASSWORD)[0], 503)
        broken = agent_team_admin.AgentTeam(self.root / "x", self.root / "none.mjs", os.fspath(self.root / "no-node"))
        with self.assertLogs("tg_triage.agent_team_admin", "WARNING"), self.assertRaises(agent_team_admin.Unavailable):
            broken.ask(op="view")

    def queue(self, script):
        file = self.root / "team.sqlite"
        subprocess.run([NODE, "--input-type=module", "-e", """
            const { openTeam } = await import(process.argv[1]); const team = openTeam(process.argv[2])
            """ + script + "\nteam.close()", PROGRAM.with_name("team.mjs").as_uri(), os.fspath(file)], check=True, capture_output=True)
        return agent_team_admin.configured({"AGENT_TEAM_FILE": os.fspath(file), "AGENT_TEAM_PROGRAM": os.fspath(PROGRAM), "AGENT_TEAM_NODE": NODE})

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_creating_a_ticket_in_a_confirmed_session_never_grants_authority(self):
        self.serve(self.queue(""))
        projects = self.root / "projects"
        projects.mkdir()
        for suffix in (".json", ".md"):
            shutil.copyfile(PROGRAM.parents[1] / "projects" / ("microbig" + suffix), projects / ("demo" + suffix))
        headers = self.session()
        ticket = {"du_an": "demo", "so": 1, "tieu_de": "Ảnh", "noi_dung": "Giữ tỷ lệ"}
        self.assertEqual(self.command(headers, "tao", PASSWORD, id=None, seen=None, data=ticket)[0], 202)
        self.assertEqual(self.command(headers, "tao", id=None, seen=None, data=dict(ticket, so=2, toan_bo=True))[0], 202)
        status, page, _ = self.request("/api/agent-team/tickets/2", headers=headers)
        self.assertEqual((status, page["ticket"]["uy_quyen"]), (200, 0))
        self.assertNotIn("toan_bo", page["lich_su"][0]["du_lieu"])
        grant = {"id": 2, "seen": page["da_xem"], "data": {"toan_bo": True}}
        self.assertEqual(self.command(headers, "uy-quyen", **grant)[0], 400)
        self.assertEqual(self.command(headers, "uy-quyen", PASSWORD, **grant)[0], 202)
        self.assertEqual(self.request("/api/agent-team/tickets/2", headers=headers)[1]["ticket"]["uy_quyen"], 2)

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_missing_receipts_identify_the_ticket_and_reply_even_for_old_results(self):
        team = self.serve(self.queue("""
            const { DatabaseSync } = await import('node:sqlite')
            const { id } = team.create('listener', { du_an: 'demo', so: 81, tieu_de: 'Ảnh', noi_dung: 'Ảnh méo', nguon: 'tg:1/81' })
            const db = new DatabaseSync(process.argv[2])
            for (const source of ['tg:1/81', 'tg:2/22']) {
              db.prepare("INSERT INTO tin(ticket,den,loai,noi_dung,nguon,trang_thai) VALUES (?, 'khach', 'ket-qua', '', ?, 'khong-ro')").run(id, source)
            }
            db.close()
            """))
        headers = self.session()
        pending = self.request("/api/agent-team", headers=headers)[1]["khong_ro"]
        self.assertEqual([(m["du_an"], m["so"], m["nguon"]) for m in pending], [("demo", 81, "tg:1/81"), ("demo", 81, "tg:2/22")])
        self.assertTrue(all("đã được xử lý xong" in m["noi_dung"] for m in pending))
        self.assertEqual(self.command(headers, "tin", PASSWORD, id=None, seen=None, data={"tin": pending[0]["id"]})[0], 400)
        self.assertEqual(team.ask(op="view")["khong_ro"], pending)
        self.assertEqual(self.command(headers, "tin", PASSWORD, id=None, seen=None, data={"tin": pending[0]["id"], "da_toi": False})[0], 202)
        self.assertEqual(team.ask(op="view")["khong_ro"], pending[1:])

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_the_overview_remains_available_with_a_backlog_of_long_messages(self):
        team = self.serve(self.queue("""
            const kenh = 'tg:1'
            team.setChannel('owner', { ma: kenh, du_an: 'demo' })
            const many = Array.from({ length: 1050 }, (_, i) => ({ kenh, ma: String(i + 1), nguoi: '7', noi_dung: 'ỗ'.repeat(4000) }))
            team.received('tg', many, '1051')
            for (let i = 0; i < many.length; i += 30) team.sort(kenh, many.slice(i, i + 30).map(m => m.ma), 'hoi-owner', { nhom: many[i].ma })
            """))
        headers = self.session()
        status, page, _ = self.request("/api/agent-team", headers=headers)
        self.assertEqual(status, 200)
        self.assertLess(len(json.dumps(page, ensure_ascii=False).encode()), agent_team_admin.LIMIT)
        self.assertGreater(page["nhom_con_lai"], 0)
        self.assertEqual(len(page["nhom_cho"]) + page["nhom_con_lai"], 35)
        group = page["nhom_cho"][0]
        self.assertEqual((group["nhom"], len(group["tin"])), ("1", 30))
        self.assertTrue(group["chi_tiet"][0]["noi_dung"].endswith("…"))
        self.assertEqual(self.command(headers, "nhom", PASSWORD, id=None, seen=None,
                                      data={"kenh": "tg:1", "nhom": "1", "bo_qua": True})[0], 202)
        after = team.ask(op="view")
        self.assertEqual(after["nhom_cho"][0]["nhom"], "31")
        self.assertEqual(after["nhom_con_lai"], page["nhom_con_lai"] - 1)

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_the_numbers_come_from_the_real_program_and_need_a_session(self):
        self.serve(self.queue("team.create('owner', { du_an: 'demo', so: 7, tieu_de: 'Đổi màu', noi_dung: 'Đổi màu nút' })"))
        self.assertEqual(self.request("/api/agent-team/kpi/7")[0], 401)
        status, page, _ = self.request("/api/agent-team/kpi/7", headers=self.session())
        self.assertEqual((status, page["ngay"], page["so_lieu"]["ticket"]), (200, 7, {"moi": 1, "xong": 0, "dung": 0, "dang_mo": 1}))

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_a_machine_is_added_with_the_password_and_its_command_is_shown_once(self):
        team = self.serve(self.queue(""))
        headers = self.session()
        add = lambda **more: self.command(headers, "may-them", id=None, seen=None, data={"ten": "Bàn 1", "he": "linux"}, **more)
        self.assertEqual(add()[0], 400, "the password is always asked for")
        self.assertEqual(add(password=PASSWORD)[0], 409, "the gate does not run")
        subprocess.run([NODE, "--input-type=module", "-e", """
            const { openMachines } = await import(process.argv[1]); const machines = openMachines(process.argv[2]); machines.gateAt('http://100.64.0.1:8790'); machines.close()
            """, (PROGRAM.parents[1] / "machines" / "registry.mjs").as_uri(), os.fspath(self.root / "machines.sqlite")], check=True, capture_output=True)
        status, reply = add(password=PASSWORD)[:2]
        self.assertEqual((status, reply["accepted"], reply["install"]["phut"]), (202, True, 15))
        self.assertRegex(reply["install"]["lenh"], r"^curl -fsS http://100\.64\.0\.1:8790/cai\.mjs .* [\w-]{43}$")
        page = self.request("/api/agent-team", headers=headers)[1]["may_tram"]
        self.assertEqual([(item["ten"], item["trang_thai"]) for item in page["ds"]], [("Bàn 1", "cho-cai")])
        self.assertNotIn(reply["install"]["lenh"][-43:], json.dumps(page))
        guide = self.request("/api/agent-team/machine-guide/linux", headers=headers)
        self.assertEqual((guide[0], len(guide[1]["muc"])), (200, 8))
        self.assertEqual(self.command(headers, "may-huy", password=PASSWORD, id=None, seen=None, data={"may": "Bàn 1"})[:2], (202, {"accepted": True}))
        (self.root / "machines.sqlite").write_bytes(b"broken" * 200)
        for name in ("machines.sqlite-wal", "machines.sqlite-shm"):
            (self.root / name).unlink(missing_ok=True)
        with self.assertLogs("tg_triage.agent_team_admin", "WARNING"):
            status, page, _ = self.request("/api/agent-team", headers=headers)
        self.assertEqual((status, page["ok"], page["may_tram"]["ds"]), (200, True, []), "tickets and messages are still there")
        self.assertIn("không bị ảnh hưởng", page["may_tram"]["loi"])
        self.assertIsNotNone(team)

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_a_ticket_is_approved_through_the_real_program(self):
        team = self.queue("""
            const { id } = team.create('owner', { du_an: 'demo', so: 7, tieu_de: 'Đổi màu', noi_dung: 'Đổi màu nút' })
            const says = (bot, event, data) => { const claim = team.claim(bot, 'x'); team.event(bot, id, event, data, claim.key) }
            says('ba', 'ro-viec', { tom_tat: 'Đổi màu nút', pham_vi: 'Nút mua', tieu_chi: ['Nút xanh'], uu_tien: 2, do_kho: 'de' })
            says('dev', 'de-xuat', { main: 'a'.repeat(40), nguyen_nhan: 'a', cach_sua: 'b', tep: ['a.css'], ke_hoach: { checks: ['TC-1: Nút xanh'] } })
            """)
        progress = self.root / "projects" / "demo" / "progress" / "dev"
        progress.mkdir(parents=True)
        (progress / "ticket-7.json").write_text(json.dumps({"issue_number": 7, "ticket_key": "1", "status": "done", "updated_at": 5, "model": "m", "usage": {}, "trace_steps": []}), encoding="utf-8")
        self.serve(team)
        headers = self.session()
        self.assertEqual(self.request("/api/agent-team", headers=headers)[1]["ticket"][0]["trang_thai"], "cho-duyet")
        seen = self.request("/api/agent-team/tickets/1", headers=headers)[1]
        self.assertEqual((seen["ticket"]["tieu_de"], seen["tien_do"]["model"]), ("Đổi màu", "m"))
        self.assertEqual(self.command(headers, seen=seen["da_xem"] - 1, password=PASSWORD)[0], 409)
        self.assertEqual(self.command(headers, seen=seen["da_xem"])[0], 202)
        after = self.request("/api/agent-team/tickets/1", headers=headers)[1]
        self.assertEqual((after["ticket"]["trang_thai"], after["lich_su"][-1]["ten_vai"]), ("san-sang", "Owner"))
        # The full authority for several at once: the password every time, all of them or none.
        def give(ids, password=PASSWORD):
            return self.command(headers, "uy-quyen-nhanh", password, id=None, seen=None, data={"ds": ids})
        self.queue("team.create('listener', { du_an: 'demo', so: 8, tieu_de: 'Ảnh', noi_dung: 'Ảnh méo', nguon: 'tg:1/8' })")
        def tickets():
            return self.request("/api/agent-team", headers=headers)[1]["ticket"]
        def versions():
            return [{"id": item["id"], "da_xem": item["da_xem"]} for item in tickets()]
        shown = versions()
        self.assertEqual([item["id"] for item in shown], [1, 2])
        self.assertEqual(give(shown, None)[0], 400)
        self.assertEqual(give([1])[0], 409)
        self.assertEqual(give([shown[0], {"id": 99, "da_xem": 1}])[0], 409)
        self.queue("team.event('listener', 2, 'bo-sung', { noi_dung: 'Ảnh bìa' })")
        status, refusal = give(shown)
        self.assertEqual((status, refusal["error"]), (409, "refused"))
        self.assertIn("Chưa cấp quyền cho ticket nào", refusal["message"])
        self.assertEqual([item["toan_bo"] for item in tickets()], [False, False])
        self.assertEqual(give(versions())[0], 202)
        self.assertEqual([item["toan_bo"] for item in tickets()], [True, True])

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_github_connections_work_through_admin_and_never_leak_the_key(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        secret = "github_pat_AdminHttpTestSecret98765"
        (self.root / "projects").mkdir(parents=True, exist_ok=True)
        shipped = PROGRAM.parents[1] / "projects" / "microbig.json"
        profile = json.loads(shipped.read_text(encoding="utf-8"))
        profile.update(ten="Dự án thử", repo="To-Chuc/demo", ma_repo=101)
        profile["phat_hanh"]["repo"] = "To-Chuc/demo"
        (self.root / "projects" / "demo.json").write_text(json.dumps(profile), encoding="utf-8")
        (self.root / "projects" / "demo.md").write_text("Demo", encoding="utf-8")

        class FakeGitHubApi(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.headers.get("Authorization") != f"Bearer {secret}":
                    self.send_response(401)
                    self.end_headers()
                    return
                if self.path == "/user":
                    body = json.dumps({"login": "alice"}).encode()
                elif self.path == "/repos/To-Chuc/demo":
                    body = json.dumps({"id": 101, "full_name": "To-Chuc/demo", "private": True, "archived": False, "permissions": {"push": True}}).encode()
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        api = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHubApi)
        api_thread = threading.Thread(target=api.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        api_thread.start()
        for clean in (api_thread.join, api.server_close, api.shutdown):
            self.addCleanup(clean)
        old_api = os.environ.get("AGENT_TEAM_GITHUB_API")
        os.environ["AGENT_TEAM_GITHUB_API"] = f"http://127.0.0.1:{api.server_address[1]}"
        self.addCleanup(lambda: os.environ.__setitem__("AGENT_TEAM_GITHUB_API", old_api) if old_api is not None else os.environ.pop("AGENT_TEAM_GITHUB_API", None))

        self.serve(self.queue(""))
        headers = self.session()
        # Adding or removing a GitHub key always requires the password.
        self.assertEqual(self.command(headers, "gh-khoa", id=None, seen=None, data={"khoa": secret})[0], 400)
        status, reply = self.command(headers, "gh-khoa", PASSWORD, id=None, seen=None, data={"khoa": secret})
        self.assertEqual((status, reply["accepted"], reply["result"]["ten"]), (202, True, "alice"))
        self.assertNotIn(secret, json.dumps(reply))
        acct_id = reply["result"]["id"]

        status, page, _ = self.request("/api/agent-team", headers=headers)
        self.assertEqual(status, 200)
        self.assertNotIn(secret, json.dumps(page))
        demo = next(p for p in page["github"]["du_an"] if p["ma"] == "demo")
        self.assertEqual((demo["nguoi"], demo["trang_thai"]), ("alice", "ok"))

        status, checked = self.command(headers, "gh-kiem", PASSWORD, id=None, seen=None, data={"id": acct_id})
        self.assertEqual((status, checked["result"]["trang_thai"]), (202, "ok"))
        self.assertNotIn(secret, json.dumps(checked))

        self.assertEqual(self.command(headers, "gh-go", id=None, seen=None, data={"id": acct_id})[0], 400)
        status, removed = self.command(headers, "gh-go", PASSWORD, id=None, seen=None, data={"id": acct_id})
        self.assertEqual((status, removed["accepted"]), (202, True))
        self.assertIn("settings/tokens", removed["result"]["thu_hoi_url"])
        self.assertNotIn(secret, json.dumps(removed))


if __name__ == "__main__":
    unittest.main()
