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


# The dialog's own password field plus one input and one textarea, built the way app.js builds them.
DELIVERY_FIELD_FLOW = r"""
(() => {
  const dialog = document.getElementById("delivery-confirm");
  for (const tag of ["input", "textarea"]) {
    const node = document.createElement(tag);
    node.className = "field";
    document.getElementById("delivery-confirm-body").append(node);
  }
  dialog.showModal();
  const rgb = c => c.match(/[\d.]+/g).slice(0, 3).map(v => c.startsWith("color(") ? v * 255 : +v);
  const lum = c => rgb(c).map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const behind = lum(getComputedStyle(dialog).backgroundColor);
  const fields = [...dialog.querySelectorAll("input, textarea")].filter(node => node.getClientRects().length);
  const edges = fields.map(node => {
    const edge = lum(getComputedStyle(node).borderTopColor);
    return (Math.max(edge, behind) + 0.05) / (Math.min(edge, behind) + 0.05);
  });
  document.title = fields.length === 3 && edges.every(value => value >= 3)
    ? "DELIVERY_FIELD_PASS" : "DELIVERY_FIELD_FAIL " + edges.map(value => value.toFixed(2)).join(",");
})();
"""


# What the GĐ2 Agent wrote on a real ticket, plus markup that must stay text.
RESULT_FLOW = r"""
(() => {
  const text = "- **Trang:** `/san-pham/micro-bac` và 11 trang. Đích là `/ky-thuat#huong-dan`.\n"
    + "- **Kết luận ngắn:** Đổi thành **SẢN PHẨM CỦA CHÚNG TÔI**, giữ <img src=x onerror=alert(1)>.\nDòng thường";
  const box = resultSummary(text);
  document.body.replaceChildren(box, ...richLines(["Sửa `a.tsx`", "Chạy **build**"], true));
  const all = selector => [...document.querySelectorAll(selector)].map(node => node.textContent).join("|");
  const ok = all(".gd2-result dt") === "Kết luận|Trang" && all(".gd2-result strong") === "SẢN PHẨM CỦA CHÚNG TÔI"
    && all(".gd2-result code") === "/san-pham/micro-bac|/ky-thuat#huong-dan" && all("ol.rich-list > li") === "Sửa a.tsx|Chạy build"
    && !document.querySelector("img") && all("dd").includes("<img src=x") && !/[*`]/.test(box.textContent)
    && box.lastChild.textContent === "Dòng thường" && document.documentElement.scrollWidth <= innerWidth;
  document.title = ok ? "RESULT_PASS" : "RESULT_FAIL " + box.textContent;
})();
"""


# One ticket on which GĐ2 asks the Owner. Everything the page reads is made up here.
ANSWER_HTTP = r"""
const sent = [];
const rev = "a".repeat(64);
const report = { number: 47, state: "gd2-unclear", title: "Chốt hình trưng bày", seen: 1798094000, native: true, progress: [], gd2_state: "published",
  revision: rev, actions: [], answerable: true, csrf_token: "b".repeat(64), main: "c".repeat(40), gd2_sha: "c".repeat(40), tools: [], attempts: 1,
  plan: { summary: "Cần chốt mẫu trước khi Design gửi 27 ảnh.", findings: [], proposed: ["Giữ khung 4:3."], checks: ["Đủ 27 mã."],
    questions: ["Duyệt mẫu hiện tại cho cả 27 sản phẩm?", "Ảnh tách nền hay ảnh ghép sẵn?"], options: ["Duyệt mẫu cho cả 27 sản phẩm"], ui: false, screen: "" } };
const ticket = { number: 47, state: "tracking", title: report.title, paused: false, reason: null, revision: 1, step: 2, updated_at: "2026-12-24T06:58:23Z",
  actions: ["stop_ticket"], blocked: [], pr: [], ops: [], fixes: [], last_command: null,
  agent: null, alerts: [], auto: { merge: false, send: true }, content_changed: false, draft: null, history: [], linked_tickets: [], live: null, permitted: false,
  proofs: {}, receipt: null, release: null, report: { changed: [], main: null, patch_sha: null, revision: rev, state: "gd2-unclear" },
  source: { chat_id: -1, message_id: 121, text: "Chốt hình", topic_id: null, code: null, source_sha: null }, patch: null };
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path === "/api/agent-reports") return reply(200, { configured: true, items: [report] });
  if (path === "/api/agent-reports/47") return reply(200, report);
  if (path === "/api/agent-reports/47/progress") return reply(200, { number: 47, state: report.state, gd3: null, gd2: { status: "queued", stage: "codex", intent: "task",
    provider: "codex", model: "m", last_action: "quota", last_detail: "Hết hạn mức Codex, dùng lại được từ 21:05 ngày 24/12.", verdict: "", result_summary: "", error: "",
    started_at: 1798094000, updated_at: 1798094100, finished_at: 1798094100, turn: 0, tool_calls_count: 0, thinking_count: 0, evidence_count: 0,
    usage: { tokens_in: 0, tokens_out: 0 }, trace_steps: [] } });
  if (path === "/api/agent-reports/47/decision") {
    sent.push(JSON.parse(options.body));
    if (sent.length === 1) return reply(401, { error: "reauth_failed" });
    Object.assign(report, { state: "refreshing", decided_at: 1798095000 });
    for (const key of ["actions", "answerable", "csrf_token", "revision"]) delete report[key];
    return reply(202, { accepted: true });
  }
  if (path === "/api/delivery") return reply(200, { configured: true, stale: false, csrf_token: "b".repeat(64), overview: { schema: 1, actions: [], alerts: [],
    capabilities: {}, gates: {}, policy: { enabled: true, stopped: false, auto_merge: false, auto_send: true, ops_alert: false, revision: 1 }, revocable: {},
    heartbeat_at: 1798095000, tickets: [ticket] } });
  if (path === "/api/delivery/tickets/47") return reply(200, ticket);
  return reply(404, {});
};
"""
# GĐ2 gave up, waits for quota or found nothing to change: the next step still says what the Owner can do.
ASK_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const byText = text => [...document.querySelectorAll("button")].find(b => b.textContent === text && b.getClientRects().length);
  try {
    if (MODE === "idle") Object.assign(report, { idle: true });
    else { Object.assign(report, { state: "waiting-gd2", gd2_state: MODE }); delete report.plan; }
    if (MODE === "quota") { Object.assign(report, { answerable: false, progress: ["gd2"] }); delete report.csrf_token; }
    location.hash = "#agent-reports"; dispatchEvent(new HashChangeEvent("hashchange"));
    (await until(() => byText("Xử lý ticket"), "area")).click();
    if (MODE === "quota") {
      const card = await until(() => document.querySelector(".delivery-next"), "card"), list = document.getElementById("agent-list");
      if (card.dataset.who !== "sys" || card.querySelector("h3").textContent !== "Chờ hạn mức" || !card.textContent.includes("bạn chưa cần làm gì")
        || !card.textContent.includes("Dừng ticket này") || !list.textContent.includes("Chờ hạn mức")) throw new Error(card.textContent);
      const panel = await until(() => document.querySelector(".gd2-panel .gd2-feedback-banner"), "banner");
      if (panel.dataset.tone !== "warn" || panel.textContent !== "Lý do chờHết hạn mức Codex, dùng lại được từ 21:05 ngày 24/12.") throw new Error(panel.textContent);
      if (document.querySelector(".gd2-pill").textContent !== "GĐ2 · Đang chờ" || byText("Trả lời GĐ2")) throw new Error("pill");
      document.title = "ASK_PASS";
      return;
    }
    await until(() => byText("Trả lời GĐ2"), "jump");
    const next = document.querySelector(".delivery-next"), title = MODE === "idle" ? "Chưa cần sửa mã" : "GĐ2 đã dừng";
    if (next.querySelector("h3").textContent !== title || !next.textContent.includes("Dừng ticket này")) throw new Error(next.textContent);
    if (next.dataset.who !== "me" || !document.getElementById("agent-list").textContent.includes(title)) throw new Error("list");
    if (MODE !== "idle" && !byText("Phân tích lại theo các chỉ dẫn trước của tôi.")) throw new Error("retry");
    document.title = "ASK_PASS";
  } catch (error) { document.title = "ASK_FAIL " + error.message; }
})();
"""
# What the Owner sees and does in a model picker. Every flow that contains PICKER gets this.
PICKER = r"""
  const $ = id => document.getElementById(id), rows = id => [...$(id + "-list").querySelectorAll("[role=option]")];
  const read = node => [...node.querySelectorAll("strong, small, .model-name")].map(part => part.textContent).join(" | "), shown = id => read($(id));
  const all = id => { $(id).click(); $(id + "-pop").querySelector(".model-vendor").click(); };
  const shut = id => [...$(id + "-pop").querySelectorAll("button")].at(-1).click();
  const offered = id => { all(id); fits(id); const text = rows(id).map(read).join(" / "); shut(id); return text; };
  const pick = (id, name) => { all(id); rows(id).find(row => row.querySelector(".model-name").textContent === name).click(); };
  const slide = (id, step) => { const input = $(id + "-effort"); input.value = step; input.dispatchEvent(new Event("input", { bubbles: true })); };
  const fits = id => {
    for (const move of document.getAnimations()) try { move.finish(); } catch { /* one that never ends */ }
    const box = $(id + "-pop").getBoundingClientRect(), top = document.elementFromPoint(box.left + box.width / 2, box.bottom - 12);
    expect(document.documentElement.scrollWidth <= innerWidth && box.left >= 0 && box.right <= innerWidth, id + " width " + box.right);
    expect($(id + "-pop").contains(top), id + " is covered by " + (top?.className || top?.tagName));
    const small = [...$(id + "-pop").querySelectorAll("button, input, [role=option]")].filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 43.5);
    expect(!small.length, id + " touch target " + small.map(n => n.className));
  };
"""
# The models of Microbig: Codex without a prefix, every other vendor by name. The server gets the ids unchanged.
MODELS_HTTP = r"""
const sent = [];
const one = (model, effort) => ({ model, effort });
const state = { configured: true, options: { "gpt-6.3-astra": ["low", "high"], "claude:claude-opus-5-6": ["low", "high"] }, catalog: "c".repeat(64), revision: "r".repeat(64),
  selected: { analysis: one("gpt-6.3-astra", "high"), execution: one("qwen:qwen4-coder", "medium") }, previous: null, check: null, csrf_token: "b".repeat(64) };
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path !== "/api/agent-reports/models") return reply(404, {});
  if (options.method !== "POST") return reply(200, state);
  sent.push(JSON.parse(options.body));
  Object.assign(state, { previous: state.selected, selected: sent[0].selected, revision: "s".repeat(64),
    check: { state: "failed", selected: sent[0].selected, at: 1798095000, problem: "login", model: "claude:claude-opus-5-6" } });
  return reply(202, { accepted: true });
};
"""
MODELS_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  try {
    await until(() => shown("mb-analysis") === "gpt-6.3-astra | Codex · high", "models");
    expect(shown("mb-execution") === "qwen4-coder (không khả dụng) | Qwen · medium", shown("mb-execution"));
    expect(offered("mb-analysis") === "gpt-6.3-astra | Codex / claude-opus-5-6 | Claude", offered("mb-analysis"));
    expect(offered("mb-execution") === "qwen4-coder (không khả dụng) | Qwen / gpt-6.3-astra | Codex / claude-opus-5-6 | Claude", offered("mb-execution"));
    expect($("mb-execution-current").textContent === "Qwen · qwen4-coder · medium", "current");
    $("mb-execution").click();
    expect([...$("mb-execution-pop").querySelectorAll(".model-vendor")].map(b => b.title || b.textContent).join() === "Tất cả,Qwen,Codex,Claude", "one button per vendor");
    rows("mb-execution")[0].click();
    expect(shown("mb-execution").startsWith("qwen4-coder") && $("mb-save").disabled, "a model that is gone cannot be chosen");
    const search = $("mb-execution-pop").querySelector("input");
    const key = (node, name) => node.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }));
    search.value = "OPUS cláude"; search.dispatchEvent(new Event("input", { bubbles: true }));
    expect(rows("mb-execution").map(read).join() === "claude-opus-5-6 | Claude", "search goes through every vendor");
    fits("mb-execution"); key(search, "Enter");
    expect(shown("mb-execution") === "claude-opus-5-6 | Claude · low" && !$("mb-execution-pop").hidden, shown("mb-execution"));
    key(search, "Escape");
    expect($("mb-execution-pop").hidden && document.activeElement === $("mb-execution"), "closed with the keyboard");
    pick("mb-analysis", "claude-opus-5-6");
    expect($("mb-analysis-pop").querySelector("output").textContent === "high", "the effort stays when the new model has it");
    document.body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    expect($("mb-analysis-pop").hidden, "closed by a press elsewhere");
    $("mb-password").value = "x"; $("mb-save").click();
    await until(() => $("mb-analysis-current").textContent === "Claude · claude-opus-5-6 · high", "saved");
    const told = $("mb-check-result").textContent;
    expect(told === "Kiểm tra chưa thành công: Claude · claude-opus-5-6 đăng nhập hoặc khóa không được nhận, hãy kết nối lại.", told);
    expect(sent.length === 1 && JSON.stringify(sent[0].selected) === JSON.stringify({ analysis: one("claude:claude-opus-5-6", "high"), execution: one("claude:claude-opus-5-6", "low") }), "ids");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "MODELS_PASS";
  } catch (error) { document.title = "MODELS_FAIL " + error.message; }
})();
"""
# Codex ran out of quota: the Owner may name any connected provider, for messages and for pictures on their own.
LIMITS_HTTP = r"""
sessionStorage.clear();
const lmName = "assistant-limits", lmFlash = { connection: "deepseek", model: "deepseek-flash", effort: null };
wfStates[lmName] = { pair: { primary: lmFlash, fallback: null }, ref: "3".repeat(64), staged: false,
  allowed: { primary: ["deepseek", "vendor"], fallback: PICTURES ? ["deepseek", "vendor"] : [] } };
wfHoldCheck = false;
const lmModels = { configured: true, catalog: "c".repeat(64), revision: "r".repeat(64), previous: null, check: null, csrf_token: "b".repeat(64),
  options: { "gpt-6.3-astra": ["low", "high"], "antigravity:gemini-4-neon": ["low", "medium", "high"], "claude:claude-opus-5-6": ["low", "high"] },
  selected: { analysis: { model: "gpt-6.3-astra", effort: "high" }, execution: { model: "gpt-6.3-astra", effort: "high" } } };
const lmFetch = window.fetch;
window.fetch = async (path, options = {}) => path === "/api/agent-reports/models" ? new Response(JSON.stringify(lmModels)) : lmFetch(path, options);
"""
LIMITS_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  const text = "assistant-limits-primary", picture = "assistant-limits-fallback", result = () => $(lmName + "-result").textContent;
  const used = () => [...$("secret-card-" + lmName).querySelectorAll(".secret-details dd")].map(n => n.textContent).join(" / ");
  const told = () => JSON.parse(wfPosts.at(-1).body.value);
  try {
    await until(() => $(text) && !$(text).disabled && shown(text) === "DeepSeek Flash | DeepSeek · khóa của bot", "card");
    await until(() => $("mb-analysis") && shown("mb-analysis").startsWith("gpt"), "models");
    if (!PICTURES) {
      expect($(picture).disabled && shown(picture) === "Chờ App Server" && used() === "DeepSeek Flash / Chờ · cấu hình chưa cho phép", used());
      $(picture).click(); expect($(picture + "-pop").hidden, "stays closed");
      document.title = "LIMITS_PASS"; return;
    }
    expect(used() === "DeepSeek Flash / Chờ App Server", used());
    expect(offered(text) === "Chờ App Server / DeepSeek Flash | DeepSeek · khóa của bot / gemini-4-neon | Antigravity / claude-opus-5-6 | Claude", offered(text));
    expect(offered(picture).startsWith("Chờ App Server / DeepSeek Flash Vision | DeepSeek"), offered(picture));
    pick(picture, "gemini-4-neon"); expect(shown(picture) === "gemini-4-neon | Antigravity · medium", shown(picture));
    slide(picture, 2); expect(shown(picture) === "gemini-4-neon | Antigravity · high", shown(picture)); shut(picture);
    expect(document.activeElement === $(picture), "focus returns");
    pick(text, "claude-opus-5-6"); shut(text);
    $(lmName + "-check").click();
    await until(() => result() === "Đã chạy thử thành công. Chưa lưu lựa chọn.", "checked");
    const chosen = { primary: { connection: "vendor", model: "claude:claude-opus-5-6", effort: "low" }, fallback: { connection: "vendor", model: "antigravity:gemini-4-neon", effort: "high" } };
    expect(JSON.stringify(told()) === JSON.stringify(chosen) && !("confirm_password" in wfPosts.at(-1).body), JSON.stringify(told()));
    expect(used() === "DeepSeek Flash / Chờ App Server", "a check saves nothing");
    wfFailure = "picture_not_seen"; $(lmName + "-check").click();
    await until(() => result().includes("không nhìn thấy ảnh mẫu"), "picture"); wfFailure = null;
    $(lmName + "-password").value = "x"; $(lmName + "-submit").click();
    await until(() => result() === "Đã lưu. Áp dụng từ lượt phân loại kế tiếp.", "saved");
    expect(used() === "Claude · claude-opus-5-6 · low / Antigravity · gemini-4-neon · high", used());
    pick(text, "Chờ App Server"); expect($(text + "-pop").hidden && shown(text) === "Chờ App Server", "waiting is a choice");
    $(lmName + "-password").value = "x"; $(lmName + "-submit").click();
    await until(() => told().primary === null, "one slot waits"); expect(JSON.stringify(told().fallback) === JSON.stringify(chosen.fallback), "the other slot stays");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "LIMITS_PASS";
  } catch (error) { document.title = "LIMITS_FAIL " + error.message; }
})();
"""
# Connecting a vendor the way Orca connects an account: open the link, paste the code, done. Any other provider: a key.
VENDORS_HTTP = r"""
const sent = [], link = "https://claude.ai/oauth/authorize?I" + "a".repeat(200);
const vendor = (name, label, ways, connected = false) => ({ name, label, ways, connected, models: connected ? 3 : 0, prefixes: ways.includes("key") ? ["sk-ant-oat", "sk-ant-api"] : [], hint: null });
const state = { configured: true, csrf_token: "b".repeat(64), job: null, vendors: [vendor("antigravity", "Antigravity", ["link"]), vendor("claude", "Claude", ["link", "key"])],
  providers: [["openrouter", "OpenRouter"], ["xai", "SpaceXSI"], ...Array.from({ length: 30 }, (_, n) => ["hang-" + n, "Hãng " + n])] };
const job = (phase, fields) => Object.assign(state, { job: { id: "1", vendor: "claude", label: "Claude", turn: 0, account: null, phase, ...fields } });
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path !== "/api/agent-reports/vendors") return reply(404, {});
  if (options.method !== "POST") return reply(200, state);
  const body = JSON.parse(options.body);
  sent.push(body);
  if (body.confirm_password === "sai") return reply(401, { error: "reauth_failed" });
  if (body.action === "cancel") job("cancelled");
  else if (body.action === "answer") job("done", { turn: 1, account: "o***@example.com", message: "Đã kết nối Claude." });
  else if (body.action === "remove") job("failed", { id: "2", message: "Agent Microbig đang dùng model của Claude." });
  else if (body.way === "link") job("waiting", { url: link, code: null, seconds: 590 });
  else job("starting", { vendor: body.vendor, label: "SpaceXSI", percent: 43 });
  if (body.action === "answer") state.vendors = [state.vendors[0], vendor("claude", "Claude", ["link", "key"], true)];
  return reply(202, state);
};
"""
VENDORS_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), row = name => document.querySelector(`[data-vendor="${name}"]`), seen = id => $(id).getClientRects().length > 0;
  const press = (name, text) => [...row(name).querySelectorAll("button")].find(b => b.textContent === text).click();
  const narrow = what => expect(document.documentElement.scrollWidth <= innerWidth, what + " " + document.documentElement.scrollWidth);
  const confirm = password => { $("vendors-password").value = password; $("vendors-submit").click(); };
  try {
    await until(() => row("claude"), "rows"); narrow("rows");
    expect(!seen("vendors-tools") && $("vendors-count").textContent === "Chỉ có Codex", "nothing is open");
    press("claude", "Kết nối");
    expect(row("claude").contains($("vendors-form")) && !seen("vendors-key-field") && document.activeElement === $("vendors-password"), "in its own row");
    confirm("sai"); await until(() => $("vendors-message").textContent === "Mật khẩu Admin chưa đúng.", "password"); expect(seen("vendors-form"), "still open");
    confirm("x"); await until(() => seen("vendors-link"), "link"); narrow("link");
    expect(!seen("vendors-form") && $("vendors-open").href === link && $("vendors-url").textContent === link && $("vendors-open").rel === "noopener noreferrer", "link");
    expect($("vendors-progress").textContent === "Đang chờ bạn đăng nhập Claude. Còn 10 phút." && document.activeElement === $("vendors-open"), $("vendors-progress").textContent);
    expect([...document.querySelectorAll("#vendors-list button[data-operation], #vendors-add")].every(b => b.disabled) && !row("claude").querySelector("[data-operation]"), "one at a time");
    $("vendors-cancel").click(); await until(() => $("vendors-message").textContent === "Đã hủy. Chưa có gì thay đổi.", "cancelled"); expect(!$("vendors-open").href, "no old link");
    press("claude", "Kết nối"); confirm("x"); await until(() => seen("vendors-answer"), "again");
    $("vendors-code").value = "ma#1"; $("vendors-continue").click();
    await until(() => $("vendors-message").textContent === "Tài khoản o***@example.com. Đã kết nối Claude.", "done");
    expect(row("claude").contains($("vendors-message")) && row("claude").querySelector(".badge").textContent === "Đã kết nối · 3 model", "row"); narrow("done");
    press("claude", "Kết nối lại"); $("vendors-ways").querySelector("[value=key]").click();
    expect(seen("vendors-key-field") && $("vendors-key-hint").textContent === "Khóa bắt đầu bằng sk-ant-oat hoặc sk-ant-api.", "key"); narrow("key");
    $("vendors-close").click(); expect(!seen("vendors-tools") && document.activeElement.textContent === "Kết nối lại", "closed");
    press("claude", "Gỡ"); confirm("x"); await until(() => $("vendors-message").textContent === "Agent Microbig đang dùng model của Claude.", "refused at once");
    expect(seen("vendors-message") && !seen("vendors-form"), "the answer is not behind the form");
    const list = $("vendors-provider"), groups = [...list.querySelectorAll("optgroup")];
    expect($("vendors-add").disabled && groups.map(g => g.children.length).join() === "20,12" && list.options[2].text === "SpaceXSI (xai)", "providers");
    list.value = "xai"; list.dispatchEvent(new Event("change", { bubbles: true })); $("vendors-add").click();
    expect($("vendors-other").contains($("vendors-form")) && !seen("vendors-ways") && document.activeElement === $("vendors-key"), "a key is all");
    $("vendors-key").value = "khoa-bi-mat"; confirm("x"); await until(() => seen("vendors-job"), "job");
    expect($("vendors-progress").textContent === "Máy chủ đang tải chương trình của SpaceXSI… 43%" && !$("vendors-key").value && list.value === "xai", "download"); narrow("job");
    const told = sent.map(({ confirm_password, ...body }) => JSON.stringify(body));
    expect(told.join() === ['{"action":"connect","vendor":"claude","way":"link","key":""}', '{"action":"connect","vendor":"claude","way":"link","key":""}', '{"action":"cancel","job":"1"}',
      '{"action":"connect","vendor":"claude","way":"link","key":""}', '{"action":"answer","job":"1","turn":0,"text":"ma#1"}', '{"action":"remove","vendor":"claude"}', '{"action":"connect","vendor":"xai","way":"key","key":"khoa-bi-mat"}'].join(), told.join());
    document.title = "VENDORS_PASS";
  } catch (error) { document.title = "VENDORS_FAIL " + error.message; }
})();
"""
ANSWER_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const byText = text => [...document.querySelectorAll("button")].find(b => b.textContent === text && b.getClientRects().length);
  try {
    location.hash = "#agent-reports"; dispatchEvent(new HashChangeEvent("hashchange"));
    const open = innerWidth < 768 ? "Mở Xử lý ticket" : "Xử lý ticket";
    (await until(() => byText(open), "area")).click();
    if (innerWidth < 768) (await until(() => [...document.querySelectorAll("#agent-list button[data-issue]")].find(b => b.getClientRects().length), "list")).click();
    const jump = await until(() => byText("Trả lời GĐ2"), "jump");
    const answer = () => document.getElementById("agent-answer");
    jump.click();
    expect(document.activeElement === answer(), "focus");
    const box = answer().closest("section");
    expect(box.textContent.includes("Trả lời GĐ2 #47") && !byText("Duyệt và thực thi"), "title");
    expect(document.querySelectorAll("ul.rich-list > li").length === 2 && ![...document.querySelectorAll("h3")].some(h => h.textContent === "Tệp liên quan"), "questions");
    byText("Gửi cho GĐ2").click();
    expect(sent.length === 0 && box.textContent.includes("Hãy ghi câu trả lời"), "empty");
    const next = document.querySelector(".delivery-next");
    expect(next.textContent.includes("Trả lời GĐ2") && next.textContent.includes("Dừng ticket này") && !next.querySelector("details"), "next step");
    expect(box.querySelectorAll(".agent-picks button").length === 3, "ready answers");
    byText("Duyệt mẫu cho cả 27 sản phẩm").click(); byText("Duyệt mẫu cho cả 27 sản phẩm").click();
    expect(answer().value === "Duyệt mẫu cho cả 27 sản phẩm" && document.activeElement === answer(), "picked");
    document.getElementById("agent-confirm").value = "sai"; byText("Gửi cho GĐ2").click();
    await until(() => box.textContent.includes("Mật khẩu Admin không đúng"), "refused");
    expect(answer().value === "Duyệt mẫu cho cả 27 sản phẩm", "kept");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    if (new URLSearchParams(location.search).has("still")) { document.title = "STILL"; return; }
    document.getElementById("agent-confirm").value = "đúng"; byText("Gửi cho GĐ2").click();
    await until(() => !answer(), "closed");
    expect(sent[1].action === "answer" && sent[1].note === "Duyệt mẫu cho cả 27 sản phẩm" && sent[1].revision === "a".repeat(64), "body");
    document.title = "ANSWER_PASS";
  } catch (error) { document.title = "ANSWER_FAIL " + error.message; }
})();
"""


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
    def test_delivery_confirm_field_borders_reach_three_to_one_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, DELIVERY_FIELD_FLOW), "DELIVERY_FIELD_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_owner_answers_gd2_on_the_ticket_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP, ANSWER_FLOW), "ANSWER_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_stopped_waiting_or_idle_gd2_names_the_next_step_in_browser(self):
        for mode in ("idle", "failed", "quota"):
            with self.subTest(mode=mode):
                self.assertEqual(self.headless_title(1440, ANSWER_HTTP, f'const MODE = "{mode}";' + ASK_FLOW), "ASK_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_other_vendors_can_be_chosen_by_name_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MODELS_HTTP, MODELS_FLOW.replace("PICKER", PICKER)), "MODELS_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_fallback_offers_every_connected_provider_in_browser(self):
        for viewport, pictures in ((390, True), (1440, True), (1440, False)):
            with self.subTest(viewport=viewport, pictures=pictures):
                mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = " + str(pictures).lower() + ";"
                        + WORKFLOW_HTTP + LIMITS_HTTP)
                self.assertEqual(self.headless_title(viewport, mock, LIMITS_FLOW.replace("PICKER", PICKER)), "LIMITS_PASS")

    def test_provider_marks_are_drawn_from_the_page_itself(self):
        page = self.read("index.html")
        marks = re.search(r'<template id="vendor-icons">(.*?)</template>', page, re.S)[1]
        names = re.findall(r'<svg data-vendor="([a-z]+)"', marks)
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual({"openai", "claude", "antigravity", "deepseek", "openrouter"}, set(names))

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_vendor_is_connected_by_link_or_key_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, VENDORS_HTTP, VENDORS_FLOW), "VENDORS_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_agent_markdown_is_drawn_as_labelled_rows_in_browser(self):
        script = self.read("app.js")
        parts = [re.search(r"^  function " + name + r"\(.*?^  }$", script, re.S | re.M)[0]
                 for name in ("element", "appendInlineMarkdown", "richText", "richLines", "resultSummary")]
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, "\n".join(parts) + RESULT_FLOW), "RESULT_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_x3_secret_panel_real_dom_events_and_breakpoints(self):
        for viewport in (390, 900):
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
    def test_workflow_model_pair_check_and_save_in_browser(self):
        for viewport in (390, 1200):
            for legacy_job_found in (True, False):
                with self.subTest(viewport=viewport, legacy_job_found=legacy_job_found):
                    fixture = "const wfLegacyFound = " + str(legacy_job_found).lower() + ";"
                    mock = CODEX_HTTP + CODEX_MODEL_HTTP + fixture + WORKFLOW_HTTP
                    self.assertEqual(self.headless_title(viewport, mock, WORKFLOW_FLOW), "WORKFLOW_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_code_repro_steps_real_dom_at_phone_and_desktop(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODE_REPRO_HTTP, CODE_REPRO_FLOW, "run-7"),
                                 "CODE_REPRO_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_provider_is_shown_before_the_model_in_the_existing_block(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, PROVIDER_HTTP, PROVIDER_FLOW, "run-9"),
                                 "PROVIDER_UI_PASS")

    def test_provider_is_part_of_the_existing_metadata_line_and_adds_no_markup(self):
        script = self.read("app.js")
        self.assertIn('join(step.provider, step.model || "Chưa ghi tên model"', script)
        self.assertNotIn("innerHTML", script[script.index("function renderSteps"):script.index("function renderProposal")])

    def test_s4_codex_auth_panel_markup(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident, tag in {"secret-expiry-field": "div", "secret-verify-option": "label",
                           "secret-rollback": "button"}.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], tag)
        # Rollback is a plain button: it must never submit the paste form or carry a credential.
        self.assertEqual(ids["secret-rollback"][1].get("type"), "button")
        self.assertIn("hidden", ids["secret-rollback"][1])
        self.assertIn("Quay về bản trước", markup.text)
        # The paste field for auth.json is the existing masked input, not a textarea.
        self.assertEqual((ids["secret-value"][1].get("type"), ids["secret-value"][1].get("autocomplete")),
                         ("password", "off"))
        self.assertFalse(any(tag == "textarea" for tag, _ in markup.elements))
        css = self.read("app.css")
        self.assertIn(".action-btn.secret-primary {", css)
        self.assertNotRegex(css, r"(?m)^\.secret-primary \{")

    def test_v2_shell_resource_navigation_and_project_switcher_markup(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident, tag in {
            "app-sidebar": "aside",
            "sidebar-backdrop": "div",
            "sidebar-toggle": "button",
            "theme-toggle": "button",
            "login-theme-toggle": "button",
            "project-switcher": "div",
            "project-switcher-btn": "button",
            "project-switcher-pop": "div",
            "project-switcher-search": "input",
            "project-switcher-list": "div",
            "res-projects-link": "a",
            "res-accounts-link": "a",
            "res-models-link": "a",
            "res-keys-link": "a",
            "res-history-link": "a",
            "costs-view-link": "a",
            "costs-dashboard": "main",
            "secrets-refresh-btn": "button",
        }.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], tag)
        self.assertEqual(ids["res-projects-link"][1].get("href"), "#secrets/projects")
        self.assertEqual(ids["res-accounts-link"][1].get("href"), "#secrets/accounts")
        self.assertEqual(ids["res-models-link"][1].get("href"), "#secrets/models")
        self.assertEqual(ids["res-keys-link"][1].get("href"), "#secrets/keys")
        self.assertEqual(ids["res-history-link"][1].get("href"), "#secrets/history")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_v2_theme_resource_tabs_and_responsive_shell_in_browser(self):
        for viewport in (390, 780, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, V2_SHELL_FLOW, "secrets"), "V2_SHELL_PASS")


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
  must(getComputedStyle(panel).position === "static" && panel.parentElement.id === "secret-card-gh-token",
    "key editor should open inside its card");
  must(byId("secret-value").getBoundingClientRect().height >= 44, "key target too small");
  must(byId("secret-restart-option").hidden && !byId("secret-restart").checked, "stopped bot offered restart");
  must(byId("secret-bot-warning").innerText.includes("sau khi có GO"), "missing stopped bot instructions");
  must(byId("secret-verify").checked && document.activeElement === byId("secret-value"), "default verify or focus");
  byId("secret-value").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  must(panel.hidden && document.activeElement?.dataset.secretAction === "set", "Escape did not restore focus");
  clickAction("set");
  await until(() => !panel.hidden, "reopen editor");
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
  must(getComputedStyle(byId("secret-history-table")).display === (viewport < 768 ? "block" : "table"),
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
  must(getComputedStyle(panel).position === "static" && panel.parentElement === card, "account editor should be inline");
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
  must(card.querySelector("#secret-codex-account").hidden, "empty account should not show the account rows");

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
  const account = () => [...byId("secret-codex-account").children].map(node => node.textContent);
  await until(() => account().includes("a***@example.com"), "account rows not refreshed");
  must(account().slice(0, 5).join("|") === "Tài khoản|a***@example.com|Gói|Plus|Verify lúc"
    && /\d\d\/\d\d\/2026 \d\d:\d\d/.test(account()[5]) && account().slice(6).join("|") === "Bản trước|Có",
    "account metadata rows");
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
  must(account().at(-1) === "Có", "previous marker");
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
  must(account().at(-1) === "Chưa có", "account row after no_previous");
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
  must(!byId("secret-expiry-field").hidden && !byId("secret-verify-option").hidden && byId("secret-rollback").hidden,
    "key-only layout not restored");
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
    effective: defaultModel, selected: null, selected_state: "none", previous: null, updated_at: null,
    efforts: ["low", "medium", "high"], default_effort: "low", effective_effort: "low",
    selected_effort: null, previous_effort: null } };
const fetchAccounts = window.fetch;
const originalModelTimeout = window.setTimeout.bind(window);
let refreshModelStatus;
window.setTimeout = (callback, delay, ...args) => {
  if (delay === 60000 && callback.name === "refreshSecrets") refreshModelStatus = callback;
  return originalModelTimeout(callback, delay, ...args);
};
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
  if (["/api/secrets/codex-model", "/api/secrets/codex-model/rollback", "/api/secrets/codex-model/check"].includes(path)) {
    const action = path.split("/")[4] || "set";
    const body = JSON.parse(options.body);
    const post = { id: options.headers["Idempotency-Key"], csrf: options.headers["X-CSRF-Token"],
      name: "codex-model", action, path, body };
    modelExperiment.posts.push(post);
    if (action !== "check" && body.confirm_password !== sentinelPassword) return reply(401, { error: "reauth_failed" });
    if (modelExperiment.locked) return reply(429, { error: "locked", retry_after: 60 });
    if (modelExperiment.lost) throw new Error("lost request");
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
    const checking = post.action === "check";
    if (!check && !checking) {
      const [selection, fallback] = post.action === "rollback"
        ? [[status.previous, status.previous_effort].filter(Boolean).join(" "),
          [status.previous_fallback_model, status.previous_fallback_effort].filter(Boolean).join(" ")]
        : post.body.value.replace(/^custom\//, "").split(" | ");
      const [target, effort] = selection.split(" ");
      if (Object.hasOwn(status, "fallback_model")) {
        const [backup, backupEffort] = (fallback || "").split(" ");
        status.previous_fallback_model = status.fallback_model;
        status.previous_fallback_effort = status.fallback_effort;
        status.fallback_model = !backup || backup === "~" ? null : backup;
        status.fallback_effort = backupEffort || null;
      }
      Object.assign(status, { effective: target, selected: target, selected_state: "ok", selected_effort: effort || null,
        effective_effort: effort || status.default_effort, previous_effort: status.selected_effort,
        previous: status.effective, previous_custom: status.selected_custom === true,
        selected_custom: post.action === "rollback" ? status.previous_custom === true
          : post.body.value.startsWith("custom/"), updated_at: modelStamp });
    }
    const code = check ? "verify_failed" : checking ? "model_verified" : "saved_next_start";
    return reply(200, { job: { ...publicJob(post, "done", code, check || "verified"),
      stored: !check && !checking } });
  }
  if (path.startsWith("/api/secrets/jobs/")) return reply(404, { error: "job_not_found" });
  return fetchAccounts(path, options);
};
"""


WORKFLOW_HTTP = r"""
modelExperiment.enabled = true;
experiment.configured = true;
experiment.helper = true;
const wfAssistant = "assistant-models", wfRepro = "code-repro-models";
const wfInitial = { connection: "app_server", model: "gpt-fixture", effort: null };
const wfConnections = { app_server: { models: ["gpt-fixture"], efforts: ["low", "medium", "high"] },
  deepseek: { models: ["deepseek-fixture"], efforts: [] }, router: { models: ["cx/catalog"], efforts: [] } };
const wfStates = Object.fromEntries([wfAssistant, wfRepro].map(name => [name, {
  pair: { primary: wfInitial, fallback: null }, ref: "3".repeat(64), connections: wfConnections, staged: false
}]));
wfStates[wfRepro] = {
  ...wfStates[wfRepro], staged: true,
  pair: { primary: { ...wfInitial, model: "staged-repro-fixture" }, fallback: null }
};
const wfLegacy = { id: "00000000-0000-4000-8000-000000000001", name: wfRepro, action: "set" };
sessionStorage.setItem("listener-admin.secret-job", wfLegacy.id);
sessionStorage.setItem("listener-admin.codex-choice-job",
  JSON.stringify({ ...wfLegacy, ref: wfStates[wfRepro].ref, digest: null }));
let wfLegacyPolls = 0;
const wfLegacyPending = { ...publicJob(wfLegacy, "verifying", null, "pending"), stored: false };
const wfPosts = [];
let wfJob;
let wfFailure = null;
let wfHoldCheck = true;
let wfPreviousRef = null;
const wfOriginalFetch = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/secrets") {
    const payload = await (await wfOriginalFetch(path, options)).json();
    return reply(200, { ...payload, workflow_models: wfStates,
      active_job: wfLegacyFound && wfLegacyPolls < 2 ? wfLegacyPending : null,
      previous: { ...payload.previous, [wfAssistant]: { available: Boolean(wfPreviousRef), ref: wfPreviousRef } } });
  }
  if (path === "/api/secrets/jobs/" + wfLegacy.id) {
    if (!wfLegacyFound) return reply(404, { error: "job_not_found" });
    if (++wfLegacyPolls < 2) return reply(200, { job: wfLegacyPending });
    return reply(200, { job: { ...publicJob(wfLegacy, "done", "model_staged", "verified"), stored: true } });
  }
  const route = /^\/api\/secrets\/(assistant-models|assistant-limits|code-repro-models)(?:\/(check|rollback))?$/.exec(path);
  if (route) {
    const [, name, action = "set"] = route;
    const post = { name, action, id: options.headers["Idempotency-Key"], body: JSON.parse(options.body) };
    wfPosts.push(post);
    wfJob = { ...publicJob(post, "verifying", null, "pending"), stored: false };
    return reply(202, { job: wfJob });
  }
  if (wfJob && path === "/api/secrets/jobs/" + wfJob.id) {
    const post = wfPosts.at(-1);
    const checking = post.action === "check";
    if (checking && wfHoldCheck) return reply(200, { job: wfJob });
    const success = !wfFailure && !checking;
    if (success && post.action === "rollback") {
      if (post.body.prev_ref !== wfPreviousRef) throw new Error("stale rollback ref");
      Object.assign(wfStates[post.name], { pair: { primary: wfInitial, fallback: null }, ref: "5".repeat(64) });
    } else if (success) {
      Object.assign(wfStates[post.name], { pair: JSON.parse(post.body.value), ref: "4".repeat(64), staged: true });
      wfPreviousRef = "6".repeat(64);
    }
    const result = wfFailure ? "verify_failed" : checking ? "model_verified" : "model_staged";
    wfJob = null;
    const failed_probe = wfFailure ? { slot: "fallback", connection: "deepseek" } : null;
    return reply(200, { job: { ...publicJob(post, "done", result, wfFailure), stored: success, failed_probe } });
  }
  return wfOriginalFetch(path, options);
};
"""


WORKFLOW_FLOW = r"""
const wf = (name, part) => document.getElementById(name + "-" + part);
const assertFlow = (ok, message) => { if (!ok) throw new Error(message); };
async function untilWorkflow(predicate, message) {
  for (let i = 0; i < 150; i++) {
    if (predicate()) return;
    await new Promise(resolve => setTimeout(resolve, 30));
  }
  throw new Error(message);
}
function setField(name, part, value, event = "change") {
  const field = wf(name, part);
  field.value = value;
  field.dispatchEvent(new Event(event, { bubbles: true }));
}
function submitWorkflow(name, action) {
  wf(name, "password").value = action === "check" ? "" : sentinelPassword;
  wf(name, action).click();
}
async function workflowsUI() {
  await untilWorkflow(() => wf(wfAssistant, "primary") && wf("codex-model", "current")?.textContent === defaultModel,
    "Assistant and active Code Repro forms");
  // Design System Select v1.0.0: the pair sits side by side, and stacks on a narrow screen.
  const aligned = (model, effort) => {
    const a = model.getBoundingClientRect(), b = effort.getBoundingClientRect();
    if (!a.width || !b.width) return false;
    return innerWidth < 600 ? b.top >= a.bottom && Math.abs(a.left - b.left) < 2
      : Math.abs(a.top - b.top) < 2 && a.right <= b.left;
  };
  assertFlow(!wf(wfAssistant, "fallback").value && wf(wfAssistant, "fallback-effort").disabled,
    "optional fallback defaults to empty");
  assertFlow(aligned(wf(wfAssistant, "primary"), wf(wfAssistant, "primary-effort"))
    && aligned(wf(wfAssistant, "fallback"), wf(wfAssistant, "fallback-effort")),
    "model and effort are paired for both Assistant slots");
  assertFlow(document.querySelectorAll("#assistant-models-fallback").length === 1, "one Assistant fallback input");
  assertFlow(!wf(wfRepro, "title") && !wf("codex-model", "form").hidden
    && document.querySelectorAll("#secrets-code-repro section").length === 1,
    "Code Repro must show only the active picker, even with a staged selection");
  const legacyResult = wfLegacyFound ? "Đã chạy thử và lưu cấu hình dự kiến" : "Xem các thao tác đã lưu trong Lịch sử";
  await untilWorkflow(() => document.getElementById("secret-resume").textContent.includes(legacyResult),
    "legacy Code Repro job result");
  assertFlow(!sessionStorage.getItem("listener-admin.secret-job") && !wf("codex-model", "fields").disabled
    && wfPosts.length === 0, "legacy job blocked the live picker or was resent");
  const alias = "cx/Exact.Custom";
  setField(wfAssistant, "primary", "manual");
  setField(wfAssistant, "primary-connection", "router");
  setField(wfAssistant, "primary-id", alias, "input");
  setField(wfAssistant, "fallback", "app_server gpt-fixture");
  setField(wfAssistant, "fallback-effort", "high");
  assertFlow(wf(wfAssistant, "primary-effort").disabled && !wf(wfAssistant, "fallback-effort").disabled,
    "effort must be available only for the selected supported connection");
  submitWorkflow(wfAssistant, "check");
  await untilWorkflow(() => wfPosts.length === 1, "pending check");
  const stored = sessionStorage.getItem("listener-admin.codex-choice-job");
  const retry = JSON.parse(stored);
  assertFlow(retry.id === wfPosts[0].id && retry.name === wfAssistant && retry.action === "check"
    && (crypto.subtle ? /^[a-f0-9]{64}$/.test(retry.digest) : retry.digest === null), "check retry metadata");
  assertFlow(!stored.includes(alias) && !stored.includes("gpt-fixture") && !stored.includes(sentinelPassword)
    && !Object.hasOwn(retry, "target"), "check draft or password was persisted");
  wfHoldCheck = false;
  await untilWorkflow(() => wf(wfAssistant, "result").textContent.includes("Chưa lưu"), "check result");
  assertFlow(wfStates[wfAssistant].pair.primary.model === wfInitial.model, "check persisted");
  const body = wfPosts[0].body;
  const pair = JSON.parse(body.value);
  assertFlow(pair.primary.model === alias && pair.primary.effort === null
    && pair.fallback.connection === "app_server" && pair.fallback.effort === "high"
    && wfPosts[0].action === "check" && Object.keys(body).length === 2
    && !Object.hasOwn(body, "confirm_password"), "check payload");
  setField(wfAssistant, "fallback", "deepseek deepseek-fixture");
  assertFlow(wf(wfAssistant, "fallback-effort").disabled
    && wf(wfAssistant, "fallback-effort").selectedOptions[0].textContent === "Theo kết nối", "DeepSeek effort is connection-controlled");
  wfFailure = "auth";
  submitWorkflow(wfAssistant, "submit");
  await untilWorkflow(() => wf(wfAssistant, "result").textContent.includes("Model dự phòng · DeepSeek")
    && wf(wfAssistant, "result").textContent.includes("từ chối xác thực"), "slot-specific save failure");
  assertFlow(wfStates[wfAssistant].pair.primary.model === wfInitial.model, "failed save persisted");
  wfFailure = null;
  setField(wfAssistant, "fallback", "");
  submitWorkflow(wfAssistant, "submit");
  await untilWorkflow(() => wf(wfAssistant, "result").textContent.includes("lưu cấu hình dự kiến"), "saved status");
  const summary = wf(wfAssistant, "title").closest("section").querySelector(".codex-model-summary h4");
  assertFlow(summary.textContent === "Cấu hình dự kiến"
    && wf(wfAssistant, "note").textContent.includes("Socket của Listener chưa được kiểm tra"), "staged status and relay scope");
  assertFlow(wfStates[wfAssistant].pair.primary.model === alias && wfStates[wfAssistant].pair.fallback === null
    && !wf(wfRepro, "title") && wf("codex-model", "current").textContent === defaultModel
    && wf("codex-model", "effort").value === "", "isolated save");

  // The draft is valid, so Enter would submit Save if the password still acted like a Save field.
  setField(wfAssistant, "primary", "router cx/catalog");
  wf(wfAssistant, "rollback").click();
  const password = wf(wfAssistant, "password");
  password.value = sentinelPassword;
  const enter = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
  password.dispatchEvent(enter);
  wf(wfAssistant, "form").requestSubmit();
  wf(wfAssistant, "check").click();
  assertFlow(enter.defaultPrevented && wf(wfAssistant, "submit").disabled && wf(wfAssistant, "check").disabled
    && wfPosts.length === 3 && !wf(wfAssistant, "confirm").hidden, "rollback Enter or Check submitted a draft");

  wfPreviousRef = "7".repeat(64);
  document.dispatchEvent(new Event("visibilitychange"));
  await untilWorkflow(() => wf(wfAssistant, "confirm").hidden, "refresh did not dismiss stale rollback");
  assertFlow(password.value === "" && document.activeElement === wf(wfAssistant, "rollback")
    && wf(wfAssistant, "primary").value === "router cx/catalog" && wfPosts.length === 3,
    "stale rollback reused credentials, lost the draft, or posted");
  wf(wfAssistant, "rollback").click();
  submitWorkflow(wfAssistant, "confirm-rollback");
  await untilWorkflow(() => wf(wfAssistant, "result").textContent.includes("Đã quay về"), "rollback result");
  assertFlow(wfPosts[3].action === "rollback" && wfPosts[3].body.prev_ref === wfPreviousRef
    && !Object.hasOwn(wfPosts[3].body, "value"), "rollback posted an unconfirmed revision");
  assertFlow(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "horizontal overflow");
  document.title = "WORKFLOW_UI_PASS";
}
workflowsUI().catch(error => { document.title = "FAIL: " + error.message; });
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
  const choose = (field, value) => {
    item(field).value = value;
    item(field).dispatchEvent(new Event("change", { bubbles: true }));
  };
  const selectModel = label => {
    if (item("options").hidden) item("toggle").click();
    const option = Array.from(item("options").children).find(entry => entry.textContent === label);
    must(option && item("select").getAttribute("aria-expanded") === "true", "missing model option " + label);
    option.click();
    must(item("options").hidden, "model option keeps menu open");
  };
  const keyModel = key => item("select").dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
  const submit = (password = sentinelPassword) => {
    item("password").value = password;
    item("submit").click();
  };
  const model = modelExperiment;
  model.enabled = true;
  experiment.configured = true;
  experiment.helper = true;
  await refresh();
  must(item("form").closest("section").id === "secret-card-codex-model" && !item("form").hidden
    && item("submit").disabled && item("rollback").disabled, "separate picker and unchanged default");
  must(item("effort").options[0].textContent === "Theo cấu hình — low"
    && text("effort-current") === "low · Mặc định cấu hình" && item("effort").value === "", "TOML default");
  choose("effort", "high");
  must(!item("submit").disabled && !item("effort-note").hidden && text("effort-note").includes("55 giây"), "effort-only change");
  item("submit").click();
  must(!model.posts.length, "model set without a password");
  submit("wrong");
  await until(() => text("result") === "Sai mật khẩu Admin.", "reauth response");
  model.locked = true;
  submit();
  await until(() => text("result").includes("Xác thực tạm khóa."), "lockout response");
  model.locked = false;
  model.appServerBusy = true;
  submit();
  await until(() => text("result").includes("Bot đang xử lý ca Code Repro"), "active app server refusal");
  must(item("progress").hidden && !item("password").value && !model.polls, "busy refusal started a job");
  model.appServerBusy = false;
  model.lost = true;
  submit();
  await until(() => text("result").includes("Chưa tìm thấy thao tác"), "lost ack");
  const lost = model.posts.at(-1);
  selectModel(otherModel);
  model.lost = false;
  submit();
  const post = model.posts.at(-1);
  must(post.id !== lost.id && post.body.value === otherModel + " high" && !("effort" in post.body)
    && post.csrf === "a".repeat(64), "retry matched a different pair or sent invalid schema");
  must(!item("progress").hidden && text("progress-text").includes(otherModel + " · high") &&
    item("select").matches(":disabled") && item("effort").matches(":disabled") && !item("password").value, "busy");
  await until(() => model.polls > 0, "status was not polled");
  model.check = "model_refused";
  model.complete = true;
  await until(() => text("result").includes("Tài khoản không dùng được model hoặc mức suy luận"), "model refusal");
  must(text("current") === defaultModel && document.activeElement === item("password"), "failure changed pair or lost focus");
  model.check = "timeout";
  submit();
  await until(() => text("result").includes("Chạy thử quá thời gian"), "timeout");
  model.check = null;
  submit();
  await until(() => text("result").includes("Đã lưu " + otherModel + " · high"), "saved pair");
  must(text("current") === otherModel && text("effort-current") === "high · Chọn trên Admin"
    && text("previous") === defaultModel + " · theo cấu hình" && item("submit").disabled, "saved pair metadata");

  model.status.previous_effort = "medium";
  await refresh();
  const beforeRollback = model.posts.length;
  item("rollback").click();
  must(!item("confirm").hidden && text("confirm-text").includes(defaultModel + " · medium")
    && document.activeElement === item("cancel-rollback"), "rollback confirmation");
  item("cancel-rollback").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  must(item("confirm").hidden && document.activeElement === item("rollback") && model.posts.length === beforeRollback, "rollback Escape");
  item("rollback").click();
  item("password").value = sentinelPassword;
  item("confirm-rollback").click();
  const rollback = model.posts.at(-1);
  must(rollback.action === "rollback" && rollback.body.prev_ref === previousModelRef &&
    !Object.hasOwn(rollback.body, "value") && !Object.hasOwn(rollback.body, "effort"), "rollback payload");
  await until(() => text("current") === defaultModel && text("effort-current") === "medium · Chọn trên Admin", "rollback pair");

  Object.assign(model.status, { selected_state: "not_allowed", selected: "retired-model", selected_effort: null,
    previous: "retired-model", previous_effort: null, effective_effort: "low" });
  await refresh();
  must(!item("warning").hidden && !item("effort").hasAttribute("data-warning") && item("rollback").disabled,
    "model removed from allowlist");
  Object.assign(model.status, { allowed: [defaultModel], efforts: [], default_effort: null, effective_effort: null,
    selected_state: "effort_not_allowed", selected: defaultModel, selected_effort: "high" });
  await refresh();
  must(item("select").matches(":disabled") && item("effort").matches(":disabled")
    && item("effort").hasAttribute("data-warning") && !item("submit").disabled, "repair with both selects locked");
  submit();
  await until(() => item("warning").hidden && item("write").hidden, "default reset");
  must(model.posts.at(-1).body.value === defaultModel && !item("form").hidden, "model-default form");
  Object.assign(model.status, { efforts: ["low", "medium"], default_effort: "low", effective_effort: "low" });
  await refresh();
  must(item("select").matches(":disabled") && item("effort").matches(":enabled"), "effort-only picker");
  choose("effort", "medium");
  must(!item("submit").disabled, "only-effort save");
  must(item("check").hidden, "legacy helper exposes model check");
  Object.assign(model.status, { custom_supported: true, previous_custom: false });
  await refresh();
  const input = item("select");
  must(input.getAttribute("role") === "combobox" && !input.readOnly
    && item("form").querySelectorAll('input[type="text"]:enabled').length === 1, "one editable primary field");
  input.focus();
  keyModel("ArrowDown");
  must(input.getAttribute("aria-activedescendant") === item("options").firstElementChild.id, "keyboard highlight");
  keyModel("Escape");
  must(item("options").hidden && !input.hasAttribute("aria-activedescendant"), "Escape closes model options");
  const fillCustom = value => {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };
  fillCustom("invalid/id");
  must(item("check").disabled && item("submit").disabled && input.hasAttribute("aria-invalid"),
    "invalid custom ID should not be sent");
  fillCustom("model.preview ");
  must(item("check").disabled && item("submit").disabled, "custom ID with surrounding spaces");
  fillCustom("model.preview");
  must(item("options").children.length === 1 && text("options") === "Thêm “model.preview”",
    "custom ID can be added directly in the menu");
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "open model menu overflow");
  const beforeAdd = model.posts.length;
  input.setSelectionRange(3, 6, "backward");
  keyModel("ArrowDown");
  const activeChoice = input.getAttribute("aria-activedescendant");
  await refreshModelStatus();
  must(input.selectionStart === 3 && input.selectionEnd === 6 && input.selectionDirection === "backward",
    "status refresh moved the model text selection");
  must(activeChoice && input.getAttribute("aria-activedescendant") === activeChoice,
    "status refresh dropped the keyboard highlight");
  keyModel("Enter");
  must(item("options").hidden && input.value === "model.preview" && model.posts.length === beforeAdd,
    "adding a model only changes the draft");
  choose("effort", "medium");
  const testModel = () => {
    item("password").value = "";
    item("check").click();
  };
  model.check = "model_refused";
  testModel();
  await until(() => text("result").includes("Tài khoản không dùng được model hoặc mức suy luận"), "custom refusal");
  const customCheck = model.posts.at(-1);
  must(customCheck.action === "check" && customCheck.body.value === "custom/model.preview medium"
    && !Object.hasOwn(customCheck.body, "confirm_password"),
    "availability request includes model and effort without a password");
  model.check = null;
  testModel();
  await until(() => text("result").includes("model.preview · medium") && text("result").includes("Chưa lưu"),
    "custom success");
  must(text("current") === defaultModel && input.value === "model.preview" && !item("submit").disabled,
    "check changed effective settings or lost the draft");
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "custom picker overflow");
  submit();
  await until(() => text("result").includes("Đã lưu model.preview · medium"), "save custom");
  must(model.posts.at(-1).action === "set" && text("current") === "model.preview"
    && input.value === "model.preview", "hydrate custom selection");
  model.status.allowed.push("model.preview");
  await refresh();
  must(input.value === "model.preview" && item("submit").disabled, "custom mode survives preset list refresh");
  item("toggle").click();
  must(text("options").includes("model.preview (tùy chỉnh)"), "saved custom entry in the dropdown");
  selectModel("model.preview");
  must(!item("submit").disabled, "same ID preset selection can be saved");
  submit();
  await until(() => model.status.selected_custom === false && item("submit").disabled, "save same ID as preset");
  must(model.posts.at(-1).body.value === "model.preview medium" && !item("rollback").disabled, "persist preset mode");
  fillCustom("model.preview");
  selectModel("Dùng ID tùy chỉnh “model.preview”");
  must(!item("submit").disabled, "same ID can switch back to custom mode");
  fillCustom("x".repeat(128));
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "long custom option overflow");
  item("password").focus();
  must(item("options").hidden, "leaving the model field closes the menu");

  must(item("fallback-row").hidden, "the old helper does not support a fallback");
  model.status.allowed.push(otherModel);
  Object.assign(model.status, { fallback_model: null, previous_fallback_model: null,
    efforts: ["low", "medium", "high"] });
  await refresh();
  const fillFallback = value => {
    item("fallback").value = value;
    item("fallback").dispatchEvent(new Event("input", { bubbles: true }));
  };
  const fallbackInput = item("fallback");
  const fallbackMenu = item("fallback-options");
  const fallbackToggle = item("fallback-toggle");
  const keyFallback = key => fallbackInput.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
  const optionFallback = label => Array.from(fallbackMenu.children).find(option => option.textContent === label);
  must(!item("fallback-row").hidden && text("fallback-current") === "Để trống"
    && fallbackInput.getAttribute("role") === "combobox" && !fallbackInput.list
    && fallbackMenu.getAttribute("role") === "listbox", "fallback uses the shared combobox");
  fallbackToggle.click();
  must(!fallbackMenu.hidden && fallbackInput.getAttribute("aria-expanded") === "true"
    && fallbackToggle.getAttribute("aria-expanded") === "true" && optionFallback("Để trống")
    && optionFallback(otherModel) && !optionFallback("model.preview"),
    "opening the blank fallback shows choices except the active primary model");
  const bounds = fallbackMenu.getBoundingClientRect();
  must(bounds.width > 0 && bounds.top >= fallbackInput.getBoundingClientRect().bottom
    && bounds.right <= document.documentElement.clientWidth, "fallback menu is visible below the input");
  keyFallback("ArrowDown");
  must(fallbackInput.getAttribute("aria-activedescendant") === optionFallback("Để trống").id, "fallback arrow focus");
  keyFallback("Escape");
  must(fallbackMenu.hidden && !fallbackInput.hasAttribute("aria-activedescendant"), "fallback Escape");

  fillFallback("backup.custom");
  must(optionFallback("Thêm “backup.custom”") && !fallbackMenu.hidden, "custom fallback option");
  keyFallback("ArrowUp");
  fallbackInput.setSelectionRange(2, 5, "backward");
  const activeFallback = fallbackInput.getAttribute("aria-activedescendant");
  await refreshModelStatus();
  must(activeFallback && fallbackInput.getAttribute("aria-activedescendant") === activeFallback
    && fallbackInput.selectionStart === 2 && fallbackInput.selectionEnd === 5
    && fallbackInput.selectionDirection === "backward", "fallback focus and caret survive status refresh");
  keyFallback("Enter");
  must(fallbackMenu.hidden && fallbackInput.value === "backup.custom", "keyboard adds a custom backup");
  fillFallback("model.preview");
  must(item("check").disabled && item("submit").disabled && item("fallback").hasAttribute("aria-invalid"),
    "a duplicate fallback may not be checked or saved");
  fillFallback("invalid/id");
  must(item("check").disabled && item("submit").disabled, "invalid custom fallback");
  if (!fallbackMenu.hidden) keyFallback("Escape");
  fallbackToggle.click();
  optionFallback(otherModel).click();
  must(fallbackMenu.hidden && fallbackInput.value === otherModel, "pointer chooses a configured backup");
  choose("fallback-effort", "high");
  const main = item("select").getBoundingClientRect(), mainEffort = item("effort").getBoundingClientRect();
  const backup = item("fallback").getBoundingClientRect(),
    backupEffort = item("fallback-effort").getBoundingClientRect();
  const paired = (a, b) => innerWidth < 600 ? b.top >= a.bottom && Math.abs(a.left - b.left) < 2
    : Math.abs(a.top - b.top) < 2 && a.right <= b.left;
  must(paired(main, mainEffort) && paired(backup, backupEffort) && backup.top >= mainEffort.bottom,
    "primary and fallback effort fields sit with their own model rows");
  testModel();
  await until(() => text("result").includes("dự phòng " + otherModel) && text("result").includes("Chưa lưu"),
    "fallback check result");
  must(model.posts.at(-1).body.value === "model.preview medium | " + otherModel + " high"
    && !Object.hasOwn(model.posts.at(-1).body, "confirm_password")
    && model.status.fallback_model === null, "check the pair without saving it");
  submit();
  await until(() => text("fallback-current") === otherModel + " · high"
    && item("fallback-effort").value === "high" && item("submit").disabled, "fallback save");
  fallbackToggle.click();
  optionFallback("Để trống").click();
  must(item("fallback-effort").disabled && fallbackInput.value === "", "blank option clears the backup draft");
  submit();
  await until(() => text("fallback-current") === "Để trống" && item("submit").disabled, "clear fallback");
  must(model.posts.at(-1).body.value === "model.preview medium | ~", "clear fallback explicitly");
  item("rollback").click();
  must(text("confirm-text").includes("dự phòng " + otherModel), "rollback describes the restored fallback");
  item("password").value = sentinelPassword;
  item("confirm-rollback").click();
  await until(() => text("fallback-current") === otherModel + " · high"
    && item("fallback-effort").value === "high", "fallback rollback");
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "fallback picker overflow");

  Object.assign(model.status, { fallback_model: null, fallback_effort: null, selected_state: "effort_not_allowed",
    effective: defaultModel, effective_effort: "low" });
  await refresh();
  must(!item("submit").disabled && item("submit").textContent.includes("mặc định"),
    "an unusable saved fallback allows resetting to default");
  testModel();
  await until(() => text("result").includes("Chưa lưu"), "default check with unusable stored fallback");
  must(model.posts.at(-1).body.value === defaultModel + " | ~", "clear an unusable original fallback explicitly");

  Object.assign(model.status, { transport: "router" });
  await refresh();
  must(item("form").hidden && text("note").includes("Bot đang dùng router"), "router write surfaces");
  model.enabled = false;
  experiment.helper = false;
  await refresh();
  must(item("form").hidden && text("note").includes("Dịch vụ ghi key chưa sẵn sàng"), "helper unavailable");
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
repro.run.effort = "high";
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
  const seedRequest = [...seed.querySelectorAll("details")].find(node => text(node.firstChild).startsWith("Yêu cầu gọi công cụ"));
  must(seedRequest, "listener calls hidden");
  const seedArgs = JSON.parse(JSON.parse(seedRequest.querySelector("pre").textContent)[0].arguments);
  must(seedArgs.query_chars === 13 && !("query" in seedArgs), "module lookup should only show query length");
  must(seedTool.classList.contains("tool") && text(seedTool.querySelector(".lbl")) === "find_modules", "listener tool step");
  must(text(ask.querySelector(".kind")) === "Thinking" && text(ask.querySelector(".lbl")) === "Lần gọi 1", "model step label");
  must(text(ask.querySelector(".sub")).includes("30.894 → 210 token") && text(ask.querySelector(".sub")).includes("giới hạn 55 s"),
    "model step lost token or limit");
  must(text(ask.querySelector(".sub")).includes("Mức suy luận high"), "trace effort missing");
  const request = [...ask.querySelectorAll("details")].find(node => text(node.firstChild).startsWith("Yêu cầu gọi công cụ"));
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



# One run that went through two links: App Server, then DeepSeek; a row with no provider; a hostile provider text.
PROVIDER_HTTP = r"""
const base = 1796644800;
const summary = { run_id: 9, latest_run_id: 9, created_at: base, updated_at: base + 40, phase: "assistant_decide",
  mode: "live", chat_id: -100123, chat_label: "Nexora Support", provider: "deepseek", model: "deepseek-chat",
  model_calls: 4, latency_ms: 9000, final_state: "READY", decision_rule: null, template: null, ticket_ref: "",
  error_class: null, fallback_reason: "transient", attempt_no: 1, message_count: 1, image_count: 0, tool_calls: 0,
  ticket_url: null, in_progress: false, round_count: 1, decided_by: "Trợ lý" };
const step = (seq, provider, model, extra) => ({ kind: "model", seq, started_at: base + seq, link: "x", provider, model,
  latency_ms: 1200, timeout_s: 60, finish_reason: "stop", prompt_tokens: 10, completion_tokens: 2,
  reasoning_tokens: null, reasoning_text: null, content_text: null, error_class: null, schema_error_kind: null,
  tool_calls: null, ...extra });
const detail = { run: { ...summary, tokens_in: 40, tokens_out: 8, reasoning_tokens: null, cache_hit_tokens: null,
    finish_reason: "stop", retry_at: null, circuit_state: null, batch_fingerprint: null, topic_id: null,
    id_space: "message", message_refs: [1], proposal: null, outcomes: null },
  inputs: [], steps: [
    step(1, "app_server", "gpt-x", { error_class: "transient" }),
    step(2, "deepseek", "deepseek-chat", {}),
    step(3, null, "old-model", {}),
    step(4, "<img src=x onerror=window.__pwn=1>", "m4", {}),
    step(5, undefined, undefined, {}) ] };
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
  if (path.startsWith("/api/runs?")) return reply(200, { runs: [summary], next_before: null });
  if (path === "/api/runs/9") return reply(200, detail);
  return reply(503, { error: "unavailable" });
};
"""

PROVIDER_FLOW = r"""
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
const sub = node => node.querySelector(".sub").textContent.replace(/\s+/g, " ").trim();

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => steps().length === 5, "steps not rendered: " + steps().length);
  const [first, second, third, fourth, fifth] = steps();
  must(sub(first).startsWith("app_server · gpt-x · "), "provider not before the model: " + sub(first));
  must(sub(first).includes("transient"), "existing fields lost: " + sub(first));
  must(sub(second).startsWith("deepseek · deepseek-chat · "), "second link: " + sub(second));
  must(sub(third).startsWith("old-model · "), "a row without provider must show the model alone: " + sub(third));
  must(!/null|undefined/.test(sub(third) + sub(fifth)), "missing fields leaked: " + sub(third) + " | " + sub(fifth));
  must(sub(fifth).startsWith("Chưa ghi tên model"), "no provider, no model: " + sub(fifth));
  must(sub(fourth).startsWith("<img src=x onerror=window.__pwn=1> · m4"), "provider text must stay text: " + sub(fourth));
  must(!document.querySelector("#run-steps img") && window.__pwn === undefined, "provider text was interpreted as markup");
  must(document.documentElement.scrollWidth <= viewport, "horizontal overflow at " + viewport);
  document.title = "PROVIDER_UI_PASS";
})().catch(error => { document.title = "PROVIDER_UI_FAIL " + error.message; });
"""


V2_SHELL_FLOW = r"""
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

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => document.querySelector('[data-secret-action="set"]'), "v2 initial render");
  // Light default -> toggle to Dark -> back to Light
  must((document.documentElement.dataset.theme || "light") === "light", "default theme must be light");
  byId("theme-toggle").click();
  must(document.documentElement.dataset.theme === "dark", "theme toggle did not switch to dark");
  byId("theme-toggle").click();
  must(document.documentElement.dataset.theme === "light", "theme toggle did not switch back to light");

  // Resource sub-view routing (#secrets/keys, #secrets/history, #secrets/models, #secrets)
  for (const [linkId, expectedTab] of [
    ["res-keys-link", "keys"],
    ["res-history-link", "history"],
    ["res-models-link", "models"],
    ["secrets-view-link", "all"]
  ]) {
    byId(linkId).click();
    await until(() => byId("secrets-dashboard").dataset.resourceTab === expectedTab, "tab not switched to " + expectedTab);
    must(document.documentElement.scrollWidth <= viewport, "horizontal overflow on " + expectedTab + " at " + viewport);
  }

  // Responsive sidebar toggle (drawer on < 1200, collapse on >= 1200)
  byId("sidebar-toggle").click();
  if (viewport < 1200) {
    must(document.body.classList.contains("sidebar-open"), "narrow drawer did not open");
    byId("sidebar-backdrop").click();
    must(!document.body.classList.contains("sidebar-open"), "narrow drawer did not close on backdrop");
  } else {
    must(document.body.classList.contains("sidebar-collapsed"), "desktop sidebar did not collapse");
    byId("sidebar-toggle").click();
    must(!document.body.classList.contains("sidebar-collapsed"), "desktop sidebar did not expand");
  }

  // Mobile 390px: Refresh button stays on same top row as page title
  if (viewport <= 480) {
    const t = byId("secrets-title").getBoundingClientRect();
    const r = byId("secrets-refresh-btn").getBoundingClientRect();
    must(Math.abs(t.top - r.top) < 16 && r.left >= t.right - 2, "refresh button not aligned with title row on phone");
  }

  must(document.documentElement.scrollWidth <= viewport, "final horizontal overflow at " + viewport);
  document.title = "V2_SHELL_PASS";
})().catch(error => { document.title = "V2_SHELL_FAIL " + error.message; });
"""


if __name__ == "__main__":
    unittest.main()
