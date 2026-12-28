"""The five bots on Admin, over the real HTTP server. The last tests also use the real program of agent-team."""
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest

from tests.test_admin_service import PASSWORD, _hash_file
from tg_triage import admin, agent_team_admin

PROGRAM = Path(__file__).resolve().parents[2] / "agent-team" / "core" / "owner.mjs"
RUN_PROGRAM = Path(__file__).resolve().parents[2] / "agent-team" / "bots" / "run.mjs"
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

    def serve(self, team, *, only_agent_team=False):
        server = admin.AdminServer(("127.0.0.1", 0), None if only_agent_team else self.root / "x.sqlite3",
                                   self.root / "passwd", clock=lambda: self.now, agent_team=team,
                                   only_agent_team=only_agent_team)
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

    def test_the_next_steps_of_a_telegram_login_need_the_session_and_the_token_but_no_password(self):
        team = self.serve(Fake(self.root))
        headers = self.session()
        team.asked.clear()
        team.answer = {"ok": True, "ket_qua": {"buoc": "mat-khau"}}
        self.assertFalse(agent_team_admin.NEVER_ASK & agent_team_admin.ALWAYS_ASK)
        self.assertEqual(self.command(headers, "tk-them")[0], 400)
        for action in sorted(agent_team_admin.NEVER_ASK):
            self.assertEqual(self.command({}, action)[0], 401, action)
            self.assertEqual(self.command(dict(headers, **{"X-CSRF-Token": "0" * 64}), action)[0], 403, action)
            self.assertEqual(self.command(headers, action), (202, {"accepted": True, "result": {"buoc": "mat-khau"}}), action)
        self.assertEqual([asked["action"] for asked in team.asked], sorted(agent_team_admin.NEVER_ASK))
        self.assertEqual(self.command(headers, "duyet"), (401, {"error": "reauth_required"}), "it does not confirm anything else")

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

    def start_supervisor(self, home, extra_env=None, models=None):
        settings_file = self.root / "supervisor-settings.json"
        cfg = {"home": os.fspath(home)}
        if models is not None:
            cfg["models"] = os.fspath(models)
        settings_file.write_text(json.dumps(cfg), encoding="utf-8")
        env = dict(os.environ)
        env["NODE_NO_WARNINGS"] = "1"
        if extra_env:
            env.update(extra_env)
        log_file = self.root / "supervisor.log"
        log_handle = open(log_file, "wb")
        proc = subprocess.Popen(
            [NODE, os.fspath(RUN_PROGRAM), os.fspath(settings_file), "tat-ca"],
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
        )

        def stop():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            log_handle.close()

        self.addCleanup(stop)
        status_path = Path(home) / "trang-thai.json"
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if status_path.is_file():
                try:
                    st = json.loads(status_path.read_text(encoding="utf-8"))
                    if st.get("nhip") and st.get("phien"):
                        return proc, log_file
                except ValueError:
                    pass
            if proc.poll() is not None:
                log_handle.flush()
                self.fail(f"supervisor exited early ({proc.returncode}): {log_file.read_text(encoding='utf-8', errors='replace')}")
            time.sleep(0.05)
        self.fail("supervisor did not publish heartbeat in time")

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_empty_home_reports_supervisor_never_ran_without_creating_db(self):
        empty_home = self.root / "empty-home"
        db_file = empty_home / "team.sqlite"
        team = agent_team_admin.configured({"AGENT_TEAM_FILE": os.fspath(db_file), "AGENT_TEAM_PROGRAM": os.fspath(PROGRAM), "AGENT_TEAM_NODE": NODE})
        self.serve(team)
        headers = self.session()
        status, page, _ = self.request("/api/agent-team", headers=headers)
        self.assertEqual((status, page["configured"], page["chua_khoi_tao"]), (200, True, True))
        self.assertIn("chưa chạy lần nào", page["thong_bao"])
        self.assertFalse(db_file.exists(), "GET /api/agent-team must not create team.sqlite on an empty home")

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_github_connections_work_through_admin_and_never_leak_the_key(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        secret = "github_pat_AdminHttpTestSecret98765"
        home = self.root / "gh-home"
        (home / "projects").mkdir(parents=True, exist_ok=True)
        shipped = PROGRAM.parents[1] / "projects" / "microbig.json"
        profile = json.loads(shipped.read_text(encoding="utf-8"))
        profile.update(ten="Dự án thử", repo="To-Chuc/demo", ma_repo=101)
        profile["phat_hanh"]["repo"] = "To-Chuc/demo"
        (home / "projects" / "demo.json").write_text(json.dumps(profile), encoding="utf-8")
        (home / "projects" / "demo.md").write_text("Demo", encoding="utf-8")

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

        self.start_supervisor(home, extra_env={"AGENT_TEAM_GITHUB_API": f"http://127.0.0.1:{api.server_address[1]}"})
        team = agent_team_admin.configured({"AGENT_TEAM_FILE": os.fspath(home / "team.sqlite"), "AGENT_TEAM_PROGRAM": os.fspath(PROGRAM), "AGENT_TEAM_NODE": NODE})
        self.serve(team)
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

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_full_e2e_setup_from_empty_home_through_admin_http(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import sqlite3
        from urllib.parse import parse_qs, urlparse

        gh_secret = "ghp_FullE2EGitHubSecretToken998877"
        tg_secret = "777888:AAFullE2ETelegramSecretToken665544"
        unassigned_msg_text = "NOI_DUNG_CHUA_GAN_BI_MAT_12345"
        customer_msg_text = "Trang chủ bị lệch khung trên điện thoại"
        tg_lock = threading.Lock()
        tg_updates = []
        tg_sent = []

        class FakeGitHub(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.headers.get("Authorization") != f"Bearer {gh_secret}":
                    self.send_response(401)
                    self.end_headers()
                    return
                routes = {
                    "/user": ({"login": "owner-gh"}, {"X-OAuth-Scopes": "repo"}),
                    "/repos/PersonalProjectJob/microbig": ({"id": 1498903305, "full_name": "PersonalProjectJob/microbig", "name": "microbig", "private": True, "archived": False, "permissions": {"push": True}}, {}),
                    "/repos/To-Chuc/cua-hang": ({"id": 5050, "full_name": "To-Chuc/cua-hang", "name": "cua-hang", "homepage": "https://cuahang.example/", "private": True, "archived": False, "permissions": {"push": True}}, {}),
                    "/repos/To-Chuc/cua-hang/actions/workflows?per_page=20": ({"workflows": [{"id": 8801, "name": "Deploy", "path": ".github/workflows/deploy.yml", "state": "active"}]}, {}),
                    "/repos/To-Chuc/cua-hang/actions/workflows/8801/runs?per_page=1": ({"workflow_runs": [{"id": 9901}]}, {}),
                    "/repos/To-Chuc/cua-hang/actions/runs/9901/jobs?per_page=20": ({"jobs": [{"name": "Ship", "steps": [{"name": "Deploy Pages"}, {"name": "Verify Live"}]}]}, {}),
                }
                if self.path not in routes:
                    self.send_response(404)
                    self.end_headers()
                    return
                body, extra_headers = routes[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                for k, v in extra_headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

        class FakeTelegram(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                prefix = f"/bot{tg_secret}/"
                if not self.path.startswith(prefix):
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(b'{"ok":false}')
                    return
                method = self.path[len(prefix):]
                if method == "getMe":
                    result = {"id": 777888, "username": "nam_bot_e2e", "can_read_all_group_messages": True}
                elif method == "getWebhookInfo":
                    result = {"url": ""}
                elif method == "getUpdates":
                    offset = int(payload.get("offset") or 0)
                    with tg_lock:
                        result = [u for u in tg_updates if u["update_id"] >= offset]
                elif method == "sendMessage":
                    with tg_lock:
                        tg_sent.append(payload)
                        msg_id = 100 + len(tg_sent)
                    result = {"message_id": msg_id}
                else:
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(b'{"ok":false}')
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True, "result": result}).encode())

        gh_srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
        tg_srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram)
        for srv in (gh_srv, tg_srv):
            th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            th.start()
            for clean in (th.join, srv.server_close, srv.shutdown):
                self.addCleanup(clean)

        home = self.root / "e2e-home"
        models_file = self.root / "models.json"
        models_file.write_text(json.dumps({"analysis": {"primary": "gpt-5.4@medium"}, "execution": {"primary": "gpt-5.4@high"}}), encoding="utf-8")
        team = agent_team_admin.configured({"AGENT_TEAM_FILE": os.fspath(home / "team.sqlite"), "AGENT_TEAM_PROGRAM": os.fspath(PROGRAM), "AGENT_TEAM_NODE": NODE})
        self.serve(team)
        headers = self.session()
        admin_replies = []

        # 1. Empty home reports supervisor never ran.
        st0, page0, _ = self.request("/api/agent-team", headers=headers)
        admin_replies.append(page0)
        self.assertEqual((st0, page0["chua_khoi_tao"]), (200, True))

        # 2. Start real supervisor with fake GitHub and Telegram on 127.0.0.1.
        proc, log_file = self.start_supervisor(
            home,
            models=models_file,
            extra_env={
                "AGENT_TEAM_GITHUB_API": f"http://127.0.0.1:{gh_srv.server_address[1]}",
                "AGENT_TEAM_TELEGRAM_API": f"http://127.0.0.1:{tg_srv.server_address[1]}",
                "AGENT_TEAM_TG_POLL_SECONDS": "1",
            },
        )
        status, page1, _ = self.request("/api/agent-team", headers=headers)
        admin_replies.append(page1)
        self.assertEqual((status, page1["bo_chay"]["chay"], page1["bo_chay"]["co_models"]), (200, True, True))

        # 3. Connect GitHub via Admin HTTP.
        status, gh_res = self.command(headers, "gh-khoa", PASSWORD, id=None, seen=None, data={"khoa": gh_secret})
        admin_replies.append(gh_res)
        self.assertEqual((status, gh_res["result"]["ten"]), (202, "owner-gh"))

        # 4. Inspect repo & save a new project via Admin HTTP.
        status, doc_res = self.command(headers, "du-an-doc", PASSWORD, id=None, seen=None, data={"repo": "To-Chuc/cua-hang"})
        admin_replies.append(doc_res)
        self.assertEqual(status, 202, doc_res)
        self.assertEqual(doc_res["result"]["ma_repo"], 5050)
        wf = doc_res["result"]["workflows"][0]
        job = wf["jobs"][0]
        project_data = {
            "ma": "cua-hang",
            "da_xem": None,
            "mo_ta": "Cửa hàng thử nghiệm E2E.",
            "nhat_ky": "",
            "ho_so": {
                "ten": "Cửa hàng",
                "repo": "To-Chuc/cua-hang",
                "ma_repo": doc_res["result"]["ma_repo"],
                "trang_that": doc_res["result"]["trang_that"],
                "tep": {"duoc_sua": "src/[a-zA-Z0-9_./-]+\\.tsx?"},
                "cai_dat": None,
                "chuan_bi": [],
                "kiem_tra": [{"ten": "test", "lenh": ["npm", "test"]}],
                "phat_hanh": {
                    "workflow_id": wf["id"],
                    "workflow": wf["path"],
                    "job": job["name"],
                    "buoc_dua_len": job["steps"][0],
                    "buoc_kiem": job["steps"][1],
                    "phien_ban": "https://cuahang.example/version.txt",
                },
            },
        }
        status, save_res = self.command(headers, "du-an-luu", PASSWORD, id=None, seen=None, data=project_data)
        admin_replies.append(save_res)
        self.assertEqual((status, save_res["result"]["ma"]), (202, "cua-hang"))

        # 5. Add Telegram connection (restarts listener with the new token).
        status, tg_res = self.command(headers, "ket-noi-them", PASSWORD, id=None, seen=None, data={"ten": "tg-chinh", "token": tg_secret})
        admin_replies.append(tg_res)
        self.assertEqual((status, tg_res["result"]["ten_bot"]), (202, "nam_bot_e2e"))

        # 6. A message arrives in an unassigned group -> shows up in kenh_thay without message text.
        with tg_lock:
            tg_updates.append({
                "update_id": 1,
                "message": {
                    "message_id": 10,
                    "chat": {"id": -100999, "type": "supergroup", "title": "Nhóm Khách Hàng"},
                    "from": {"id": 4201, "first_name": "Khách A", "is_bot": False},
                    "text": unassigned_msg_text,
                },
            })
        seen_place = None
        for _ in range(80):
            page = self.request("/api/agent-team", headers=headers)[1]
            found = [c for c in page.get("kenh_thay", []) if c["ma"] == "tg-chinh:-100999"]
            if found:
                seen_place = found[0]
                admin_replies.append(page)
                break
            time.sleep(0.15)
        self.assertIsNotNone(seen_place, "listener did not record unassigned group")
        self.assertEqual(seen_place["ten"], "Nhóm Khách Hàng")
        self.assertEqual(seen_place["nguoi_thay"][0]["ma"], "4201")

        # 7. Assign channel using the discovered channel ID and sender ID.
        status, ch_res = self.command(headers, "kenh", PASSWORD, id=None, seen=None, data={
            "ma": seen_place["ma"], "du_an": "cua-hang", "nguoi_gui": ["4201"], "chi_doc": False, "bat": True,
        })
        admin_replies.append(ch_res)
        self.assertEqual(status, 202)

        # 8. Choose report destination, send /start <code>, verify confirmation, set hour, and send test report.
        status, link_res = self.command(headers, "bao-cao-chon", PASSWORD, id=None, seen=None, data={"ket_noi": "tg-chinh"})
        admin_replies.append(link_res)
        self.assertEqual(status, 202)
        start_code = parse_qs(urlparse(link_res["result"]["url"]).query)["start"][0]
        with tg_lock:
            tg_updates.append({
                "update_id": 2,
                "message": {
                    "message_id": 20,
                    "chat": {"id": 55501, "type": "private"},
                    "from": {"id": 55501, "first_name": "Owner", "is_bot": False},
                    "text": f"/start {start_code}",
                },
            })
        report_ready = False
        for _ in range(80):
            page = self.request("/api/agent-team", headers=headers)[1]
            if (page.get("cai_dat", {}).get("bao_cao") or {}).get("den") == "55501":
                report_ready = True
                admin_replies.append(page)
                break
            time.sleep(0.15)
        self.assertTrue(report_ready, "listener did not confirm report destination from /start")
        status, hr_res = self.command(headers, "bao-cao-gio", PASSWORD, id=None, seen=None, data={"gio": 19})
        admin_replies.append(hr_res)
        self.assertEqual(status, 202, hr_res)
        self.assertEqual(hr_res["result"]["bao_cao"]["gio"], 19)
        status, test_res = self.command(headers, "bao-cao-thu", id=None, seen=None, data={})
        admin_replies.append(test_res)
        self.assertEqual(status, 202, test_res)
        self.assertEqual(test_res["result"]["da_gui"], True)
        with tg_lock:
            self.assertTrue(any(m["chat_id"] == 55501 and "Tin thử" in m["text"] for m in tg_sent))

        # 9. Customer sends a message on the assigned channel -> enters tin_den queue in SQLite!
        with tg_lock:
            tg_updates.append({
                "update_id": 3,
                "message": {
                    "message_id": 30,
                    "chat": {"id": -100999, "type": "supergroup", "title": "Nhóm Khách Hàng"},
                    "from": {"id": 4201, "first_name": "Khách A", "is_bot": False},
                    "text": customer_msg_text,
                },
            })
        queued = False
        for _ in range(80):
            conn = sqlite3.connect(os.fspath(home / "team.sqlite"))
            try:
                rows = conn.execute("SELECT noi_dung FROM tin_den WHERE kenh = ? AND ma = ?", ("tg-chinh:-100999", "30")).fetchall()
            finally:
                conn.close()
            if rows and rows[0][0] == customer_msg_text:
                queued = True
                break
            time.sleep(0.15)
        self.assertTrue(queued, "customer message did not enter tin_den queue")

        # 10. Scan every non-secret storage and response for both sentinel tokens and unassigned message text.
        replies_blob = json.dumps(admin_replies, ensure_ascii=False)
        for token in (gh_secret, tg_secret):
            self.assertNotIn(token, replies_blob, "token leaked in Admin HTTP response")
        self.assertNotIn(unassigned_msg_text, replies_blob, "unassigned message text leaked in Admin response")

        for name in ("team.sqlite", "team.sqlite-wal", "trang-thai.json", "cai-dat.json"):
            p = home / name
            if p.is_file():
                raw = p.read_bytes().decode("latin1")
                for token in (gh_secret, tg_secret):
                    self.assertNotIn(token, raw, f"token leaked in {name}")
                self.assertNotIn(unassigned_msg_text, raw, f"unassigned text stored in {name}")

        req_root = home / "yeu-cau"
        if req_root.is_dir():
            for p in req_root.rglob("*"):
                if p.is_file():
                    raw = p.read_bytes().decode("latin1")
                    for token in (gh_secret, tg_secret):
                        self.assertNotIn(token, raw, f"token leaked in {p.name}")

        log_text = log_file.read_text(encoding="utf-8", errors="replace")
        for token in (gh_secret, tg_secret):
            self.assertNotIn(token, log_text, "token leaked in supervisor log")
        self.assertEqual(proc.poll(), None)

    @unittest.skipUnless(READY, "needs Node with node:sqlite")
    def test_a_real_telegram_account_from_login_to_report_through_admin_http(self):
        import shutil as files
        import sqlite3
        source = PROGRAM.parents[1] / "bots" / "test" / "telethon-gia"
        fake = self.root / "telethon-gia"
        files.copytree(source, fake, ignore=files.ignore_patterns("__pycache__"))
        server = fake / "may-chu"
        (server / "phien").mkdir(parents=True)
        account = {"id": 700100, "username": "chu_shop", "ten": "Chủ Shop", "phone": "+84900112233", "api_id": 1234567,
                   "api_hash": "0123456789abcdef0123456789abcdef", "ma": "58231", "mat_khau": "mat khau hai lop bi mat"}
        (server / "tai-khoan.json").write_text(json.dumps({account["phone"]: {key: value for key, value in account.items() if key != "phone"}}), encoding="utf-8")
        private_text, unassigned_text = "RIENG_TU_BI_MAT_5511", "CHUA_GAN_BI_MAT_7722"
        secrets = (account["api_hash"], account["phone"], account["phone"][1:], account["ma"], account["mat_khau"], private_text, unassigned_text)
        group, person = -1001000000001, 555001

        def say(number, text, **more):
            message = dict({"cua": account["id"], "chat": group, "loai": "nhom", "ten_chat": "Nhóm Khách", "nguoi": 4201, "ten_nguoi": "Khách A", "ma": number, "noi_dung": text}, **more)
            with open(server / "tin.jsonl", "a", encoding="utf-8") as out:
                out.write(json.dumps(message, ensure_ascii=False) + "\n")

        home = self.root / "tk-home"
        self.serve(agent_team_admin.configured({"AGENT_TEAM_FILE": os.fspath(home / "team.sqlite"), "AGENT_TEAM_PROGRAM": os.fspath(PROGRAM), "AGENT_TEAM_NODE": NODE}))
        headers, replies = self.session(), []
        (home / "projects").mkdir(parents=True)
        for name in ("microbig.json", "microbig.md"):
            files.copy(PROGRAM.parents[1] / "projects" / name, home / "projects" / name.replace("microbig", "demo"))
        proc, log_file = self.start_supervisor(home, extra_env={"PYTHONPATH": os.fspath(fake), "PYTHONDONTWRITEBYTECODE": "1", "AGENT_TEAM_TG_POLL_SECONDS": "1"})

        def do(action, data, password=None):
            status, reply = self.command(headers, action, password, id=None, seen=None, data=data)
            replies.append(reply)
            self.assertEqual(status, 202, (action, reply))
            return reply.get("result")

        def look(check, what):
            for _ in range(120):
                page = self.request("/api/agent-team", headers=headers)[1]
                replies.append(page)
                found = check(page)
                if found:
                    return found
                time.sleep(0.15)
            self.fail(what + "\n" + log_file.read_text(encoding="utf-8", errors="replace")[-2000:])

        first = {"ten": "tai-khoan", "api_id": str(account["api_id"]), "api_hash": account["api_hash"], "so": account["phone"]}
        self.assertEqual(self.command(headers, "tk-them", id=None, seen=None, data=first)[0], 400, "the first step asks for the password")
        step = do("tk-them", first, PASSWORD)
        self.assertEqual((step["buoc"], step["so_cuoi"]), ("ma", "33"))
        self.assertEqual(do("tk-ma", {"phien": step["phien"], "ma": account["ma"]})["buoc"], "mat-khau")
        self.assertEqual(do("tk-mat-khau", {"phien": step["phien"], "mat_khau": account["mat_khau"]})["ten_bot"], "chu_shop")

        # A private chat leaves nothing, an unassigned group only its name.
        say(1, private_text, chat=person, loai="rieng", ten_chat="Người Lạ Riêng", nguoi=person, ten_nguoi="Người Lạ Riêng")
        say(2, unassigned_text)
        place = look(lambda page: next((c for c in page["kenh_thay"] if c["ma"].endswith(str(group))), None), "the group was not seen")
        self.assertEqual((place["ma"], place["ten"], place["nguoi_thay"][0]["ma"]), (f"tai-khoan:{group}", "Nhóm Khách", "4201"))
        do("kenh", {"ma": place["ma"], "du_an": "demo", "nguoi_gui": ["4201"], "chi_doc": False, "bat": True}, PASSWORD)
        time.sleep(1.5)  # the gate looks at the channels every second
        say(3, "Trang chủ bị lệch khung")

        def queued(_page):
            with sqlite3.connect(os.fspath(home / "team.sqlite")) as db:
                rows = db.execute("SELECT ma, noi_dung FROM tin_den").fetchall()
            db.close()
            return rows
        self.assertEqual(look(queued, "the customer message is not in the queue"), [("3", "Trang chủ bị lệch khung")])

        code = do("bao-cao-chon", {"ket_noi": "tai-khoan"}, PASSWORD)
        self.assertEqual(code["url"], "https://t.me/chu_shop?text=" + code["ma"])
        time.sleep(1.5)
        say(4, code["ma"], chat=person, loai="rieng", ten_chat="Owner", nguoi=person, ten_nguoi="Owner")
        look(lambda page: (page["cai_dat"].get("bao_cao") or {}).get("den") == str(person), "the report has no place")
        self.assertTrue(do("bao-cao-thu", {}, PASSWORD)["da_gui"])
        sent = [json.loads(row) for row in (server / "gui.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual({row["chat"] for row in sent}, {person}, "nothing goes to anybody else")
        self.assertIn("Tin thử", sent[-1]["noi_dung"])

        self.assertIsNone(proc.poll())
        if os.path.isdir("/proc"):  # what any user of the machine can read about a process
            lines = b"\n".join(p.read_bytes() for p in Path("/proc").glob("[0-9]*/cmdline") if p.exists())
            for secret in secrets:
                self.assertNotIn(secret.encode(), lines)
        places = {"Admin": json.dumps(replies, ensure_ascii=False).encode(), "log": log_file.read_bytes()}
        for file in home.rglob("*"):
            if file.is_file() and not file.name.startswith(("phien.session", "khoa.json")):
                places[str(file)] = file.read_bytes()
        for where, raw in places.items():
            for secret in (*secrets, "Người Lạ Riêng"):
                self.assertNotIn(secret.encode(), raw, where)
        self.assertTrue(do("ket-noi-go", {"ten": "tai-khoan"}, PASSWORD)["da_dang_xuat"])
        self.assertFalse((home / "ket-noi" / "tai-khoan").exists())

    def test_only_agent_team_config_validation_and_no_storage_required(self):
        from tg_triage import config as cfg_mod

        secrets_dir = self.root / "only-secrets"
        secrets_dir.mkdir()
        _hash_file(secrets_dir / "admin-password")
        toml = self.root / "admin.toml"
        toml.write_text(
            f'[admin]\nbind = "127.0.0.1:8788"\nonly_agent_team = true\n\n[secrets]\ndir = {json.dumps(secrets_dir.as_posix())}\n',
            encoding="utf-8",
        )
        loaded = cfg_mod.load_admin_config(toml)
        self.assertIsNotNone(loaded)
        self.assertTrue(loaded.only_agent_team)
        self.assertTrue(loaded.configured)
        self.assertEqual(loaded.required_secrets, frozenset(("admin-password",)))
        self.assertFalse(loaded.delivery_enabled)
        self.assertEqual(loaded.address, ("127.0.0.1", 8788))

        # Default is False.
        default_toml = self.root / "default.toml"
        default_toml.write_text(
            f'[admin]\nbind = "127.0.0.1:8788"\n\n[secrets]\ndir = {json.dumps(secrets_dir.as_posix())}\n',
            encoding="utf-8",
        )
        default_cfg = cfg_mod.load_admin_config(default_toml)
        self.assertFalse(default_cfg.only_agent_team)

        # Wrong type fails with a clear ConfigError.
        for bad in ('"true"', "1", "[]"):
            bad_toml = self.root / "bad.toml"
            bad_toml.write_text(
                f'[admin]\nbind = "127.0.0.1:8788"\nonly_agent_team = {bad}\n\n[secrets]\ndir = {json.dumps(secrets_dir.as_posix())}\n',
                encoding="utf-8",
            )
            with self.assertRaises(cfg_mod.ConfigError) as ctx:
                cfg_mod.load_admin_config(bad_toml)
            self.assertIn("admin.only_agent_team", str(ctx.exception))

    def test_only_agent_team_http_allowlist_and_404_for_legacy_routes(self):
        team = self.serve(Fake(self.root), only_agent_team=True)
        # Static files remain accessible without login.
        for static_path in ("/", "/static/app.css", "/static/app.js", "/static/team.js"):
            conn = http.client.HTTPConnection(*self.address, timeout=10)
            try:
                conn.request("GET", static_path)
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 200, static_path)
            finally:
                conn.close()

        # Login + /api/me includes agent_team_only: true.
        headers = self.session()
        status, me, _ = self.request("/api/me", headers=headers)
        self.assertEqual(status, 200)
        self.assertIs(me.get("agent_team_only"), True)

        # Agent-team GET & POST work normally.
        status, view, _ = self.request("/api/agent-team", headers=headers)
        self.assertEqual((status, view["configured"]), (200, True))
        self.assertEqual(self.command(headers, password=PASSWORD), (202, {"accepted": True}))

        # Every legacy GET route returns 404 (both with and without session).
        legacy_gets = (
            "/api/batches", "/api/batches/abc", "/api/runs", "/api/runs/1", "/api/rounds/1",
            "/api/costs", "/api/secrets", "/api/secrets/history", "/api/secrets/jobs/1",
            "/api/stream", "/api/delivery", "/api/delivery/history", "/api/delivery/tickets/1",
            "/api/agent-reports", "/api/agent-reports/models", "/api/agent-reports/stages",
            "/api/agent-reports/vendors", "/api/agent-reports/1", "/api/gd2/progress", "/api/gd2/progress/1",
        )
        for path in legacy_gets:
            self.assertEqual(self.request(path, headers=headers)[0], 404, f"GET {path} (authed)")
            self.assertEqual(self.request(path)[0], 404, f"GET {path} (unauthed)")

        # Every legacy POST route returns 404 (both with and without session).
        legacy_posts = (
            "/api/delivery/commands", "/api/agent-reports/order", "/api/agent-reports/confirm-end",
            "/api/agent-reports/models", "/api/agent-reports/stages", "/api/agent-reports/vendors",
            "/api/agent-reports/1/decision", "/api/quota", "/api/secrets/gh-token",
            "/api/secrets/projects/list",
        )
        for path in legacy_posts:
            self.assertEqual(self.request(path, {}, headers)[0], 404, f"POST {path} (authed)")
            self.assertEqual(self.request(path, {})[0], 404, f"POST {path} (unauthed)")

        # Logout works.
        conn = http.client.HTTPConnection(*self.address, timeout=10)
        try:
            conn.request("POST", "/api/logout", b"", headers)
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 204)
        finally:
            conn.close()
        self.assertEqual(self.request("/api/me", headers=headers)[0], 401)
        self.assertIsNotNone(team)

    def test_the_page_carries_its_own_name_before_the_login(self):
        for only, there, gone in ((True, b"Agent system", b"Listener Admin"), (False, b"<title>Listener Admin</title>", b"<title>Agent system")):
            self.serve(Fake(self.root), only_agent_team=only)
            conn = http.client.HTTPConnection(*self.address, timeout=10)
            try:
                conn.request("GET", "/")
                page = conn.getresponse().read()
            finally:
                conn.close()
            self.assertIn(there, page)
            self.assertNotIn(gone, page)

    def test_default_mode_me_omits_agent_team_only_and_keeps_legacy_routes(self):
        self.serve(Fake(self.root), only_agent_team=False)
        headers = self.session()
        status, me, _ = self.request("/api/me", headers=headers)
        self.assertEqual(status, 200)
        self.assertNotIn("agent_team_only", me)
        self.assertEqual(self.request("/api/delivery", headers=headers)[:2], (200, {"configured": False}))

    def test_main_admin_only_agent_team_starts_without_storage_or_secret_store(self):
        from unittest.mock import patch
        from tg_triage import __main__ as main_mod

        secrets_dir = self.root / "cli-secrets"
        secrets_dir.mkdir()
        _hash_file(secrets_dir / "admin-password")
        toml = self.root / "admin-only.toml"
        toml.write_text(
            f'[admin]\nbind = "127.0.0.1:8788"\nonly_agent_team = true\n\n[secrets]\ndir = {json.dumps(secrets_dir.as_posix())}\n',
            encoding="utf-8",
        )
        seen = {}

        class FakeServer:
            def __init__(self, address, db_path, password_hash_file, **kwargs):
                seen.update(address=address, db_path=db_path, password_hash_file=password_hash_file, **kwargs)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def serve_forever(self):
                seen["served"] = True

        with (patch.object(admin.secret_ipc, "harden_process"),
              patch.object(admin, "AdminServer", FakeServer),
              patch.object(admin, "_delivery", side_effect=AssertionError("delivery must not start")),
              patch.object(admin, "SecretsStore", side_effect=AssertionError("SecretsStore must not open"))):
            code = main_mod.main(["admin", "--config", os.fspath(toml)])
        self.assertEqual(code, 0)
        self.assertTrue(seen.get("served"))
        self.assertIsNone(seen["db_path"])
        self.assertIsNone(seen["secrets_store"])
        self.assertIsNone(seen["delivery"])
        self.assertIsNone(seen["secret_client"])
        self.assertIsNone(seen["vendor_client"])
        self.assertTrue(seen["only_agent_team"])

    def test_agent_team_costs_endpoint_and_filters(self):
        fake = Fake(self.root)
        self.serve(fake, only_agent_team=True)
        headers = self.session()

        # Without usage.jsonl, returns clean zero summary.
        status, empty, _ = self.request("/api/agent-team/costs?days=7&bot=all", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(empty["summary"]["total_turns"], 0)
        self.assertEqual(empty["summary"]["total_cost_usd"], 0.0)
        self.assertEqual(empty["by_bot"], [])

        # Write real usage lines into team.home/usage.jsonl (strictly isolated from legacy paths).
        now = int(self.now)
        usage_lines = [
            json.dumps({"ts": now - 3600, "stage": "ba", "ticket_key": "1", "ticket_ref": "SotaThao/microbig#140",
                        "provider": "openai", "model": "gpt-4o-mini", "tokens_in": 10000, "cache_hit_tokens": 2000, "tokens_out": 2000}),
            json.dumps({"ts": now - 7200, "stage": "dev", "ticket_key": "2", "ticket_ref": "SotaThao/microbig#142",
                        "provider": "openai", "model": "gpt-4o-mini", "tokens_in": 20000, "cache_hit_tokens": 0, "tokens_out": 5000}),
            json.dumps({"ts": now - 20 * 86400, "stage": "qa", "ticket_key": "3", "ticket_ref": "SotaThao/microbig#99",
                        "provider": "openai", "model": "gpt-4o-mini", "tokens_in": 8000, "cache_hit_tokens": 0, "tokens_out": 1000}),
        ]
        (self.root / "usage.jsonl").write_text("\n".join(usage_lines) + "\n", encoding="utf-8")

        status, body, _ = self.request("/api/agent-team/costs?days=7&bot=all", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(body["summary"]["total_turns"], 2)
        self.assertEqual(body["summary"]["tokens_in"], 30000)
        self.assertEqual(body["summary"]["tokens_out"], 7000)
        self.assertEqual({row["bot"] for row in body["by_bot"]}, {"ba", "dev"})
        self.assertEqual(len(body["by_ticket"]), 2)

        status, filtered, _ = self.request("/api/agent-team/costs?days=30&bot=qa", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(filtered["summary"]["total_turns"], 1)
        self.assertEqual(filtered["by_bot"][0]["bot"], "qa")

        # Main view includes 7-day cost summary for the overview KPI tile.
        status, view, _ = self.request("/api/agent-team", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(view["chi_phi_7_ngay"]["total_turns"], 2)

        # Invalid query parameters are rejected with 400.
        self.assertEqual(self.request("/api/agent-team/costs?bot=unknown_bot", headers=headers)[0], 400)
        self.assertEqual(self.request("/api/agent-team/costs?days=abc", headers=headers)[0], 400)

    @unittest.skipUnless(READY, "needs node with node:sqlite")
    def test_server_guide_endpoint_works_even_before_database_exists(self):
        real_team = agent_team_admin.AgentTeam(self.root / "chua-co.sqlite", PROGRAM, NODE)
        self.serve(real_team, only_agent_team=True)
        headers = self.session()

        for he, expected in (("macos", "install-agent-team-macos.sh"), ("linux", "install-agent-team.sh")):
            status, body, _ = self.request(f"/api/agent-team/server-guide/{he}", headers=headers)
            self.assertEqual(status, 200, he)
            self.assertEqual(body["he"], he)
            self.assertTrue(any(expected in item["lenh"] for step in body["muc"] for item in step["lenh"]), he)

        self.assertEqual(self.request("/api/agent-team/server-guide/windows", headers=headers)[0], 404)
        self.assertEqual(self.request("/api/agent-team/server-guide/macos")[0], 401)


if __name__ == "__main__":
    unittest.main()
