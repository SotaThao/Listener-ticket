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

    def test_codex_auth_busy_text_is_in_both_the_error_table_and_the_history_labels(self):
        script = self.read("app.js")
        text = "Bot đang có phiên Codex App Server chạy — thử lại sau ít phút. Chưa thay đổi gì."
        for name in ("codexErrors", "secretHistoryLabels"):
            with self.subTest(table=name):
                table = re.search(r"const " + name + r" = \{(.*?)\n  \};", script, re.S)
                self.assertIsNotNone(table)
                self.assertIn('code_repro_busy: "' + text + '"', table.group(1))

    def test_superseded_run_uses_neutral_badge_and_action_label(self):
        script = self.read("app.js")
        self.assertIn('["SUPERSEDED", "CHAT"]', script)
        self.assertIn('["SUPERSEDED", "Đã thay thế"]', script)

    def test_code_repro_run_labels_and_listener_step(self):
        script = self.read("app.js")
        self.assertIn('["CODE_REPRO", "CHAT"]', script)
        self.assertIn('["CODE_REPRO", "Tái hiện trên code (chỉ đọc)"]', script)
        self.assertIn('step.link === "listener"', script)
        self.assertIn('run.phase === "code_repro"', script)
        self.assertIn("Kết luận Code Repro", script)
        self.assertIn('"Listener"', script)

    def test_code_repro_strings_match_the_trace_writer(self):
        # app.js keeps these as literals (no import across the JS/Python border); this ties them to the owner.
        from tg_triage import classification_log
        phase = getattr(classification_log, "PHASE_CODE_REPRO", None)
        if phase is None:
            self.skipTest("classification_log.PHASE_CODE_REPRO is not merged into this tree yet")
        self.assertEqual(phase, "code_repro")
        self.assertIn('run.phase === "' + phase + '"', self.read("app.js"))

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
        for ident in ("secret-value", "secret-confirm", "codex-model-password"):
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

    def headless_title(self, viewport, mock, flow, fragment="secrets"):
        """Run the shipped HTML/CSS/JS in Chromium with a fake fetch and return the title the flow sets."""
        executable = Path(os.environ["TG_TRIAGE_TEST_HEADLESS"])
        self.assertTrue(executable.is_file(), "TG_TRIAGE_TEST_HEADLESS must point to an installed executable")
        markup = self.read("index.html").replace(
            '<link rel="stylesheet" href="/static/app.css">', "<style>" + self.read("app.css") + "</style>"
        ).replace('<script defer src="/static/app.js"></script>', "")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture.html"
            fixture.write_text(markup.replace("</body>", "".join(
                "<script>" + script + "</script>" for script in (mock, self.read("app.js"), flow)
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
                fixture.as_uri() + "?viewport=" + str(viewport) + "#" + fragment,
            ], capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        title = re.search(r"<title>([^<]*)</title>", result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIsNotNone(title, "Chromium did not produce a document")
        return title[1]

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_x3_secret_panel_real_dom_events_and_breakpoints(self):
        for viewport in (390, 900, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, UI_FLOW), "SECRET_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_s4_codex_auth_panel_real_dom_events_and_breakpoints(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODEX_HTTP + CODEX_MODEL_HTTP,
                                                     CODEX_FLOW + CODEX_MODEL_FLOW), "CODEX_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_code_repro_steps_real_dom_at_phone_and_desktop(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODE_REPRO_HTTP, CODE_REPRO_FLOW, "run-7"),
                                 "CODE_REPRO_UI_PASS")

    def test_s4_codex_auth_panel_markup(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident, tag in {"secret-account": "p", "secret-expiry-field": "div", "secret-verify-option": "label",
                           "secret-rollback": "button"}.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], tag)
        # Rollback is a plain button: it must never submit the paste form or carry a credential.
        self.assertEqual(ids["secret-rollback"][1].get("type"), "button")
        self.assertIn("hidden", ids["secret-rollback"][1])
        self.assertIn("hidden", ids["secret-account"][1])
        self.assertIn("Quay về bản trước", markup.text)
        # The paste field for auth.json is the existing masked input, not a textarea.
        self.assertEqual((ids["secret-value"][1].get("type"), ids["secret-value"][1].get("autocomplete")),
                         ("password", "off"))
        self.assertFalse(any(tag == "textarea" for tag, _ in markup.elements))
        css = self.read("app.css")
        self.assertIn(".action-btn.secret-primary {", css)
        self.assertNotRegex(css, r"(?m)^\.secret-primary \{")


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


# S4: the codex-auth account card and its shared panel, real shipped JS/CSS with a fake fetch.
CODEX_HTTP = r"""
const sentinelAuth = "BROWSER_SENTINEL_AUTH_JSON_29";
const sentinelPassword = "BROWSER_SENTINEL_CONFIRM_33";
const stamp = "2026-12-07T12:00:00Z";
const experiment = { configured: false, previous: false, posts: [], recorded: false, step: "done", helper: true, refless: false };

function codexBlock() {
  return experiment.configured
    ? { configured: true, account: "a***@example.com", plan: "plus", verified_at: stamp,
        previous_available: experiment.previous }
    : { configured: false, account: null, plan: null, verified_at: null, previous_available: false };
}

function publicJob(post, phase, code, check) {
  return { id: post.id, name: post.name, phase, actor: "admin-ui.123456789abc", action: post.action,
    stored: true, check: check || "verified", started_at: stamp, finished_at: phase === "done" ? stamp : null,
    result: code ? { code, unit_pid: null, effective: "next_start" } : null };
}

window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path === "/api/secrets") {
    return reply(200, {
      secrets: [{ name: "gh-token", description: "GitHub", status: "OK", state: "ok", expiry_state: "ok",
        updated_at: stamp, required: true, command: "unused" },
        { name: "codex-auth", description: "Tài khoản Codex (App Server)", expiry_state: "ok",
          status: experiment.configured ? "OK" : "Thiếu", state: experiment.configured ? "ok" : "missing",
          updated_at: experiment.configured ? stamp : null, required: true, command: null }],
      telegram_session: { status: "OK", state: "ok", command: "sudo -u tglistener tg-triage login" },
      csrf_token: "a".repeat(64), helper: { available: experiment.helper, write_ready: experiment.helper },
      bot: { state: "running", pid: 90, instance: "c".repeat(32) },
      previous: { "gh-token": { available: true, ref: "d".repeat(32), updated_at: stamp },
        "codex-auth": { available: experiment.previous, ref: experiment.previous && !experiment.refless ? "b".repeat(32) : null,
          updated_at: stamp } },
      codex: experiment.helper ? codexBlock() : null, model: null, active_job: null
    });
  }
  if (path === "/api/secrets/history") {
    return reply(200, { entries: experiment.recorded ? [{
      ts: stamp, action: "set", name: "codex-auth", actor: "admin-ui.123456789abc", source: "ui",
      result: "saved_next_start" }] : [] });
  }
  const route = /^\/api\/secrets\/([a-z.-]+?)(\/rollback)?$/.exec(path);
  if (route) {
    const parsed = JSON.parse(options.body);
    const post = { id: options.headers["Idempotency-Key"], name: route[1], path, action: route[2] ? "rollback" : "set",
      body: parsed, csrf: options.headers["X-CSRF-Token"] };
    experiment.posts.push(post);
    if (experiment.step === "bad_format") return reply(400, { error: "bad_format" });
    if (experiment.step.startsWith("verify_")) {
      return reply(200, { job: publicJob(post, "done", "verify_failed", experiment.step.slice("verify_".length)) });
    }
    if (experiment.step === "previous_invalid") return reply(200, { job: publicJob(post, "done", "previous_invalid") });
    if (experiment.step === "previous_network") return reply(200, { job: publicJob(post, "done", "previous_invalid", "network") });
    if (experiment.step === "recovery_required") return reply(200, { job: publicJob(post, "done", "recovery_required") });
    if (experiment.step === "write_failed") return reply(200, { job: publicJob(post, "done", "write_failed_rolled_back") });
    if (experiment.step === "interrupted") return reply(200, { job: publicJob(post, "done", "interrupted_no_change") });
    if (experiment.step === "helper_down") return reply(503, { error: "helper_unavailable" });
    if (experiment.step === "no_previous") {
      experiment.previous = false;
      return reply(409, { error: "no_previous" });
    }
    experiment.configured = true;
    experiment.previous = post.action === "set" || experiment.previous;
    experiment.recorded = true;
    return reply(200, { job: publicJob(post, "done", "saved_next_start") });
  }
  throw new Error("unexpected endpoint " + path);
};
"""

CODEX_FLOW = r"""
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
const codexButton = () => document.querySelector('[data-secret-name="codex-auth"]');
const shown = id => !byId(id).hidden;
const visible = text => document.body.innerText.includes(text);
const resultText = () => byId("secret-result").innerText;
async function openCodex() {
  await until(() => codexButton() && !codexButton().disabled, "codex button unavailable");
  codexButton().click();
  await until(() => !byId("secret-panel").hidden, "codex panel not visible");
}
async function closePanel() {
  byId("secret-close").click();
  await until(() => byId("secret-panel").hidden, "panel did not close");
}
function fill(value, password = sentinelPassword) {
  byId("secret-value").value = value;
  byId("secret-confirm").value = password;
}
function cleared() {
  must(!byId("secret-value").value && !byId("secret-confirm").value, "credentials left in the inputs");
  must(!visible(sentinelAuth) && !visible(sentinelPassword), "credential visible on the page");
}

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => codexButton(), "codex card missing");
  const card = byId("secret-card-codex-auth");
  must(card.innerText.includes("Tài khoản Codex (App Server)") && card.innerText.includes("codex-auth"), "card heading");
  must(card.innerText.includes("Chưa cấu hình tài khoản Codex. Bot chưa dùng được App Server."), "empty account line");
  must(codexButton().textContent === "Cấu hình tài khoản", "configure label");
  must(getComputedStyle(codexButton()).backgroundColor !== getComputedStyle(document.querySelector('[data-secret-name="gh-token"]')).backgroundColor,
    "primary button fill overridden by .action-btn");

  await openCodex();
  const panel = byId("secret-panel");
  must((getComputedStyle(panel).position === "fixed") === (viewport < 768), "wrong breakpoint");
  must(byId("secret-panel-title").textContent === "Đổi tài khoản Codex (App Server)", "panel title");
  must(document.querySelector('label[for="secret-value"]').textContent === "Nội dung auth.json", "value label");
  const field = byId("secret-value");
  must(field.type === "password" && field.getAttribute("autocomplete") === "off" && field.maxLength === 60000,
    "auth.json field is not a masked input below the 64 KiB body limit");
  must(document.activeElement === field && field.getBoundingClientRect().height >= 44, "focus or target size");
  must(byId("secret-value-hint").querySelector("code")?.textContent === "codex login", "codex login hint");
  must(byId("secret-expiry-field").hidden && byId("secret-verify-option").hidden, "key-only fields shown");
  must(byId("secret-restart-option").hidden && !byId("secret-restart").checked, "restart offered for the account");
  must(byId("secret-bot-warning").innerText.includes("Không restart bot — kết nối App Server kế tiếp dùng tài khoản mới."),
    "no-restart note");
  must(byId("secret-submit").textContent === "Lưu tài khoản" && byId("secret-submit").disabled === false, "submit");
  must(shown("secret-rollback") && byId("secret-rollback").disabled, "rollback must be disabled without a previous account");
  if (viewport < 768) must(byId("secret-account").innerText.startsWith("Chưa cấu hình tài khoản Codex"), "phone account line");
  else must(getComputedStyle(byId("secret-account")).display === "none", "desktop duplicates the account line");

  // Rollback has nothing to go back to: clicking the disabled button sends nothing.
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-rollback").click();
  await wait(100);
  must(experiment.posts.length === 0, "rollback sent while disabled");

  // Failure paths keep the panel open with the credential field emptied.
  experiment.step = "bad_format";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => !byId("secret-key-error").hidden, "bad_format inline error");
  must(byId("secret-key-error").innerText.includes("không đúng định dạng"), "bad_format copy");
  must(byId("secret-value").getAttribute("aria-invalid") === "true" && !byId("secret-form").hidden, "retry not possible");
  // Every fixed verify check has its own copy, shown inline, and keeps the form for a retry.
  const verifyCopy = { auth: "OpenAI không chấp nhận tài khoản này.", network: "Không kiểm tra được tài khoản với OpenAI",
    timeout: "Kiểm tra tài khoản quá thời gian.", unsupported: "Tài khoản này chưa dùng được với App Server",
    cli_missing: "Máy chủ chưa có công cụ Codex" };
  for (const [check, copy] of Object.entries(verifyCopy)) {
    experiment.step = "verify_" + check;
    fill(sentinelAuth);
    byId("secret-form").requestSubmit();
    cleared();
    await until(() => byId("secret-key-error").innerText.includes(copy), "verify_failed copy for " + check);
    must(byId("secret-key-error").innerText.includes("Đã giữ tài khoản cũ.") && !byId("secret-form").hidden &&
      !byId("secret-recovery-command").children.length, "verify_failed state for " + check);
    must(!byId("secret-key-error").innerText.includes("sudo"), "verify_failed offers a CLI command for " + check);
  }
  experiment.step = "write_failed";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => !byId("secret-result").hidden && resultText().includes("Không lưu được tài khoản. Đã giữ tài khoản đang dùng."),
    "write_failed_rolled_back copy");
  must(byId("secret-result").dataset.state === "input" && !byId("secret-form").hidden, "write_failed retry not possible");

  // No `tg-triage secrets set|rollback codex-auth` exists: helper trouble never offers a command to copy.
  const noCli = () => !byId("secret-recovery-command").children.length && !document.body.innerText.includes("sudo tg-triage");
  experiment.step = "helper_down";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => byId("secret-result").dataset.state === "helper" && !byId("secret-result").hidden, "helper_unavailable state");
  must(resultText() === "Helper chưa sẵn sàng — thử lại sau, không có lệnh CLI cho tài khoản Codex." && noCli(),
    "helper_unavailable copy or command: " + resultText());
  await closePanel();
  await openCodex();
  experiment.step = "interrupted";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => byId("secret-result").dataset.state === "helper" && !byId("secret-result").hidden, "interrupted state");
  must(resultText().startsWith("Thao tác bị ngắt, chưa đổi gì.") && noCli(), "interrupted_no_change copy or command: " + resultText());
  await closePanel();
  await openCodex();

  // The client measures the serialized body in UTF-8 bytes: 40000 characters of "é" fit the field but not the body.
  experiment.step = "done";
  const sentBefore = experiment.posts.length;
  fill("é".repeat(40000));
  byId("secret-form").requestSubmit();
  await until(() => !byId("secret-key-error").hidden, "oversize error");
  must(byId("secret-key-error").innerText.startsWith("Nội dung quá lớn") && experiment.posts.length === sentBefore &&
    byId("secret-value").getAttribute("aria-invalid") === "true" && !byId("secret-form").hidden, "oversize body was sent");
  byId("secret-value").value = "";

  // Success: exact copy, no restart, nothing sensitive in the request beyond the pasted value.
  experiment.step = "done";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => !byId("secret-result").hidden && byId("secret-result").dataset.state === "success", "success state");
  must(resultText() === "Đã đổi tài khoản Codex (App Server). Lưu xong, áp dụng ở kết nối kế tiếp.", "success copy: " + resultText());
  const post = experiment.posts.at(-1);
  must(post.path === "/api/secrets/codex-auth" && post.action === "set" && post.csrf === "a".repeat(64), "wrong route or csrf");
  must(post.body.value === sentinelAuth && post.body.confirm_password === sentinelPassword, "request body lost the input");
  must(post.body.restart === false && post.body.bot_ref === null && post.body.expires_at === null &&
    post.body.model_ref === null && post.body.verify === true, "request shape");
  must(byId("secret-form").hidden && !byId("secret-close").disabled && byId("secret-close").textContent === "Đóng", "terminal state");
  await until(() => byId("secret-card-codex-auth").innerText.includes("Đang dùng: a***@example.com · Gói: Plus · Verify lúc"),
    "account line not refreshed");
  must(/Verify lúc \d\d\/\d\d\/2026 \d\d:\d\d · Có bản trước/.test(byId("secret-card-codex-auth").innerText),
    "account line parts");
  await until(() => !byId("secret-history-table").hidden, "history not refreshed");
  must(byId("secret-history-rows").innerText.includes("Đã lưu, áp dụng ở kết nối kế tiếp"), "history label");
  must(byId("secret-history-rows").innerText.includes("codex-auth"), "history key");
  await closePanel();
  must(document.activeElement === codexButton() && codexButton().textContent === "Đổi tài khoản", "focus or label after close");

  // The helper block says there is a previous account but its entry has no ref: rollback stays disabled.
  experiment.refless = true;
  await openCodex();
  must(byId("secret-rollback").disabled, "rollback enabled without a previous ref");
  await closePanel();
  experiment.refless = false;

  // A previous account now exists: rollback is enabled and calls the rollback route with the previous ref only.
  await openCodex();
  must(!byId("secret-rollback").disabled, "rollback still disabled with a previous account");
  must(byId("secret-card-codex-auth").innerText.includes("Có bản trước"), "previous marker");
  byId("secret-value").value = sentinelAuth;
  byId("secret-confirm").value = "";
  const before = experiment.posts.length;
  byId("secret-rollback").click();
  await wait(100);
  must(experiment.posts.length === before, "rollback sent without the admin password");
  byId("secret-confirm").value = sentinelPassword;
  // `no_previous` after a stale panel: the account line and the panel must agree there is nothing to go back to.
  experiment.step = "no_previous";
  byId("secret-rollback").click();
  cleared();
  await until(() => resultText().includes("Chưa có bản trước để quay về."), "no_previous copy");
  await until(() => byId("secret-rollback").disabled, "rollback still enabled after no_previous");
  must(!byId("secret-previous").innerText.includes("Bản trước được thay lúc") && byId("secret-previous").hidden,
    "panel still claims a previous account: " + byId("secret-previous").innerText);
  must(byId("secret-card-codex-auth").innerText.includes("Chưa có bản trước"), "account line after no_previous");
  await closePanel();
  experiment.previous = true;
  await openCodex();
  byId("secret-confirm").value = sentinelPassword;
  experiment.step = "previous_invalid";
  byId("secret-rollback").click();
  cleared();
  await until(() => !byId("secret-result").hidden && byId("secret-result").dataset.state === "input", "previous_invalid state");
  must(resultText().includes("Bản trước không còn dùng được") && !byId("secret-form").hidden, "previous_invalid copy");
  experiment.step = "previous_network";
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-rollback").click();
  cleared();
  await until(() => resultText().includes("Chưa kiểm tra được bản trước"), "previous_invalid network copy");
  must(!resultText().includes("codex login"), "temporary rollback failure asks for a new login");
  experiment.step = "done";
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-rollback").click();
  cleared();
  await until(() => byId("secret-result").dataset.state === "success" && !byId("secret-result").hidden, "rollback success");
  const rollback = experiment.posts.at(-1);
  must(rollback.path === "/api/secrets/codex-auth/rollback" && rollback.action === "rollback", "rollback route");
  must(rollback.body.prev_ref === "b".repeat(32) && rollback.body.restart === false && rollback.body.bot_ref === null &&
    !("value" in rollback.body), "rollback body");
  must(resultText() === "Đã quay về tài khoản Codex trước đó. Lưu xong, áp dụng ở kết nối kế tiếp.", "rollback copy: " + resultText());
  await closePanel();

  await openCodex();
  experiment.step = "recovery_required";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => resultText().includes("Tài khoản Codex có thể đã đổi"), "Codex recovery copy");
  must(byId("secret-form").hidden && !byId("secret-recovery-command").children.length,
    "Codex recovery offers a retry or a generic command");
  await closePanel();

  // The shared panel returns to its key layout for other secrets.
  document.querySelector('[data-secret-name="gh-token"][data-secret-action="set"]').click();
  await until(() => !byId("secret-panel").hidden, "gh-token panel");
  must(byId("secret-panel-title").textContent === "Thay gh-token" && byId("secret-submit").textContent === "Lưu key", "key title");
  must(document.querySelector('label[for="secret-value"]').textContent === "Key mới" && byId("secret-value").maxLength === 4096,
    "key field not restored");
  must(!byId("secret-expiry-field").hidden && !byId("secret-verify-option").hidden && byId("secret-rollback").hidden &&
    byId("secret-account").hidden, "key-only layout not restored");
  must(byId("secret-value-hint").textContent === "Dán key, không có khoảng trắng.", "key hint not restored");
  // The codex-auth row has `command: null` (no CLI fallback) and its state comes from the helper's
  // `codex` block. With the helper down the card stays honest and offers no command to copy.
  byId("secret-close").click();
  await until(() => byId("secret-panel").hidden, "gh-token panel did not close");
  experiment.helper = false;
  document.querySelector('[data-secret-name="gh-token"][data-secret-action="set"]').click();
  await until(() => byId("secret-card-codex-auth").innerText.includes("Chưa đọc được trạng thái tài khoản Codex."),
    "helper-down codex line");
  const downCard = byId("secret-card-codex-auth");
  must(downCard.innerText.includes("Đổi tài khoản cần dịch vụ ghi key chạy trên server.") &&
    !downCard.querySelector(".secret-command") && !downCard.querySelector("[data-secret-action]"),
    "helper-down codex card offers an action or a command");
  await testCodexModel();
  document.title = "CODEX_UI_PASS";
})().catch(error => { document.title = "CODEX_UI_FAIL " + error.message; });
"""


CODEX_MODEL_HTTP = r"""
const defaultModel = "gpt-6.2-sol";
const otherModel = "gpt-6.2-astra";
const previousModelRef = "e".repeat(32);
const modelStamp = "2026-12-07T08:24:00+07:00";
const modelExperiment = { enabled: false, complete: false, check: null, appServerBusy: false, posts: [], polls: 0, job: null,
  status: { transport: "app_server", default: defaultModel, allowed: [defaultModel, otherModel],
    effective: defaultModel, selected: null, selected_state: "none", previous: null, updated_at: null } };
const fetchAccounts = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (modelExperiment.enabled && path === "/api/secrets") {
    const payload = await (await fetchAccounts(path, options)).json();
    payload.codex_model = modelExperiment.status;
    payload.previous["codex-model"] = { available: Boolean(modelExperiment.status.previous),
      ref: modelExperiment.status.previous ? previousModelRef : null, updated_at: modelExperiment.status.updated_at };
    payload.active_job = modelExperiment.job;
    return reply(200, payload);
  }
  if (path === "/api/secrets/codex-model" || path === "/api/secrets/codex-model/rollback") {
    const action = path.endsWith("/rollback") ? "rollback" : "set";
    const body = JSON.parse(options.body);
    const post = { id: options.headers["Idempotency-Key"], csrf: options.headers["X-CSRF-Token"],
      name: "codex-model", action, path, body };
    modelExperiment.posts.push(post);
    if (body.confirm_password !== sentinelPassword) return reply(401, { error: "reauth_failed" });
    if (action === "set" && modelExperiment.appServerBusy) return reply(409, { error: "code_repro_busy" });
    modelExperiment.job = { ...publicJob(post, "verifying", null, "pending"), stored: false };
    return reply(202, { job: modelExperiment.job });
  }
  if (modelExperiment.job && path === "/api/secrets/jobs/" + modelExperiment.job.id) {
    modelExperiment.polls++;
    if (!modelExperiment.complete) return reply(200, { job: modelExperiment.job });
    const post = modelExperiment.posts.at(-1);
    const status = modelExperiment.status;
    const check = modelExperiment.check;
    modelExperiment.job = null;
    if (!check) {
      const target = post.action === "rollback" ? status.previous : post.body.value;
      Object.assign(status, { effective: target, selected: target, selected_state: "ok",
        previous: status.effective, updated_at: modelStamp });
    }
    return reply(200, { job: { ...publicJob(post, "done", check ? "verify_failed" : "saved_next_start", check),
      stored: !check } });
  }
  return fetchAccounts(path, options);
};
"""


CODEX_MODEL_FLOW = r"""
async function testCodexModel() {
  const item = name => byId("codex-model-" + name);
  const text = name => item(name).textContent;
  async function refresh() {
    byId("batch-view-link").click();
    await until(() => byId("secrets-dashboard").hidden, "left Secrets view");
    byId("secrets-view-link").click();
    await until(() => !byId("secrets-dashboard").hidden, "returned to Secrets view");
    await wait(60);
  }
  const choose = value => {
    item("select").value = value;
    item("select").dispatchEvent(new Event("change", { bubbles: true }));
  };
  const submit = (password = sentinelPassword) => {
    item("password").value = password;
    item("submit").click();
  };
  const model = modelExperiment;
  model.enabled = true;
  experiment.configured = true;
  experiment.helper = true;
  await refresh();
  await until(() => item("current"), "model block missing");
  must(item("toggle").closest("#secret-card-codex-auth"), "model outside the Codex account card");
  must(item("form").hidden && text("current") === defaultModel && text("source") === "Mặc định cấu hình",
    "current model state");
  item("toggle").click();
  must(!item("form").hidden && item("submit").disabled && item("rollback").disabled &&
    item("select").options[0].textContent === defaultModel + " (mặc định)", "initial model options");
  must(getComputedStyle(item("form").closest("section")).position !== "fixed", "model editor must be inline");
  choose(otherModel);
  must(!item("submit").disabled && !item("password").value, "choose model state");
  item("submit").click();
  must(!model.posts.length, "model set without a password");
  submit("wrong");
  await until(() => text("result") === "Sai mật khẩu Admin.", "reauth response");
  model.appServerBusy = true;
  submit();
  await until(() => text("result") === "Bot đang xử lý ca Code Repro — thử lại sau ít phút. Chưa đổi model.",
    "active app server refusal copy");
  must(!item("form").hidden && item("progress").hidden && !item("password").value &&
    text("current") === defaultModel && !model.polls, "busy refusal kept the current model without starting a job");
  model.appServerBusy = false;
  submit();
  must(!item("progress").hidden && text("progress-text") === "Đang chạy thử model " + otherModel + "…" &&
    item("select").matches(":disabled") && item("toggle").disabled && !item("password").value, "busy model state");
  const post = model.posts.at(-1);
  must(post.path === "/api/secrets/codex-model" && post.csrf === "a".repeat(64) && post.id &&
    post.body.value === otherModel && post.body.confirm_password === sentinelPassword, "model set request");
  await until(() => model.polls > 0, "model job was not polled");
  model.complete = true;
  model.check = "model_refused";
  await until(() => text("result") === "Tài khoản không dùng được model này. Đã giữ model cũ.", "model refusal");
  must(text("current") === defaultModel && !item("form").hidden && item("progress").hidden &&
    !item("password").value && document.activeElement === item("password"), "failed write state");
  must(!document.body.innerText.includes(sentinelPassword), "password in visible text");

  for (const [check, message] of Object.entries({
    auth: "OpenAI không xác thực được tài khoản.", network: "Không kết nối được với OpenAI.",
    timeout: "Chạy thử model quá thời gian.", rate_limited: "OpenAI đang giới hạn yêu cầu.",
    invalid_reply: "Kết quả chạy thử không hợp lệ."
  })) {
    model.check = check;
    submit();
    await until(() => text("result") === message + " Đã giữ model cũ.", check + " feedback");
  }
  model.check = null;
  submit();
  await until(() => text("result") === "Đã đổi sang " + otherModel + ". Áp dụng từ ca kế tiếp.", "saved model");
  must(item("form").hidden && text("current") === otherModel && text("previous") === defaultModel &&
    text("source") === "Chọn trên Admin" && text("updated") !== "—", "saved model metadata");

  item("toggle").click();
  const beforeRollback = model.posts.length;
  item("rollback").click();
  must(!item("confirm").hidden && text("confirm-text") === "Quay về model trước (" + defaultModel + ")?" &&
    model.posts.length === beforeRollback, "rollback confirmation state");
  item("cancel-rollback").click();
  must(item("confirm").hidden && model.posts.length === beforeRollback, "rollback cancel");
  item("rollback").click();
  item("confirm-rollback").click();
  must(model.posts.length === beforeRollback, "rollback without re-entry");
  item("password").value = sentinelPassword;
  item("confirm-rollback").click();
  const rollback = model.posts.at(-1);
  must(rollback.path === "/api/secrets/codex-model/rollback" && rollback.body.prev_ref === previousModelRef &&
    !Object.hasOwn(rollback.body, "value") && !item("password").value, "rollback request");
  await until(() => text("current") === defaultModel && item("form").hidden, "rollback completed");

  Object.assign(model.status, { selected_state: "not_allowed", selected: "retired-model", previous: "retired-model" });
  await refresh();
  must(!item("warning").hidden && text("warning").includes("đang dùng mặc định " + defaultModel), "allowlist fallback");
  item("toggle").click();
  must(item("rollback").disabled && !item("submit").disabled, "default reset offered instead of invalid rollback");
  submit();
  await until(() => item("form").hidden && item("warning").hidden, "multi-model default reset");
  must(model.posts.at(-1).action === "set" && model.posts.at(-1).body.value === defaultModel, "reset via audited set");

  Object.assign(model.status, { allowed: [defaultModel], selected_state: "not_allowed", selected: "retired-model" });
  await refresh();
  must(!item("toggle").hidden && item("form").hidden && !item("warning").hidden, "one-model stale state");
  item("toggle").click();
  must(!item("form").hidden && !item("submit").disabled && item("select").value === defaultModel,
    "one-model default reset offered");
  submit();
  await until(() => item("toggle").hidden && item("select").matches(":disabled") && item("warning").hidden,
    "one-model default reset");
  must(model.posts.at(-1).action === "set" && model.posts.at(-1).body.value === defaultModel, "one-model reset request");

  for (const state of ["bad_format", "unreadable"]) {
    for (const allowed of [[defaultModel, otherModel], [defaultModel]]) {
      const label = state + "/" + allowed.length + " models";
      Object.assign(model.status, { allowed, effective: defaultModel, selected_state: state, selected: null,
        previous: null, updated_at: null });
      await refresh();
      must(!item("warning").hidden && text("warning") ===
        "Lựa chọn model đã lưu bị lỗi — đang dùng mặc định " + defaultModel + ".", label + " warning");
      must(!item("toggle").hidden, label + " reset entry point");
      item("toggle").click();
      must(!item("form").hidden && !item("submit").disabled && item("select").value === defaultModel,
        label + " reset offered although the default is already in use");
      const before = model.posts.length;
      submit();
      await until(() => item("warning").hidden && (allowed.length === 1 ? item("toggle").hidden : item("form").hidden),
        label + " reset");
      must(model.posts.length === before + 1 && model.posts.at(-1).action === "set" &&
        model.posts.at(-1).body.value === defaultModel, label + " reset via audited set");
    }
  }
  Object.assign(model.status, { allowed: [defaultModel], selected_state: "none", previous: null });
  await refresh();
  must(item("toggle").hidden && !item("form").hidden && item("select").matches(":disabled") &&
    text("note") === "Chỉ có 1 model trong cấu hình", "one-model state");
  Object.assign(model.status, { transport: "router", allowed: [defaultModel, otherModel] });
  await refresh();
  must(item("toggle").hidden && item("form").hidden && text("note") ===
    "Bot đang dùng router; model App Server chỉ áp dụng khi bật App Server", "router state");
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "horizontal overflow");
}
"""


# Code Repro round in "Thinking & công cụ": step 0 is the host's own read (link=listener), then model and tool steps.
CODE_REPRO_HTTP = r"""
const base = 1796644800;
const stamp = base + 40;
const summary = (id, phase, state) => ({
  run_id: id, latest_run_id: id, created_at: base, updated_at: stamp, phase, mode: "live", chat_id: -100123,
  chat_label: "Nexora Support", provider: "codex", model: "gpt-6.1-sol", model_calls: 2, latency_ms: 21500,
  final_state: state, decision_rule: null, template: null, ticket_ref: "", error_class: null, fallback_reason: null,
  attempt_no: 1, message_count: 1, image_count: 0, tool_calls: 3, ticket_url: null, in_progress: false,
  round_count: 1, decided_by: phase === "code_repro" ? "Code" : "Trợ lý"
});
const detailFor = (id, phase, state, steps) => ({
  run: { ...summary(id, phase, state), tokens_in: 30894, tokens_out: 410, reasoning_tokens: null, cache_hit_tokens: null,
    finish_reason: "stop", retry_at: null, circuit_state: null, batch_fingerprint: null, topic_id: null,
    id_space: "topic_ref", message_refs: [3], proposal: null, outcomes: null },
  inputs: [], steps
});
const modelStep = (seq, at, extra) => ({ kind: "model", seq, started_at: at, link: "router", model: "gpt-6.1-sol",
  latency_ms: 6600, timeout_s: 55, finish_reason: "tool_calls", prompt_tokens: 30894, completion_tokens: 210,
  reasoning_tokens: null, reasoning_text: null, content_text: null, error_class: null, schema_error_kind: null,
  tool_calls: [], ...extra });
const toolStep = (seq, at, tool, args, error, result) => ({ kind: "tool", seq, started_at: at, tool, args,
  result, result_bytes: 212, latency_ms: 40, error });
const repro = detailFor(7, "code_repro", "CODE_REPRO", [
  modelStep(0, base + 1, { link: "listener", model: "Bước 1 · Listener", latency_ms: 800, timeout_s: null,
    finish_reason: null, prompt_tokens: null, completion_tokens: null,
    tool_calls: [{ id: "seed-1", name: "find_modules", arguments: '{"platform":"both","query_chars":13}' }] }),
  toolStep(1, base + 2, "find_modules", { query_chars: 13, platform: "both" }, null,
    { phase: "listener", modules: ["fe_webapp/pos-gift-card"] }),
  modelStep(1, base + 3, { tool_calls: [
    { id: "call_1", name: "list_dir", arguments: '{"cursor":null,"path":"src/pages","target":"fe_webapp"}' },
    { id: "call_2", name: "search_code",
      arguments: '{"query":"Gift card balance [email đã ẩn] [số đã ẩn]","query_chars":45,"target":"be"}' }
  ] }),
  toolStep(2, base + 10, "list_dir", { target: "fe_webapp", path: "src/pages", cursor: null }, "bad_args:null_value",
    { phase: "model", error: "bad_args", detail: "null_value", hint: "Bỏ tham số cursor nếu không dùng." }),
  modelStep(2, base + 11, { finish_reason: "stop", prompt_tokens: 31100, completion_tokens: 200,
    content_text: "{\"outcome\":\"need_info\"}" })
]);
const other = detailFor(8, "assistant_decide", "READY", [modelStep(1, base + 3, {})]);

class FakeSource {
  static CLOSED = 2;
  constructor() { this.readyState = 1; }
  addEventListener() {}
  close() { this.readyState = 2; }
}
window.EventSource = FakeSource;
window.fetch = async path => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path.startsWith("/api/runs?")) return reply(200, { runs: [summary(8, "assistant_decide", "READY"),
    summary(7, "code_repro", "CODE_REPRO")], next_before: null });
  if (path === "/api/runs/7") return reply(200, repro);
  if (path === "/api/runs/8") return reply(200, other);
  return reply(503, { error: "unavailable" });
};
"""

CODE_REPRO_FLOW = r"""
function must(ok, why) { if (!ok) throw new Error(why); }
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(expect, why) {
  for (let index = 0; index < 150; index++) {
    if (expect()) return;
    await wait(30);
  }
  throw new Error(why);
}
const steps = () => [...document.querySelectorAll("#run-steps .step")];
const text = node => node.textContent.replace(/\s+/g, " ").trim();

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => steps().length === 5, "steps not rendered: " + steps().length);
  const [seed, seedTool, ask, bad, last] = steps();
  must(seed.classList.contains("think") && text(seed.querySelector(".kind")) === "Listener", "step 0 not labelled Listener");
  must(text(seed).split("Bước 1").length === 2 && text(seed).includes("0,8 s"), "listener metadata");
  must(!/token|giới hạn|suy luận/.test(text(seed.querySelector(".sub"))), "listener step shows token or time limit");
  const seedRequest = [...seed.querySelectorAll("details")].find(node => text(node.firstChild) === "Yêu cầu gọi công cụ");
  must(seedRequest, "listener calls hidden");
  const seedArgs = JSON.parse(JSON.parse(seedRequest.querySelector("pre").textContent)[0].arguments);
  must(seedArgs.query_chars === 13 && !("query" in seedArgs), "module lookup should only show query length");
  must(seedTool.classList.contains("tool") && text(seedTool.querySelector(".lbl")) === "find_modules", "listener tool step");
  must(text(ask.querySelector(".kind")) === "Thinking" && text(ask.querySelector(".lbl")) === "Lần gọi 1", "model step label");
  must(text(ask.querySelector(".sub")).includes("30.894 → 210 token") && text(ask.querySelector(".sub")).includes("giới hạn 55 s"),
    "model step lost token or limit");
  const request = [...ask.querySelectorAll("details")].find(node => text(node.firstChild) === "Yêu cầu gọi công cụ");
  must(request, "tool request missing");
  request.querySelector("summary").click();
  const requestText = request.querySelector("pre").textContent;
  const [listCall, searchCall] = JSON.parse(requestText);
  must(listCall.name === "list_dir" && JSON.parse(listCall.arguments).cursor === null, "list_dir request");
  must(request.open && searchCall.name === "search_code" &&
    requestText.includes("Gift card balance [email đã ẩn] [số đã ẩn]") &&
    JSON.parse(searchCall.arguments).query_chars === 45, "scrubbed search query missing");
  must(text(bad.querySelector(".lbl")) === "list_dir" && text(bad.querySelector(".sub")).includes("bad_args:null_value"),
    "tool error code:detail missing");
  must(bad.querySelector("pre").textContent.includes('"path": "src/pages"'), "tool args missing");
  must(text(last.querySelector(".lbl")) === "Lần gọi 2", "last model label");

  must(text(document.querySelector("#run-badge .badge")) === "CODE_REPRO"
    && document.querySelector("#run-badge .badge").classList.contains("CHAT"), "badge");
  must(text(document.querySelector("#run-decision")).includes("Tái hiện trên code (chỉ đọc)"), "action label");
  const heading = document.querySelector("#run-decision").closest("article").querySelector("h3");
  must(text(heading) === "4Kết luận Code Repro", "decision heading: " + text(heading));
  const proposal = text(document.querySelector("#run-proposal"));
  must(proposal.includes("Lần gọi cuối 2") && !proposal.includes("Lần gọi cuối 0"), "proposal context: " + proposal);
  must(proposal.includes("Đầu ra thô của lần gọi 2"), "final output not offered: " + proposal);
  must(document.documentElement.scrollWidth <= viewport, "horizontal overflow at " + viewport);

  location.hash = "#run-8";
  await until(() => text(document.querySelector("#run-title")).includes("8") && steps().length === 1, "legacy run not shown");
  const legacy = document.querySelector("#run-decision").closest("article").querySelector("h3");
  must(text(legacy) === "4Code quyết định", "other phases lost their heading: " + text(legacy));
  must(text(steps()[0].querySelector(".kind")) === "Thinking", "non-listener step relabelled");
  location.hash = "#run-7";
  await until(() => steps().length === 5, "back to code repro run");
  document.title = "CODE_REPRO_UI_PASS";
})().catch(error => { document.title = "CODE_REPRO_UI_FAIL " + error.message; });
"""



if __name__ == "__main__":
    unittest.main()
