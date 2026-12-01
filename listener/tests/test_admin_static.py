import os
import re
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path


STATIC_DIR = Path(__file__).resolve().parents[1] / "src" / "tg_triage" / "admin_static"


class Markup(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.elements = []
        self.text = []
        self.inline_content = []
        self.raw_element = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))
        if tag in {"script", "style"}:
            self.raw_element = tag

    def handle_endtag(self, tag):
        if tag == self.raw_element:
            self.raw_element = None

    def handle_data(self, data):
        if self.raw_element and data.strip():
            self.inline_content.append(self.raw_element)
        elif data.strip():
            self.text.append(data.strip())


class AdminStaticTests(unittest.TestCase):
    def read(self, name):
        return (STATIC_DIR / name).read_text(encoding="utf-8")

    def test_files_exist_in_listener_package(self):
        for name in ("index.html", "app.css", "app.js"):
            with self.subTest(name=name):
                self.assertTrue((STATIC_DIR / name).is_file())
                self.assertTrue(self.read(name).strip())

    def test_html_uses_only_external_same_origin_script_and_style(self):
        markup = Markup(self.read("index.html"))
        self.assertEqual(markup.inline_content, [])
        self.assertEqual(
            [attrs.get("src") for tag, attrs in markup.elements if tag == "script"],
            ["/static/app.js"],
        )
        self.assertEqual(
            [attrs.get("href") for tag, attrs in markup.elements
             if tag == "link" and attrs.get("rel") == "stylesheet"],
            ["/static/app.css"],
        )
        for tag, attrs in markup.elements:
            with self.subTest(tag=tag, attrs=attrs):
                self.assertNotIn("style", attrs)
                self.assertNotIn(tag, {"style"})
                self.assertFalse(any(attr.startswith("on") for attr in attrs))

    def test_javascript_avoids_parser_and_execution_sinks(self):
        script = self.read("app.js")
        self.assertNotRegex(
            script,
            r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|eval)\b"
            r"|\bdocument\s*\.\s*write(?:ln)?\b|\bnew\s+Function\b",
        )

    def test_assets_have_no_external_references(self):
        for name in ("index.html", "app.css", "app.js"):
            with self.subTest(name=name):
                self.assertNotRegex(self.read(name), re.compile(r"https?://", re.IGNORECASE))

    def test_superseded_run_uses_neutral_badge_and_action_label(self):
        script = self.read("app.js")
        self.assertIn('["SUPERSEDED", "CHAT"]', script)
        self.assertIn('["SUPERSEDED", "Đã thay thế"]', script)

    def test_required_controls_and_labels(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        self.assertEqual(len(ids), sum("id" in attrs for _, attrs in markup.elements))
        for ident, expected in {
            "login-form": "form", "password": "input", "run-inputs": "div",
            "run-steps": "div", "run-proposal": "div", "run-decision": "div",
            "back-button": "button", "pause-button": "button", "follow-button": "button",
            "runs-list": "ol", "load-more": "button",
            "batch-dashboard": "main", "batches-list": "ol", "batch-messages": "ol",
            "batch-trace": "section", "batch-scope": "select", "batch-rounds": "div",
            "batch-trace-jump": "button", "choose-batch": "button", "run-view-link": "a",
        }.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], expected)
        self.assertEqual(ids["password"][1]["type"], "password")
        self.assertIn(("label", {"for": "password"}), markup.elements)
        self.assertIn(("label", {"for": "batch-scope"}), markup.elements)
        self.assertEqual(ids["batch-trace"][1]["aria-labelledby"], "batch-trace-title")
        self.assertEqual(ids["run-view-link"][1]["href"], "#runs")
        self.assertEqual(ids["pause-button"][1]["aria-label"], "Tạm dừng cập nhật realtime")
        for label in (
            "Mật khẩu", "Đầu vào", "Thinking & công cụ", "Đầu ra của trợ lý",
            "Code quyết định", "Danh sách", "Theo lượt mới nhất", "Tải thêm",
        ):
            with self.subTest(label=label):
                self.assertIn(label, markup.text)

    def test_secret_form_markup_has_no_plaintext_named_input_or_inline_script(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident in ("secret-value", "secret-confirm"):
            with self.subTest(field=ident):
                tag, attrs = ids[ident]
                self.assertEqual(tag, "input")
                self.assertEqual(attrs.get("type"), "password")
                self.assertEqual(attrs.get("autocomplete"), "off")
                self.assertNotIn("value", attrs)
                self.assertNotIn("name", attrs)
                self.assertTrue(any(tag == "label" and attrs.get("for") == ident
                                    for tag, attrs in markup.elements))
        self.assertIn("hidden", ids["secret-restart-option"][1])
        self.assertEqual(ids["secret-progress"][0], "ol")
        self.assertEqual(ids["secret-result"][1]["aria-live"], "polite")
        self.assertEqual(ids["secret-history-table"][0], "table")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_x3_secret_panel_real_dom_events_and_breakpoints(self):
        executable = Path(os.environ["TG_TRIAGE_TEST_HEADLESS"])
        self.assertTrue(executable.is_file(), "TG_TRIAGE_TEST_HEADLESS must point to an installed executable")
        markup = self.read("index.html").replace(
            '<link rel="stylesheet" href="/static/app.css">', "<style>" + self.read("app.css") + "</style>"
        ).replace('<script defer src="/static/app.js"></script>', "")
        for viewport in (390, 900, 1200):
            with self.subTest(viewport=viewport), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                fixture = root / "fixture.html"
                fixture.write_text(markup.replace("</body>", "".join(
                    "<script>" + script + "</script>" for script in (MOCK_HTTP, self.read("app.js"), UI_FLOW)
                ) + "</body>"), encoding="utf-8")
                result = subprocess.run([
                    str(executable), "--headless", "--disable-background-networking",
                    "--disable-component-update", "--disable-sync", "--no-first-run",
                    "--no-default-browser-check", "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-gpu",
                    # The offline fixture has a fake fetch. Keep Chromium's normal
                    # process model because single-process mode crashes on Windows.
                    "--disable-software-rasterizer", "--no-sandbox",
                    "--user-data-dir=" + str(root / "profile"),
                    f"--window-size={viewport},900", "--virtual-time-budget=22000", "--dump-dom",
                    fixture.as_uri() + "?viewport=" + str(viewport) + "#secrets",
                ], capture_output=True, encoding="utf-8", errors="replace", timeout=30)
                title = re.search(r"<title>([^<]*)</title>", result.stdout)
                self.assertEqual(result.returncode, 0, result.stderr[-1500:])
                self.assertIsNotNone(title, "Chromium did not produce a document")
                self.assertEqual(title[1], "SECRET_UI_PASS")


# Real shipped JS/CSS run in Chromium with local HTTP and clipboard fixtures.
MOCK_HTTP = r"""
const sentinelKey = "BROWSER_SENTINEL_NEW_KEY_17";
const sentinelPassword = "BROWSER_SENTINEL_CONFIRM_21";
const stamp = "2026-11-27T05:00:00Z";
const experiment = { state: "stopped", step: "wrong", posts: [], polls: 0, recorded: false,
  helper: true, previous: "b".repeat(32), next: "saved_next_start" };

function publicJob(post, phase, code) {
  return { id: post.id, name: "gh-token", phase, actor: "admin-ui.123456789abc", action: post.action,
    stored: phase === "stopping", check: "write_unconfirmed", started_at: stamp, finished_at: phase === "done" ? stamp : null,
    result: code ? { code, unit_pid: code === "ok_restarted" ? 745 : null, effective: "next_start" } : null };
}

window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path === "/api/secrets") {
    const active = experiment.state === "running";
    return reply(200, {
      secrets: [{ name: "gh-token", description: "GitHub", status: "Sắp hết hạn", state: "expiring",
        expiry_state: "expiring", updated_at: stamp, required: true, command: "unused" },
        { name: "admin-password", description: "Mật khẩu Admin", status: "OK", state: "ok",
          command: "sudo tg-triage secrets set admin-password --restart" }],
      telegram_session: { status: "OK", state: "ok", command: "sudo -u tglistener tg-triage login" },
      csrf_token: "a".repeat(64), helper: { available: experiment.helper, write_ready: experiment.helper },
      bot: { state: experiment.state, pid: active ? 90 : null, instance: active ? "c".repeat(32) : null },
      previous: experiment.helper ? { "gh-token": { available: true, ref: experiment.previous, updated_at: stamp } } : {},
      model: null, active_job: null
    });
  }
  if (path === "/api/secrets/history") {
    return reply(200, { entries: experiment.recorded ? [{
      ts: stamp, action: "set", name: "gh-token", actor: "admin-ui.123456789abc", source: "ui", result: experiment.next
    }] : [] });
  }
  if (path.startsWith("/api/secrets/jobs/")) {
    experiment.polls++;
    if (experiment.step === "missing") return reply(404, { error: "job_not_found" });
    const post = experiment.posts.at(-1);
    if (path.endsWith(post.id)) {
      experiment.recorded = true;
      return reply(200, { job: publicJob(post, "done", experiment.next) });
    }
    throw new Error("polled wrong job");
  }
  if (path === "/api/secrets/gh-token" || path === "/api/secrets/gh-token/rollback") {
    const parsed = JSON.parse(options.body);
    const post = { id: options.headers["Idempotency-Key"], action: path.endsWith("/rollback") ? "rollback" : "set",
      restart: parsed.restart, bot_ref: parsed.bot_ref, prev_ref: parsed.prev_ref, verify: parsed.verify,
      authOK: options.headers["X-CSRF-Token"] === "a".repeat(64) && parsed.confirm_password === sentinelPassword,
      valueOK: parsed.value === sentinelKey };
    experiment.posts.push(post);
    if (experiment.step === "wrong") return reply(401, { error: "reauth_failed" });
    if (experiment.step === "missing") return reply(503, { error: "submission_unknown" });
    if (experiment.step === "pending") return reply(202, { job: publicJob(post, "stopping", null) });
    if (experiment.step === "busy") return reply(429, { error: "rate_limited", retry_after: 60 });
    if (experiment.step === "offline") return reply(503, { error: "helper_unavailable" });
    if (experiment.step === "audit") return reply(503, { error: experiment.next });
    return reply(200, { job: publicJob(post, "done", experiment.next) });
  }
  throw new Error("unexpected endpoint");
};
"""

UI_FLOW = r"""
const byId = id => document.getElementById(id);
function must(ok, why) { if (!ok) throw new Error(why); }
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(expect, why) {
  for (let index = 0; index < 150; index++) {
    if (expect()) return;
    await wait(30);
  }
  throw new Error(why);
}
function clickAction(action) {
  const button = document.querySelector('[data-secret-action="' + action + '"]');
  must(button && !button.disabled, "action unavailable " + action);
  button.click();
}
function fillAndSubmit(action = "set") {
  if (action === "set") byId("secret-value").value = sentinelKey;
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-form").requestSubmit();
  must(!byId("secret-value").value && !byId("secret-confirm").value, "credentials in inputs after submit");
  must(!document.body.innerText.includes(sentinelKey) && !document.body.innerText.includes(sentinelPassword), "visible secret");
}
function state(state) {
  const result = byId("secret-result");
  return !result.hidden && result.dataset.state === state;
}

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => document.querySelector('[data-secret-action="set"]'), "initial render");
  must(!byId("expiry-banner").hidden, "expiry banner missing");
  must(!document.querySelector('[data-secret-name="admin-password"]'), "password has Web actions");
  clickAction("set");
  await until(() => !byId("secret-panel").hidden, "editor not visible");
  const panel = byId("secret-panel");
  must(panel.getBoundingClientRect().width > 0 && panel.getBoundingClientRect().height > 0, "editor zero size");
  must((getComputedStyle(panel).position === "fixed") === (viewport < 768), "wrong breakpoint");
  must(byId("secret-value").getBoundingClientRect().height >= 44, "key target too small");
  must(byId("secret-restart-option").hidden && !byId("secret-restart").checked, "stopped bot offered restart");
  must(byId("secret-bot-warning").innerText.includes("sau khi có GO"), "missing stopped bot instructions");
  must(byId("secret-verify").checked && document.activeElement === byId("secret-value"), "default verify or focus");
  if (viewport < 768) {
    byId("secret-submit").focus();
    byId("secret-submit").dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true }));
    must(document.activeElement === byId("secret-close"), "mobile focus not trapped");
  }
  fillAndSubmit();
  await until(() => !byId("secret-confirm-error").hidden, "reauth inline missing");
  must(byId("login-view").hidden && byId("secret-confirm").getAttribute("aria-invalid") === "true", "reauth logged out");
  must(experiment.posts[0].authOK && experiment.posts[0].valueOK &&
    !experiment.posts[0].restart && experiment.posts[0].bot_ref === null, "invalid stopped request");

  byId("secret-close").click();
  experiment.state = "running";
  clickAction("set");
  await until(() => !byId("secret-panel").hidden, "reopen for running bot");
  must(!byId("secret-restart-option").hidden && byId("secret-restart").checked, "restart default missing");
  experiment.step = "missing";
  fillAndSubmit();
  await until(() => state("helper") && !byId("secret-fields").disabled, "lost ACK lookup absent");
  const uncertainId = experiment.posts.at(-1).id;
  must(experiment.polls === 1 && !byId("secret-recovery-command").children.length, "unsafe lost ACK fallback");
  experiment.step = "pending";
  experiment.next = "ok_restarted";
  fillAndSubmit();
  await until(() => byId("secret-progress").innerText.includes("Dừng bot"), "progress absent");
  must(byId("secret-fields").disabled && byId("secret-close").disabled, "pending close or duplicate enabled");
  must(experiment.posts.at(-1).id === uncertainId, "retry generated a different job ID");
  await until(() => state("success"), "missing success");
  must(byId("secret-result").innerText.includes("PID 745"), "incorrect restarted outcome");
  must(byId("secret-result").innerText.includes("Chưa xác nhận được quyền ghi"), "verify warning missing");
  await until(() => !byId("secret-history-table").hidden, "history not refreshed");
  must(getComputedStyle(byId("secret-history-table")).display === (viewport <= 1024 ? "block" : "table"),
    "history breakpoint");
  byId("secret-close").click();
  must(document.activeElement?.dataset.secretAction === "set", "focus not restored");

  experiment.state = "running";
  for (const [code, expected] of [
    ["saved_next_start", "success"], ["restart_failed_rolled_back", "rolled-back"],
    ["rollback_failed", "rollback-failed"], ["restart_interrupted", "restart-interrupted"],
    ["rollback_restart_failed", "restart-interrupted"],
    ["rate_limited", "busy"], ["helper_unavailable", "helper"],
    ["audit_migration_required", "helper"], ["audit_legacy_changed", "helper"],
    ["audit_legacy_unsafe", "helper"], ["audit_legacy_reappeared", "helper"]
  ]) {
    clickAction("set");
    await until(() => !byId("secret-panel").hidden, "reopen editor");
    must(!byId("secret-restart-option").hidden && byId("secret-restart").checked, "running bot not defaulted");
    experiment.step = code.startsWith("audit_") ? "audit"
      : code === "helper_unavailable" ? "offline" : code === "rate_limited" ? "busy" : "done";
    experiment.next = code;
    if (code === "saved_next_start") byId("secret-restart").checked = false;
    fillAndSubmit();
    await until(() => state(expected), "missing state " + expected);
    if (code === "helper_unavailable") {
      const commands = byId("secret-recovery-command").innerText;
      must(commands.includes("sudo tg-triage secrets set gh-token") && !commands.includes("--restart"), "unsafe CLI fallback");
    }
    if (code === "audit_migration_required") {
      must(byId("secret-result").innerText.includes("migrate-audit"), "missing explicit audit setup hint");
      must(byId("secret-recovery-command").querySelector("code").textContent === "sudo tg-triage secrets migrate-audit",
        "missing explicit audit setup command");
    }
    if (code === "audit_legacy_changed") {
      must(byId("secret-result").innerText.includes("đối soát"), "missing legacy drift hint");
      must(!byId("secret-recovery-command").children.length, "offered automatic legacy reconciliation");
    }
    if (code === "audit_legacy_unsafe") {
      must(byId("secret-result").innerText.includes("không an toàn"), "unsafe legacy was shown as append-only drift");
      must(!byId("secret-recovery-command").children.length, "offered audit mutation on unsafe namespace");
    }
    if (code === "audit_legacy_reappeared") {
      must(byId("secret-result").innerText.includes("lại xuất hiện"), "missing retired-reappearance reason");
    }
    if (code === "restart_interrupted") {
      const guidance = byId("secret-result").innerText;
      must(guidance.includes("Bot đang chạy có thể vẫn dùng key MỚI"), "missing running-key ambiguity");
      must(guidance.includes("kiểm tra bot thủ công") && guidance.includes("đã có GO"), "missing manual or GO guidance");
      must(byId("secret-recovery-command").querySelector("code").textContent === "sudo tg-triage secrets status",
        "interrupted restart must suggest inspection before starting");
    }
    if (code === "rollback_restart_failed") {
      must(byId("secret-recovery-command").querySelector("code").textContent === "sudo systemctl start tg-triage",
        "confirmed old-key rollback should retain its conditional start guidance");
    }
    if (code === "saved_next_start") {
      must(!experiment.posts.at(-1).restart && byId("secret-result").innerText.includes("lần khởi động tới"),
        "incorrect save-only outcome");
    }
    byId("secret-close").click();
  }
  clickAction("rollback");
  await until(() => !byId("secret-panel").hidden, "rollback confirm absent");
  must(byId("secret-set-fields").hidden && byId("secret-previous").innerText.includes("2026"), "previous date not confirmed");
  experiment.step = "done";
  experiment.next = "ok_restarted";
  fillAndSubmit("rollback");
  await until(() => state("success"), "rollback success absent");
  must(experiment.posts.at(-1).prev_ref === experiment.previous && !experiment.posts.at(-1).valueOK, "bad rollback body");
  byId("secret-close").click();
  experiment.helper = false;
  clickAction("set");
  await until(() => byId("secret-card-gh-token").querySelector(".secret-command button"), "fallback missing");
  const fallback = byId("secret-card-gh-token").querySelector(".secret-command");
  const command = "sudo tg-triage secrets set gh-token";
  must(fallback.querySelector("code").textContent === command, "unsafe helper-down command");
  // Stub only the host clipboard APIs. Their permission prompts can outlive
  // Chromium's virtual clock, unlike the actual DOM event and selection.
  const clipboardWrites = [], legacyCopies = [];
  let denyClipboard = false;
  Object.defineProperty(navigator, "clipboard", { value: {
    async writeText(text) {
      clipboardWrites.push(text);
      if (denyClipboard) throw new DOMException("Fixture denied clipboard", "NotAllowedError");
    }
  } });
  document.execCommand = method => {
    const buffer = document.querySelector("textarea.secret-copy-buffer");
    legacyCopies.push({ method, selection: buffer?.value.slice(buffer.selectionStart, buffer.selectionEnd) });
    return false;
  };
  const copyButton = fallback.querySelector("button");
  const copyStatus = byId("copy-status");
  copyButton.click();
  await until(() => copyStatus.textContent === "Đã sao chép lệnh.", "clipboard copy unconfirmed");
  must(clipboardWrites.length === 1 && clipboardWrites[0] === command && !legacyCopies.length &&
    copyButton.textContent === "Đã chép", "clipboard got wrong command");
  denyClipboard = true;
  copyButton.click();
  await until(() => copyStatus.textContent === "Đã chọn lệnh để sao chép thủ công.", "manual copy unconfirmed");
  must(clipboardWrites.length === 2 && clipboardWrites[1] === command && legacyCopies.length === 1 &&
    legacyCopies[0].method === "copy" && legacyCopies[0].selection === command, "legacy copy got wrong selection");
  must(window.getSelection().toString() === command && document.activeElement === copyButton &&
    !document.querySelector("textarea.secret-copy-buffer") && copyButton.textContent === "Chép thủ công",
    "manual copy did not restore focus and select the exact command");
  document.title = "SECRET_UI_PASS";
})().catch(error => { document.title = "SECRET_UI_FAIL " + error.message; });
"""


if __name__ == "__main__":
    unittest.main()
