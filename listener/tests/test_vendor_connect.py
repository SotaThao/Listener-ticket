"""Connecting another Agent CLI from Admin: the helper that runs add-vendor.sh, and the two Admin endpoints."""
import contextlib
import http.client
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from tg_triage import admin, secret_ipc, vendor_connect as vendor
from tests.test_admin_service import NOW, PASSWORD, _hash_file

ACTOR = "admin-ui.0123456789ab"
CODE, KEY, TOKEN = "4/0AbCdEf-ma-dang-nhap-bi-mat", "sk-ant-api03-khoa-bi-mat-khong-duoc-lo-ra", "sk-ant-oat01-" + "bi_mat-" * 9
LINK = "https://accounts.example.com/o/oauth2/auth?client_id=1&state=2"
# Stands in for add-vendor.sh and the sign-in of a CLI, with the texts the real ones print.
LOADER = r"""
die() { echo "$*" >&2; exit 10; }
if [ "$1" = remove ]; then [ "$2" != thu ] || die "Agent Microbig đang dùng model của Thu, hãy chọn model khác trước"; echo "Đã gỡ $2."; exit; fi
echo "1/2 Chương trình"; printf '\r####      43.2%%' >&2; sleep 0.2; printf '\r########  100.0%%\n' >&2
echo "2/2 Đăng nhập"; read -r first; echo "$first" >> "$OUT"
if [ "$first" = m ]; then case $1 in
thu) echo "Xem https://help.example.com/dang-nhap trước."; echo "Mở trang sau:"; echo; echo "  LINK"; echo
  printf 'Paste the authorization code and press Enter: '; read -r code; echo "$code" >> "$OUT"
  case $code in CODE*) ;; *) echo "Error: token exchange failed for $code: \"invalid_grant\"" >&2; die "Thu chưa nhận đăng nhập này. Hãy kết nối lại để lấy mã mới." ;; esac
  printf 'Select a plan for someone.long@example.com:\n  1. g1-pro-tier\n'; [ "$code" = "CODE" ] || { sleep 0.05; echo '  2. Gói công ty'; }
  printf 'Enter plan number (or q to cancel): '
  read -r plan; echo "$plan" >> "$OUT"; echo "Signed in as someone.long@example.com (g1-pro-tier)." ;;
man-hinh) printf '\033[2J\033[1mMở\033[1Ctrang\033[0m\r\n\033]8;;LINK\007LINK\033]8;;\007\r\n\033[3GDán mã >'
  IFS= read -r -d $'\r' code; echo "$code" >> "$OUT"
  if [ "$code" != "CODE" ]; then printf '\033[2K\033[GOAuth\033[7Gerror:\033[14GThat code was not accepted\r\nPress Enter to retry'; sleep 30; fi
  printf '\r\nTOKEN\r\n' ;;
ma-thiet-bi) echo "Mở LINK và nhập mã ABCD-EF12"; sleep 1 ;;
im-lang) echo "Đang chờ"; sleep 30 ;;
esac; fi
sleep 0.3
[ "$first" != KEY-hong ] || { echo "curl: (6) error: KEY-hong" >&2; exit 7; }
echo "Đã kết nối $1. Chọn model ở phần Agent Microbig."
""".replace("LINK", LINK).replace("CODE", CODE).replace("TOKEN", TOKEN).replace("KEY", KEY)
DESCRIPTIONS = {
    "thu": {"login": {"command": ["x"], "host": "accounts.example.com"}},
    "man-hinh": {"label": "Màn hình", "login": {"command": ["x"], "terminal": True, "keys": {"K": "sk-ant-api"}, "hint": "Tạo khóa ở trang của hãng."}},
    "ma-thiet-bi": {"login": {"command": ["x"]}},
    "im-lang": {"login": {"command": ["x"]}},
    "khong-dang-nhap": {"command": ["x"]},
    "hong": {"login": {"keys": ["sai"]}},
}
PROVIDERS = {"deepseek": ["DeepSeek", "DEEPSEEK_API_KEY"], "openrouter": ["OpenRouter", "OPENROUTER_API_KEY"], "thu": ["Trùng tên", "K"]}


@unittest.skipUnless(sys.platform == "linux", "the helper runs on the server only")
class HelperTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        code, self.loaded, self.out = self.root / "code", self.root / "loaded", self.root / "out"
        (code / "vendors").mkdir(parents=True)
        self.loaded.mkdir()
        (code / "add-vendor.sh").write_text(f"OUT={self.out}\n" + LOADER)
        for name, value in DESCRIPTIONS.items():
            (code / "vendors" / f"{name}.json").write_text(json.dumps(value))
        (code / "vendors" / "Sai Ten.json").write_text("{}")
        (code / "providers.json").write_text(json.dumps(dict(providers=PROVIDERS)))
        for name, value in dict(LOADER=code / "add-vendor.sh", VENDORS=self.loaded, SOCKET=self.root / "vendors.sock", BOT_KEY=self.root / "model-key.json", QUIET=0.4).items():
            self.enterContext(patch.object(vendor, name, value))
        self.enterContext(patch.object(vendor, "peer_credentials", lambda conn: (1, 0, 0)))
        self.log = open(self.root / "log", "w+")
        self.addCleanup(self.log.close)
        self.enterContext(contextlib.redirect_stderr(self.log))
        self.seen = []

    def serve(self, idle=1, permit=None):
        """The helper with this process in the place of Admin."""
        own = secret_ipc.read_cgroup(os.getpid()).removesuffix(b"\n")
        permit = permit or (lambda conn: secret_ipc.Peer.connect(conn, uid=os.getuid(), gid=os.getgid(), cgroup=own))
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(os.fspath(vendor.SOCKET))
        listener.listen(8)
        thread = threading.Thread(target=vendor.serve, args=(listener, permit), kwargs=dict(idle=idle), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 40)
        return thread

    def call(self, op, **args):
        reply = vendor.request(op, args)
        self.seen.append(json.dumps(reply, ensure_ascii=False))
        return reply

    def until(self, *phases, seconds=8):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            job = self.call("status")["job"]
            if job["phase"] in phases:
                return job
            time.sleep(0.05)
        self.fail(f"{job} is not {phases}")

    def connect(self, name, way="link", key=""):
        return self.call("connect", vendor=name, way=way, key=key, actor=ACTOR)["job"]

    def answer(self, job, text):
        return self.call("answer", job=job["id"], turn=job["turn"], text=text)["job"]

    def refused(self, code, op, **args):
        with self.assertRaises(secret_ipc.RemoteError) as caught:
            vendor.request(op, args)
        self.assertEqual(caught.exception.code, code)

    def private(self):
        """Nothing a person typed or a CLI signed in with comes back or is logged."""
        self.log.flush()
        logged = (self.root / "log").read_text()
        for secret in (CODE, KEY, TOKEN, TOKEN[:30], "someone.long"):
            self.assertNotIn(secret, "\n".join(self.seen) + logged)
        return logged

    def test_open_the_link_paste_the_code_done(self):
        self.serve()
        job = self.connect("thu")
        self.assertEqual((job["phase"], job["vendor"], job["label"]), ("starting", "thu", "Thu"))
        job = self.until("waiting")
        self.assertEqual((job["url"], job["code"], job["turn"]), (LINK, None, 0))
        self.assertTrue(590 < job["seconds"] <= 600)
        self.refused("busy", "connect", vendor="thu", way="link", key="", actor=ACTOR)
        self.answer(job, f"  {CODE}\n")
        self.refused("job_expired", "answer", job=job["id"], turn=0, text="1")  # a second click
        # It asks for one of the plans of the account. There is only one, so nobody has to press it.
        job = self.until("done")
        self.assertEqual((job["account"], job["message"]), ("s***@example.com", "Đã kết nối thu. Chọn model ở phần Agent Microbig."))
        self.assertNotIn('"choosing"', "".join(self.seen[-1:]))
        self.assertEqual(self.out.read_text().splitlines(), ["m", CODE, "1"])
        self.private()

    def test_the_person_chooses_between_plans(self):
        self.serve()
        self.connect("thu")
        self.answer(self.until("waiting"), CODE + "-2")
        time.sleep(0.6)
        job = self.until("choosing")
        self.assertEqual(job["question"], "Select a plan for s***@example.com:")
        self.assertEqual(job["choices"], [dict(value="1", label="g1-pro-tier"), dict(value="2", label="Gói công ty")])
        self.refused("bad_format", "answer", job=job["id"], turn=1, text="3")
        self.answer(job, "2")
        self.until("done")
        self.assertEqual(self.out.read_text().splitlines()[-1], "2")

    def test_wrong_code(self):
        self.serve()
        self.connect("thu")
        self.answer(self.until("waiting"), "4/ma-sai")
        self.assertEqual(self.until("failed")["message"], "Thu chưa nhận đăng nhập này. Hãy kết nối lại để lấy mã mới.")
        # The reason is for the log, without what was typed.
        self.assertIn('vendor thu failed step=login code=10 Error: token exchange failed for …: "invalid_grant"', self.private())
        self.connect("thu")
        self.assertEqual(self.until("waiting")["turn"], 0)
        self.call("cancel", job=self.call("status")["job"]["id"])
        self.until("cancelled")

    def test_sign_in_drawn_on_a_terminal(self):
        self.serve()
        self.connect("man-hinh")
        job = self.until("waiting")
        self.assertEqual(job["url"], LINK)
        self.answer(job, "sai#1")
        started = time.monotonic()
        self.assertEqual(self.until("failed")["message"], "Màn hình chưa nhận đăng nhập này. Hãy kết nối lại để lấy mã mới.")
        self.assertLess(time.monotonic() - started, 5)  # the CLI itself would wait for another try
        self.connect("man-hinh")
        self.answer(self.until("waiting"), CODE)
        self.assertEqual(self.until("done")["account"], None)
        self.assertIn("error: That code was not accepted", self.private())

    def test_a_key_is_enough(self):
        self.serve()
        self.refused("bad_format", "connect", vendor="man-hinh", way="key", key="AIza-khong-phai", actor=ACTOR)
        self.refused("bad_format", "connect", vendor="man-hinh", way="key", key=KEY + "\nm", actor=ACTOR)
        self.refused("bad_request", "connect", vendor="man-hinh", way="key", key="", actor=ACTOR)
        self.connect("man-hinh", "key", KEY)
        self.until("done")
        # Every provider of OpenCode, with a key of any form.
        self.refused("bad_request", "connect", vendor="deepseek", way="link", key="", actor=ACTOR)
        self.assertEqual(self.connect("deepseek", "key", KEY)["label"], "DeepSeek")
        self.until("done")
        self.assertEqual(self.out.read_text().splitlines(), [KEY, KEY])
        # An error nobody foresaw is not shown in the words of a program.
        self.connect("openrouter", "key", KEY + "-hong")
        self.assertEqual(self.until("failed")["message"], "Máy chủ chưa kết nối được OpenRouter. Hãy thử lại sau.")
        self.assertIn("code=7 error: …", self.private())

    def test_deepseek_can_use_the_key_the_bot_already_has(self):
        self.serve()
        rows = lambda: {row["name"]: (row["label"], row["ways"], row["connected"]) for row in self.call("status")["vendors"]}
        self.assertNotIn("deepseek", rows())
        self.refused("bad_request", "connect", vendor="deepseek", way="bot", key="", actor=ACTOR)
        vendor.BOT_KEY.write_text(json.dumps(dict(scope="openrouter|https://openrouter.ai", key=KEY)))
        self.assertNotIn("deepseek", rows())  # whose key it is counts
        vendor.BOT_KEY.write_text(json.dumps(dict(scope="deepseek|https://api.deepseek.com/v1", key=KEY)))
        self.assertEqual(rows()["deepseek"], ("DeepSeek", ["bot", "key"], False))
        self.assertNotIn("deepseek", dict(self.call("status")["providers"]))
        self.refused("bad_request", "connect", vendor="deepseek", way="bot", key=KEY, actor=ACTOR)
        self.refused("bad_request", "connect", vendor="thu", way="bot", key="", actor=ACTOR)
        self.connect("deepseek", "bot")
        self.until("done")
        self.assertEqual(self.out.read_text().splitlines(), ["bot"])  # the loader reads the key itself
        (self.loaded / "deepseek").mkdir()
        (self.loaded / "deepseek" / "vendor.json").write_text(json.dumps({"label": "DeepSeek", "login": {"keys": {"K": ""}}, "models": {"x": ["low"]}}))
        self.assertEqual(rows()["deepseek"], ("DeepSeek", ["bot", "key"], True))
        self.private()

    def test_device_code(self):
        self.serve()
        self.connect("ma-thiet-bi")
        job = self.until("waiting")
        self.assertEqual((job["url"], job["code"]), (LINK, "ABCD-EF12"))
        self.until("done")

    def test_cancel_and_time_limits(self):
        self.serve()
        self.connect("thu")
        job = self.until("waiting")
        self.refused("job_not_found", "cancel", job="khac")
        self.call("cancel", job=job["id"])
        self.until("cancelled", seconds=3)
        self.refused("job_not_found", "answer", job=job["id"], turn=0, text=CODE)
        with patch.object(vendor, "SIGN_IN", 1):
            self.connect("thu")
            self.assertEqual(self.until("failed")["message"], "Quá 10 phút chưa đăng nhập xong nên đã dừng.")
        with patch.object(vendor, "OPEN", 1):
            self.connect("im-lang")
            self.assertEqual(self.until("failed")["message"], "Im-lang chưa đưa ra đường dẫn đăng nhập. Hãy thử lại sau.")
        self.assertNotIn(CODE, self.out.read_text())

    def test_what_can_be_connected(self):
        def load(name, value):
            (self.loaded / name).mkdir()
            (self.loaded / name / "vendor.json").write_text(value if type(value) is str else json.dumps(value))
        load("thu", dict(DESCRIPTIONS["thu"], models={"thu-b": ["low"], "thu-a": ["high"]}))
        load("deepseek", {"label": "DeepSeek", "login": {"keys": {"K": ""}}, "models": {"x": ["low"]}})
        load("vo", "{")
        self.serve()
        status = self.call("status")
        self.assertEqual([(row["name"], row["label"], row["connected"], row["models"], row["ways"]) for row in status["vendors"]], [
            ("deepseek", "DeepSeek", True, 1, ["key"]), ("im-lang", "Im-lang", False, 0, ["link"]),
            ("khong-dang-nhap", "Khong-dang-nhap", False, 0, ["none"]), ("ma-thiet-bi", "Ma-thiet-bi", False, 0, ["link"]),
            ("man-hinh", "Màn hình", False, 0, ["link", "key"]), ("thu", "Thu", True, 2, ["link"])])
        self.assertEqual(status["providers"], [["openrouter", "OpenRouter"]])  # not the ones with a row of their own
        self.call("remove", vendor="thu", actor=ACTOR)
        self.assertEqual(self.until("failed")["message"], "Agent Microbig đang dùng model của Thu, hãy chọn model khác trước")
        self.assertEqual(self.call("remove", vendor="deepseek", actor=ACTOR)["job"]["phase"], "removing")
        self.assertEqual(self.until("done")["message"], "Đã gỡ deepseek.")

    def test_a_loader_that_ends_at_once_still_says_why(self):
        def start(*args, _start=vendor.subprocess.Popen, **options):
            process = _start(*args, **options)
            process.wait()
            return process
        (self.loaded / "thu").mkdir()
        (self.loaded / "thu" / "vendor.json").write_text(json.dumps(dict(DESCRIPTIONS["thu"], models={"thu-a": ["high"]})))
        self.serve()
        with patch.object(vendor.subprocess, "Popen", start):
            self.call("remove", vendor="thu", actor=ACTOR)
        self.assertEqual(self.until("failed")["message"], "Agent Microbig đang dùng model của Thu, hãy chọn model khác trước")

    def test_only_admin_may_call_and_it_leaves_when_idle(self):
        other = lambda conn: secret_ipc.Peer.connect(conn, uid=os.getuid(), gid=os.getgid(), cgroup=b"0::/system.slice/khac.service")
        thread = self.serve(idle=1, permit=other)
        self.refused("helper_unavailable", "status")
        self.refused("helper_unavailable", "connect", vendor="thu", way="link", key="", actor=ACTOR)
        self.assertFalse(self.out.exists())
        thread.join(4)
        self.assertFalse(thread.is_alive())
        with patch.object(vendor, "peer_credentials", lambda conn: (9, 1000, 1000)):
            with contextlib.suppress(OSError):
                vendor.SOCKET.unlink()
            self.serve(idle=1)
            self.refused("helper_incompatible", "status")

    def test_only_known_requests(self):
        self.serve()
        good = dict(vendor="thu", way="link", key="", actor=ACTOR)
        for op, args in (("xem", {}), ("status", {"a": 1}), ("connect", {}), ("connect", dict(good, way="khac")), ("connect", dict(good, vendor="../thu")),
                         ("connect", dict(good, vendor="khong-co")), ("connect", dict(good, actor="cli.root")), ("connect", dict(good, key=None)),
                         ("connect", dict(good, key="abc")), ("answer", dict(job="a", turn="0", text="b")), ("remove", dict(vendor="thu"))):
            with self.subTest(op=op, args=args):
                self.refused("bad_request", op, **args)
        self.assertIsNone(self.call("status")["job"])


@unittest.skipUnless(sys.platform == "linux", "the helper runs on the server only")
class ProviderTests(unittest.TestCase):
    def test_the_installed_list_fits_one_reply(self):
        code = Path(__file__).resolve().parents[1] / "gd2-native"
        with patch.object(vendor, "LOADER", code / "add-vendor.sh"), patch.object(vendor, "VENDORS", Path("/khong-co")), \
                patch.object(vendor, "BOT_KEY", Path("/khong-co")):  # the deploy tool runs this as root, which can read the real one
            listed = vendor.listing()
        self.assertEqual([(row["label"], row["ways"]) for row in listed["vendors"]], [("Antigravity", ["link"]), ("Claude", ["link", "key"])])
        self.assertGreater(len(listed["providers"]), 250)
        self.assertEqual(listed["providers"][0], ["openrouter", "OpenRouter"])
        self.assertLess(len(json.dumps(listed)), vendor.REPLY / 4)


class AdminTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        _hash_file(root / "passwd")
        (root / "vendors.sock").touch()
        self.enterContext(patch.object(vendor, "SOCKET", root / "vendors.sock"))
        self.enabled = self.enterContext(patch.object(admin, "_models_enabled", return_value=True))
        self.calls, self.error = [], None
        self.server = admin.AdminServer(("127.0.0.1", 0), root / "unused.sqlite3", root / "passwd", clock=lambda: NOW,
                                        session_hours=1, vendor_client=self.client)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        status, headers, _ = self.send("/api/login", dict(password=PASSWORD))
        self.assertEqual(status, 204)
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]

    def client(self, op, args):
        self.calls.append((op, dict(args)))
        if self.error:
            raise secret_ipc.RemoteError(self.error)
        return dict(vendors=[], job=None)

    def send(self, path="/api/agent-reports/vendors", body=None, headers=None, cookie=None):
        headers = dict(headers or {}, **({"Cookie": cookie} if cookie else {}))
        with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=3)) as conn:
            if body is None:
                conn.request("GET", path, headers=headers)
            else:
                conn.request("POST", path, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
            response = conn.getresponse()
            return response.status, response.headers, response.read()

    def get(self):
        status, _, raw = self.send(cookie=self.cookie)
        return status, json.loads(raw)

    def post(self, body, **headers):
        self.calls.clear()
        token = self.server.sessions.context(self.cookie.split("=", 1)[1])[0]
        headers = {"Origin": f"http://127.0.0.1:{self.server.server_port}", "X-CSRF-Token": token, **headers}
        status, _, raw = self.send(body=body, headers=headers, cookie=self.cookie)
        self.assertNotIn(PASSWORD, raw.decode())
        self.assertNotIn(KEY, raw.decode())
        return status, json.loads(raw)

    def test_reading_the_quota_again_needs_only_this_page(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        token = self.server.sessions.context(self.cookie.split("=", 1)[1])[0]
        with patch.object(admin.vendor_quota, "read_again", side_effect=[5.5, OSError()]) as ask:
            for headers, cookie, status in (({"Origin": origin, "X-CSRF-Token": token}, None, 401), ({"Origin": origin}, self.cookie, 403),
                                            ({"Origin": "http://evil.example", "X-CSRF-Token": token}, self.cookie, 403)):
                self.assertEqual(self.send("/api/quota", {}, headers, cookie)[0], status)
            ask.assert_not_called()
            answers = [self.send("/api/quota", {}, {"Origin": origin, "X-CSRF-Token": token}, self.cookie) for _ in range(2)]
        self.assertEqual([(status, json.loads(raw)) for status, _, raw in answers], [(202, {"asked": 5.5}), (503, {"error": "unavailable"})])

    def test_shown_only_where_the_helper_is_installed(self):
        status, data = self.get()
        self.assertEqual((status, data["configured"], len(data["csrf_token"]), self.calls), (200, True, 64, [("status", {})]))
        self.enabled.return_value = False
        self.assertEqual(self.get(), (200, {"configured": False}))
        self.enabled.return_value = True
        vendor.SOCKET.unlink()
        self.assertEqual(self.get(), (200, {"configured": False}))
        self.assertEqual(len(self.calls), 1)
        vendor.SOCKET.touch()
        self.error = "helper_unavailable"
        self.assertEqual(self.get()[0], 503)
        self.assertEqual(self.send()[0], 401)

    def test_connecting_needs_this_page_and_the_password(self):
        ask = dict(action="connect", vendor="claude", way="key", key=KEY, confirm_password=PASSWORD)
        self.assertEqual(self.post(ask, Origin="http://khac.example")[0], 403)
        self.assertEqual(self.post(ask, **{"X-CSRF-Token": "0" * 64})[0], 403)
        self.assertEqual(self.post(dict(ask, confirm_password="sai"))[1], {"error": "reauth_failed"})
        self.assertEqual(self.post({key: value for key, value in ask.items() if key != "confirm_password"})[0], 400)
        self.assertEqual(self.post(dict(action="khac"))[0], 400)
        self.assertEqual(self.calls, [])
        status, _ = self.post(ask)
        self.assertEqual(status, 202)
        op, args = self.calls[0]
        self.assertRegex(args.pop("actor"), r"^admin-ui\.[0-9a-f]{12}$")
        self.assertEqual((op, args), ("connect", dict(vendor="claude", way="key", key=KEY)))
        self.assertEqual(self.post(dict(action="remove", vendor="claude", confirm_password=PASSWORD))[0], 202)
        self.assertEqual(self.calls[0][0], "remove")

    def test_answers_go_to_the_running_sign_in(self):
        answer = dict(action="answer", job="1", turn=0, text=CODE)
        self.assertEqual(self.post(answer)[0], 202)
        self.assertEqual(self.calls, [("answer", dict(job="1", turn=0, text=CODE))])
        self.assertEqual(self.post(dict(action="cancel", job="1"))[0], 202)
        for code, status in (("busy", 409), ("job_expired", 409), ("job_not_found", 409), ("bad_format", 400), ("bad_request", 400), ("helper_unavailable", 503)):
            self.error = code
            self.assertEqual(self.post(answer), (status, {"error": code}))
        self.assertEqual(self.post(answer, Origin="http://khac.example")[0], 403)


if __name__ == "__main__":
    unittest.main()
