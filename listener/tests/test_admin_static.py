import os
import re
import subprocess
import tempfile
import threading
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
  document.body.replaceChildren(document.getElementById("flow-result"), box, ...richLines(["Sửa `a.tsx`", "Chạy **build**"], true));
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
    if (sent.length === 1) return reply(503, { error: "busy" });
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
START_HTTP = r"""
const startFetch = window.fetch, startReads = [];
let failedParts = [], tasksCount = 2;
const startProjects = [
  {project_id: "legacy", project_name: "Nexora", stages: ["gd1", "gd2"], owner_decisions: false},
  {project_id: "1498903305", project_name: "Microbig", stages: ["gd1", "gd2", "gd3"], owner_decisions: true}
];
const startNow = Math.floor(Date.now()/1000);
window.fetch = async (path, options = {}) => {
  startReads.push([path, options.method || "GET"]);
  const reply = data => new Response(JSON.stringify(data));
  if (path === "/api/projects") return reply({complete:true, projects:startProjects});
  if (!path.startsWith("/api/overview")) return startFetch(path, options);
  const id = new URL(path, "https://local/").searchParams.get("project");
  const items = Array.from({length:tasksCount}, (_, i) => ({
    number:47+i, state:i ? "awaiting-approval" : "gd2-unclear", actions:i ? ["approve"] : [],
    answerable: !i, updated_at:startNow-3600*(i+1), title:i ? "Khôi phục bộ lọc sau khi mở lại danh sách" : report.title
  }));
  const data = {server_time:startNow, missing:failedParts, projects:startProjects.filter(p => !id || id===p.project_id)
    .map((p,i) => p.owner_decisions ? {...p, reports:items, progress:[], delivery:{configured:false}}
      : {...p, progress:[{number:36,status:"running",updated_at:startNow-30}]}),
    bot:"running", last_message:startNow-132, stages:{legacy:{gd2:true}, "1498903305":{gd2:true,gd3:false}},
    costs:{current:{total:66.8,unknown:0},previous:{total:72.4,unknown:0},comparison:{delta:-5.6,percent:-7.7}},
    prices:{unpriced:{},proposals:["gpt-6.3-astra"],checked:startNow-1800},
    quota:{lowest:{name:"Codex · Nhóm QA",left:18,resets:startNow+7200},failed:[]},
    keys:[{name:"gh-token",label:"GitHub",days:8,expires:new Date((startNow+8*86400)*1000).toISOString().slice(0,10)}],
    checks:[],vendors:[]};
  for (const key of failedParts) data[key]=null;
  return reply(data);
};
"""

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
      if (card.dataset.who !== "sys" || card.querySelector("h3").textContent !== "Chờ hạn mức" || !card.textContent.includes("tự chạy tiếp khi có hạn mức")
        || !card.textContent.includes("Dừng ticket này") || !list.textContent.includes("Chờ hạn mức")) throw new Error(card.textContent);
      const panel = await until(() => document.querySelector("#ticket-results .gd2-feedback-banner"), "banner");
      if (panel.dataset.tone !== "warn" || panel.textContent !== "Lý do chờHết hạn mức Codex, dùng lại được từ 21:05 ngày 24/12.") throw new Error(panel.textContent);
      if (document.querySelector(".gd2-panel .delivery-tag").textContent !== "GĐ2 · Chờ hạn mức" || byText("Gửi cho GĐ2")) throw new Error("pill");
      document.title = "ASK_PASS";
      return;
    }
    await until(() => byText("Gửi cho GĐ2"), "inline answer");
    const next = document.querySelector(".delivery-next"), title = MODE === "idle" ? "Chưa cần sửa mã" : "GĐ2 gặp lỗi";
    if (next.querySelector("h3").textContent !== title || !next.textContent.includes("Dừng ticket này")) throw new Error(next.textContent);
    if (next.dataset.who !== "me" || !document.getElementById("agent-list").textContent.includes(title)) throw new Error("list");
    if (MODE !== "idle" && !byText("Phân tích lại theo các chỉ dẫn trước của tôi.")) throw new Error("retry");
    document.title = "ASK_PASS";
  } catch (error) { document.title = "ASK_FAIL " + error.message; }
})();
"""
# The tickets of the board, one or two for each column, on top of the ticket that waits for an answer (#47).
BOARD_HTTP = r"""
const now = Date.now() / 1000, iso = hours => new Date((now - hours * 3600) * 1000).toISOString();
const gd3 = (number, title, state, step, hours, more = {}) => ({ ...ticket, number, title, state, step, updated_at: iso(hours), actions: [], ...more });
const gd1 = (number, title, state, hours, more = {}) => ({ number, title, state, seen: now - hours * 3600, native: true, progress: [],
  tools: [], attempts: 1, revision: rev, actions: [], ...more });
const tickets = [ticket, gd3(61, "Nút gửi bị che trên iPhone", "reply_wait", 7, 30, { actions: ["approve_send", "skip"] }), gd3(62, "Báo cáo ngày thiếu cột giảm giá", "merging", 5, 1),
  gd3(63, "Đổi màu nút đặt bàn", "replied", 7, 50), gd3(64, "Chọn máy POS khi bán gift card", "tracking", 2, 2),
  gd3(68, "Bản vá chưa có báo cáo", "patch_pending", 4, 0.5, { actions: ["approve_patch"] })];
const reports = [report, gd1(64, "Chọn máy POS khi bán gift card", "awaiting-approval", 3, { actions: ["approve", "reject"], plan: { ...report.plan, questions: [] } }), gd1(65, "Tổng tiền không khớp trong bảng lương của thợ", "running", 0.2),
  gd1(66, "Ticket đã đóng trên GitHub", "closed", 90), gd1(67, "Danh mục cần chọn theo từng sản phẩm", "execution-failed", 5, { actions: ["refresh"] })];
const boardFetch = window.fetch, asked = [], batchRows = () => {
  const row = (batch_id, hours, preview, results, tickets, status = "finished", chat_id = -1005964032909) => ({ batch_id, chat_id, chat_label: chat_id === -7 ? "NailHub Dev" : "Microbig-DEV",
    started_at: now - hours * 3600, status, message_count: 2, sender: "Khách A", preview, results, tickets });
  return [row("run-1", 0.01, "Đang gõ tin mới", { queued: 2 }, [], "collecting"), row("a-2", 0.02, "Giá gift card nên gắn với từng danh mục, không gõ tay", { issue: 2 }, [64]),
    row("a-3", 26, "Không mở được trang lịch hẹn", { error: 1, chat: 1 }, []), row("a-4", 27, "Cảm ơn cả nhóm", { chat: 2 }, [], "finished", -7),
    row("a-5", 200, "Chưa rõ màn hình nào bị lỗi", { needs_human: 2 }, [])];
};
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(status === 204 ? null : JSON.stringify(data), { status });
  asked.push((options.method || "GET") + " " + path);
  if (path === "/api/agent-reports") return reply(200, { configured: true, chat_id: -1005964032909, items: reports });
  if (path.startsWith("/api/messages?")) return reply(200, { items: batchRows(), next_before: null });
  if (path === "/api/logout") return reply(204);
  if (path === "/api/delivery") {
    const data = await (await boardFetch(path, options)).json();
    data.overview.tickets = tickets;
    return reply(200, data);
  }
  const one = /^\/api\/(agent-reports|delivery\/tickets)\/(\d+)$/.exec(path);
  if (one && one[2] !== "47") {
    const found = (one[1] === "agent-reports" ? reports : tickets).find(item => item.number === Number(one[2]));
    return found ? reply(200, found) : reply(404, {});
  }
  return boardFetch(path, options);
};
"""
# The main Listener and Microbig both have a ticket numbered 47. Another project has no Agent yet.
BOARD_PROJECT_HTTP = r"""
const projectFetch = window.fetch;
const mainProgress = { issue_number: 47, status: "running", updated_at: Math.floor(now - 3600),
  last_detail: "Đang kiểm tra màn hình đặt lịch", ticket_url: "https://github.com/own/nexora/issues/47" };
window.fetch = async (path, options = {}) => {
  if (path.startsWith("/api/gd2/progress")) {
    asked.push((options.method || "GET") + " " + path);
    if (path === "/api/gd2/progress?board=1") return new Response(JSON.stringify({ main: "Nexora", report_project: 1498903305,
      projects: [{ project: 1498903305, project_name: "Microbig" }, { project: 777, project_name: "NailHub" }], complete: true,
      items: [{ number: 47, status: mainProgress.status, updated_at: mainProgress.updated_at, title: mainProgress.last_detail }] }));
    if (path === "/api/gd2/progress/47?project=legacy") return new Response(JSON.stringify({ progress: mainProgress }));
  }
  return projectFetch(path, options);
};
"""
# The board of tickets: who holds each one, a card opens its step, and Back returns to the card.
BOARD_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = node => Boolean(node?.getClientRects().length);
  const column = place => document.querySelector(`.board-column[data-place="${place}"]`);
  const numbers = place => [...column(place).querySelectorAll(".board-card b")].map(node => node.textContent).join();
  const card = number => document.querySelector(`[data-key="card-${typeof number === "number" ? "1498903305-" : ""}${number}"]`);
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const fits = what => {
    expect(document.documentElement.scrollWidth <= innerWidth, what + " width " + document.documentElement.scrollWidth);
    const small = innerWidth < 768 ? [...document.querySelectorAll("main:not([hidden]) :is(button, input, select)")]
      .filter(node => seen(node) && node.getBoundingClientRect().height < 43.5) : [];
    expect(!small.length, what + " touch target " + small.map(node => node.id || node.className));
  };
  try {
    // The menu says it before that page is opened.
    await until(() => $("nav-agent-count").textContent === "5", "menu count " + $("nav-agent-count").textContent);
    expect($("agent-view-link").getAttribute("aria-label") === "Báo cáo Agent, 5 ticket cần bạn", "menu name");
    go("#agent-reports");
    await until(() => card(47), "board");
    expect(numbers("mine").split(",").slice(-3).join() === "#61,#64,#68" && numbers("mine").includes("#47") && numbers("mine").includes("#67"), "mine " + numbers("mine"));
    expect(numbers("work") === "#65,#47" && numbers("ship") === "#62" && numbers("done") === "#63,#66", ["work", "ship", "done"].map(numbers).join(" / "));
    expect(card(64).textContent.includes("Duyệt, cho Agent sửa") && card(64).textContent.includes("2 giờ trước")
      && card(64).textContent.includes("GĐ2") && !card(64).textContent.includes("2/7"), card(64).textContent);
    expect(card(62).textContent.includes("1 giờ trước") && !card(62).querySelector(".board-hint"), card(62).textContent);
    const tops = new Set([...document.querySelectorAll(".board-column")].map(node => Math.round(node.getBoundingClientRect().top)));
    expect(tops.size === 1 && [...document.querySelectorAll(".board-column")].map(node => node.dataset.place).join() ===
      "mine,confirm,work,ship,done,cancel", "six columns in one row");
    fits("board");
    // A card opens its ticket in the area of its step, with an address of its own.
    card(61).click();
    await until(() => seen($("delivery-card")) && $("delivery-card").textContent.includes("Nút gửi bị che"), "ticket 61");
    expect(location.hash === "#agent-reports/1498903305/61" && $("delivery-tab-reply").getAttribute("aria-selected") === "true", location.hash);
    expect(seen($("agent-back")) && $("agent-back").textContent === "‹ Bảng ticket", "way back");
    fits("ticket");
    $("agent-back").click();
    await until(() => card(61), "board again");
    expect(document.activeElement === card(61) && location.hash === "#agent-reports", "focus returns to the card, " + location.hash);
    // The Back button of the browser does the same.
    card(65).click();
    await until(() => location.hash === "#agent-reports/1498903305/65" && $("agent-body").textContent.includes("Tổng tiền"), "ticket 65");
    history.back();
    await until(() => card(65), "back");
    // A ticket without a report is itself, not the first report of the list.
    go("#agent-reports/68");
    await until(() => $("delivery-card").textContent.includes("#68"), "ticket 68");
    expect(location.hash === "#agent-reports/1498903305/68" && $("ticket-state").textContent === "Chờ duyệt bản vá", location.hash);
    // The old address still opens the writable project. An unknown ticket keeps its own address.
    go("#agent-reports/62");
    await until(() => seen($("delivery-card")) && $("delivery-card").textContent.includes("thiếu cột giảm giá"), "address");
    go("#agent-reports/999");
    await until(() => $("agent-body").textContent.includes("Không tìm thấy ticket #999"), "unknown ticket");
    expect(location.hash === "#agent-reports/1498903305/999" && $("agent-body").querySelectorAll('[data-tone="danger"]').length === 1, "single error");
    $("agent-back").click();
    await until(() => card(47), "back from missing");
    const picker = $("board-project");
    const swap = id => { picker.value = id; picker.dispatchEvent(new Event("change")); };
    const strip = document.querySelector(".board-status");
    if (innerWidth >= 1440) expect(strip.offsetWidth < strip.parentElement.clientWidth && strip.scrollWidth <= strip.clientWidth + 1, "compact status strip");
    expect(!seen($("agent-scope")) && picker.value === "all" && card(47).textContent.includes("Microbig")
      && card("legacy-47").textContent.includes("Nexora"), "distinct projects on one board");
    // One selector in the sidebar and on the board. No delivery controls on another project's ticket.
    $("project-switcher-btn").click();
    [...document.querySelectorAll("#project-switcher-list [data-project-id]")].find(b => b.textContent.includes("NailHub")).click();
    await until(() => seen($("agent-scope")), "scope notice");
    expect(picker.value === "777" && !document.querySelector(".board-card") && !seen($("delivery-stop")) &&
      $("agent-scope").textContent.includes("NailHub") && seen(document.querySelector('.delivery-view a[href="#secrets/projects/777"]')), "empty project");
    fits("scope");
    swap("legacy");
    expect(!card(47) && card("legacy-47") && !document.querySelector(".board-item[data-drag], .board-item .profiles-actions")
      && !seen($("delivery-phase")) && $("nav-agent-count").hidden, "GĐ2 is read-only");
    card("legacy-47").focus();
    card("legacy-47").click();
    await until(() => $("agent-body").textContent.includes(mainProgress.last_detail), "GĐ2 detail");
    expect($("delivery-card").textContent.includes("Nexora") && location.hash === "#agent-reports/legacy/47"
      && document.activeElement === $("delivery-card").querySelector("h2"), "GĐ2 number");
    $("agent-back").click();
    await until(() => card("legacy-47"), "main board back");
    expect(document.activeElement === card("legacy-47"), "back to project card");
    mainProgress.last_detail = "Đã nhận thay đổi";
    document.dispatchEvent(new Event("visibilitychange"));
    await until(() => card("legacy-47")?.textContent.includes(mainProgress.last_detail), "project refresh");
    expect(picker.value === "legacy" && !card(47), "project persists");
    swap("1498903305");
    expect(!card("legacy-47") && card(47) && seen($("delivery-phase")) && $("project-switcher-label").textContent === "Microbig"
      && $("nav-agent-count").textContent === "5", "Microbig actions return");
    card(61).click();
    await until(() => seen($("delivery-card")), "Microbig detail before changing project");
    swap("legacy");
    await until(() => card("legacy-47") && !seen($("delivery-card")), "return to project board");
    expect(location.hash === "#agent-reports" && !asked.some(path => path.startsWith("POST /api/agent-reports")), "changes never post a decision");
    $("agent-scope-clear").click();
    expect(!seen($("agent-scope")) && picker.value === "all" && card(47) && card("legacy-47"), "all again");
    $("logout").click();
    await until(() => seen($("login-form")), "login");
    expect(asked.includes("POST /api/logout") && $("nav-agent-count").hidden && !seen($("logout")), "logged out");
    document.title = "BOARD_PASS";
  } catch (error) { document.title = "BOARD_FAIL " + error.message; }
})();
"""
# Every project on one page: the runs, batches and costs of all of them, one filter, and numbers that repeat between projects.
OVERVIEW_HTTP = r"""
const shop = 1498903305, base = 709_538 * 1e9, overviewFetch = window.fetch, called = [];
let missing = [];
class OverviewSource extends EventTarget { constructor() { super(); window.liveSource = this;
  setTimeout(() => this.dispatchEvent(new MessageEvent("hello", { data: JSON.stringify({ server_time: now }) })), 5); } close() {} }
OverviewSource.CLOSED = 2; window.EventSource = OverviewSource;
const inShop = { project: shop, project_id: String(shop), project_name: "Microbig" };
const inMain = { project_id: "legacy", project_name: "Nexora" };
const catalogue = [{ ...inMain, repo: "own/Nexora", stages: ["gd1", "gd2"], owner_decisions: false },
  { project_id: String(shop), project_name: "Microbig", repo: "PersonalProjectJob/microbig", stages: ["gd1", "gd2", "gd3"], owner_decisions: true }];
const oneRun = (id, minutes, more = {}) => ({ ...inMain, run_id: id, latest_run_id: id, round_count: 1, message_count: 2, image_count: 0, chat_id: -7, chat_label: "Nexora QA",
  created_at: now - minutes * 60, updated_at: now - minutes * 60, final_state: "READY", phase: "assistant_decide", activity_label: "GĐ1 · Phân loại (Trợ lý)",
  provider: "codex", model: "gpt-6.3-astra", model_calls: 2, tool_calls: 0, latency_ms: 4200, tokens_in: 900, tokens_out: 80,
  cost_estimate: { cost_usd: 0.0104, billing_mode: "oauth_equivalent", billing_label: "Quy đổi API" }, ...more });
const shopRun = (number, minutes, more = {}) => oneRun(base + number, minutes, { ...inShop, chat_id: -1005964032909, chat_label: "Microbig-DEV", ...more });
const allRuns = [oneRun(812, 3), shopRun(41, 6, { ticket_ref: "https://github.com/PersonalProjectJob/microbig/issues/90" }), oneRun(811, 9, { final_state: "HOLD" }), shopRun(40, 15)];
const allBatches = [["m-1", 0.1, "Khách báo không in được bill"], ["n-1", 0.4, "Đổi giờ mở cửa ngày lễ"], ["m-2", 30, "Ảnh menu bị lệch trên iPhone"]].map(([batch_id, hours, preview]) => ({
  ...inMain, batch_id, chat_id: -7, chat_label: "Nexora QA", ...(batch_id[0] === "m" ? { ...inShop, chat_id: -1005964032909, chat_label: "Microbig-DEV" } : {}),
  started_at: now - hours * 3600, status: "finished", message_count: 2, sender: "Khách A", preview, results: { issue: 2 }, tickets: [90] }));
const usage = (turns, input, usd, more = {}) => ({ turns, model_turns: turns, zero_token_turns: 0, tokens_in: input, cache_hit_tokens: input / 2, tokens_out: input / 20,
  reasoning_tokens: 0, cost_usd: usd, api_cost_usd: 0, oauth_equivalent_usd: usd, cache_hit_rate: 50, avg_cost_usd: usd / turns, ...more });
const costsOf = (project, stage) => {
  const rows = [["legacy", "gd1", 320, 4.2e6, 9.8], ["legacy", "gd2", 21, 9.1e6, 22.4], [String(shop), "gd1", 64, 8e5, 1.9], [String(shop), "gd2", 9, 5.2e6, 13.1],
    [String(shop), "gd3", 7, 8.4e6, 19.6]].filter(row => (!project || row[0] === project) && (stage === "all" || row[1] === stage));
  const sum = (some, at) => some.reduce((total, row) => total + row[at], 0), of = some => usage(sum(some, 2), sum(some, 3), sum(some, 4));
  const names = { gd1: "GĐ1 · Phân loại & Tiếp nhận", gd2: "GĐ2 · Tái hiện QA", gd3: "GĐ3 · Sửa mã & kiểm tra" };
  const group = at => [...new Set(rows.map(row => row[at]))].map(key => [key, rows.filter(row => row[at] === key)]);
  const total = of(rows), who = id => id === "legacy" ? { project: null, ...inMain } : inShop;
  const ticket = (id, label, costs) => ({ ...who(id), ticket_key: id + label, ticket_label: label, ticket_url: "https://github.com/" + catalogue.find(entry => entry.project_id === id).repo + "/issues/" + label.slice(1), latest_ts: now - 900,
    latest_run_id: id === "legacy" ? 812 : base + 41, total_turns: 3, total_tokens_in: 2.1e6, total_cache_hit_tokens: 1e6, total_tokens_out: 4e4,
    total_cost_usd: costs.reduce((a, b) => a + b), ...Object.fromEntries(costs.flatMap((usd, i) => [["gd" + (i + 1) + "_turns", usd ? 1 : 0], ["gd" + (i + 1) + "_cost_usd", usd]])) });
  const tickets = [ticket(String(shop), "#90", [0.03, 1.42, 2.88]), ticket("legacy", "#90", [0.05, 0.97, null])].filter(row => !project || String(row.project ?? "legacy") === project);
  return { missing, summary: { ...total, stage, total_cost_usd: total.cost_usd, total_turns: total.turns, unknown_model_turns: 0, avg_cost_per_model_turn: total.avg_cost_usd },
    by_stage: Object.keys(names).filter(key => (stage === "all" || stage === key)
      && catalogue.some(entry => (!project || entry.project_id === project) && entry.stages.includes(key)))
      .map(key => ({ ...of(rows.filter(row => row[1] === key)), stage: key, stage_label: names[key] })),
    by_project: group(0).map(([key, some]) => ({ ...of(some), ...who(key), repo: key === "legacy" ? "own/nexora" : "PersonalProjectJob/microbig",
      ...Object.fromEntries(["gd1", "gd2", "gd3"].map(name => [name + "_cost_usd",
        catalogue.find(entry => entry.project_id === key).stages.includes(name) ? sum(some.filter(row => row[1] === name), 4) : null])) })),
    by_activity: group(1).map(([key, some]) => ({ ...of(some), activity_key: key, activity_label: names[key], stage: key })), by_ticket: tickets,
    ticket_totals: { ticket_count: tickets.length, total_cost_usd: 5.35, avg_cost_per_ticket: 2.67 }, by_model: [],
    recent_turns: project === "legacy" || !["all", "gd3"].includes(stage) ? [] : [{ ...inShop, id: "gd3:1", run_id: null, ts: now - 900, stage: "gd3", activity_label: "GĐ3 · Sửa mã", provider: "codex", model: "gpt-6.3-astra", model_calls: 1,
      latency_ms: 900000, final_state: "FAILED", ticket_ref: "PersonalProjectJob/microbig#90",
      ticket_label: "#90", ticket_url: "https://github.com/PersonalProjectJob/microbig/issues/90", tokens_in: 9e5, cache_hit_tokens: 6e5, tokens_out: 2e4, cost_usd: 2.88,
      billing_mode: "oauth_equivalent", billing_label: "Quy đổi API" }] };
};
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status }), url = new URL(path, "http://admin.test"), query = url.searchParams;
  called.push(path);
  if (url.pathname === "/api/projects") return reply(200, { complete: true, projects: catalogue });
  const chosen = row => !query.get("project") || String(row.project ?? "legacy") === query.get("project");
  const note = missing.length ? { missing } : {}, there = row => !missing.includes(row.project_name) && chosen(row);
  if (url.pathname === "/api/messages") {
    const rows = [...allBatches.map(row => ({ outcome: "issue", ...row })),
      ...allRuns.map(row => ({ ...row, started_at: row.created_at, preview: "Tin #" + row.run_id }))];
    const items = rows.filter(there).filter(row => (!query.get("q") || row.preview.includes(query.get("q")))
      && (!query.get("chat") || String(row.chat_id) === query.get("chat"))
      && (!query.get("result") || (query.get("result") === "hold-errors" ? row.has_error || row.final_state === "HOLD"
        : row.outcome === query.get("result")))).sort((a,b) => b.started_at - a.started_at);
    return reply(200, { items, next_before: null, ...note });
  }
  const one = /^\/api\/runs\/(\d+)$/.exec(url.pathname);
  if (one) return reply(200, { run: allRuns.find(run => run.run_id === Number(one[1])), inputs: [], steps: [] });
  if (url.pathname.startsWith("/api/batches/")) return reply(200, { batch: allBatches.find(row => row.batch_id === url.pathname.split("/").pop()), messages: [],
    cost_summary: { runs_count: 2, gd1_runs: 2, gd1_cost_usd: 0.03, gd1_tokens_in: 900, gd1_tokens_out: 80, gd2_tickets: ["#90"], gd2_cost_usd: 1.42, gd2_tokens_in: 6e5, gd2_tokens_out: 9e3,
      gd3_tickets: ["#90"], gd3_cost_usd: 2.88, gd3_tokens_in: 9e5, gd3_tokens_out: 2e4, total_cost_usd: 0.03, total_tokens_in: 900, total_tokens_out: 80, cache_hit_rate: 52, tokens_in: 900, tokens_out: 80 } });
  if (url.pathname === "/api/costs") return reply(200, costsOf(query.get("project"), query.get("stage")));
  return overviewFetch(path, options);
};
"""
MONITOR_FLOW = r"""
(async () => {
  const $ = id => document.getElementById(id), first = selector => document.querySelector(selector);
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { if (check()) return; await sleep(25); }
    throw new Error("timeout " + what);
  };
  const choose = id => {
    if (innerWidth < 768 && !document.body.classList.contains("sidebar-open")) $("sidebar-toggle").click();
    $("project-switcher-btn").click();
    first('#project-switcher-list [data-project-id="' + id + '"]').click();
  };
  const emit = (event, data) => liveSource.dispatchEvent(new MessageEvent(event, { data: JSON.stringify(data) }));
  try {
"""

OVERVIEW_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = node => Boolean(node?.getClientRects().length);
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const runs = () => [...document.querySelectorAll('#batches-list [data-key^="r/"] button')];
  const batches = () => [...document.querySelectorAll('#batches-list [data-key^="b/"] button')].map(node => node.title.split("#")[1]).join();
  const costs = () => [...$("costs-stage-rows").rows].map(row => row.cells[0].textContent.slice(0, 3)).join();
  const choose = name => { $("project-switcher-btn").click();
    [...document.querySelectorAll("#project-switcher-list [data-project-id]")].find(node => node.textContent.includes(name)).click(); };
  try {
    await until(() => batches() === "m-1,n-1,m-2", "batches of both projects " + batches());
    document.querySelector('#batches-list [data-key^="b/"] button').click();
    expect([...document.querySelectorAll('#batches-list [data-key^="b/"] .proj-tag')].map(node => node.textContent).join() === "Microbig,Nexora,Microbig", "names on the batches");
    await until(() => $("batch-kpis").textContent.includes("Chi phí ticket liên quan · GĐ3"), "related tickets");
    expect($("batch-kpis").querySelector("strong").textContent === "$0.0300" &&
      $("batch-kpis").textContent.includes("$1.42") && $("batch-kpis").textContent.includes("$2.88"), "batch is GĐ1 only");
    choose("Microbig");
    await until(() => batches() === "m-1,m-2", "one project " + batches());
    // The same choice holds on the next page, and the server does the filtering there.
    go("#runs");
    await until(() => runs().length === 2, "runs of one project");
    expect(called.some(path => path.startsWith("/api/messages?") && path.includes("project=" + shop)), "asked for the project");
    choose("Tất cả");
    await until(() => runs().length === 4, "both projects");
    expect(runs().map(node => node.parentElement.dataset.key).join() === ["r/812","r/"+(base+41),"r/811","r/"+(base+40)].join(), "order");
    runs()[1].click();
    await until(() => !$("run-detail").hidden && location.hash.startsWith("#messages/r/" + (base + 41)), "whole address");
    const selected = document.querySelector(".batch-item[aria-current=true]");
    const live = shopRun(42, 0, { created_at: now + 1, updated_at: now + 1 });
    allRuns.unshift(live);
    liveSource.dispatchEvent(new MessageEvent("run.created", { data: JSON.stringify(live) }));
    await until(() => !$("message-new").hidden, "new message");
    expect(runs()[1] === selected && selected.ariaCurrent === "true", "moved reader");
    $("message-new").click();
    await until(() => runs().length === 5 && $("message-new").hidden, "refresh");
    // Costs: three stages, a table of the projects, and a project chosen from it.
    go("#costs");
    await until(() => costs() === "GĐ1,GĐ2,GĐ3", "stages " + costs());
    expect(seen($("costs-project-card")) && $("costs-project-rows").rows.length === 2, "table of the projects");
    expect($("costs-ticket-rows").rows[0].textContent.includes("#90") && $("costs-ticket-rows").rows[0].textContent.includes("Microbig") &&
      $("costs-ticket-rows").rows[0].cells.length === 6, $("costs-ticket-rows").textContent);
    expect($("costs-turns-rows").textContent.includes("GĐ3 · Sửa mã Microbig"), $("costs-turns-rows").textContent);
    expect(document.documentElement.scrollWidth <= innerWidth, "width " + document.documentElement.scrollWidth);
    const small = innerWidth < 768 ? [...document.querySelectorAll("#costs-dashboard :is(button, input, select)")].filter(node => seen(node) && node.getBoundingClientRect().height < 43.5) : [];
    expect(!small.length, "touch target " + small.map(node => node.textContent));
    document.querySelector('[data-cost-stage="gd3"]').click();
    await until(() => costs() === "GĐ3", "only GĐ3 " + costs());
    document.querySelector('[data-cost-stage="all"]').click();
    await until(() => costs() === "GĐ1,GĐ2,GĐ3", "all stages again");
    [...$("costs-project-rows").querySelectorAll("button")].find(node => node.textContent === "Nexora").click();
    await until(() => costs() === "GĐ1,GĐ2" && $("costs-status").textContent.includes("Nexora"), "one project " + $("costs-status").textContent);
    expect($("costs-project-card").hidden && seen($("project-scope-pill")), "the filter shows on top");
    $("project-scope-clear").click();
    await until(() => costs() === "GĐ1,GĐ2,GĐ3", "every project again");
    // A database that is busy: its rows stay and the page says what is missing.
    go("#messages");
    await until(() => batches() === "m-1,n-1,m-2", "restore list");
    go("#costs");
    missing = ["Microbig"];
    $("costs-refresh").click();
    await until(() => $("costs-status").textContent.includes("Chưa đọc được dữ liệu của Microbig."), "missing in the costs");
    go("#batches");
    await until(() => $("messages-problem").textContent.includes("Microbig"), "missing in the batches");
    expect(batches() === "m-1,n-1,m-2", "rows kept " + batches());
    document.title = "OVERVIEW_PASS";
  } catch (error) { document.title = "OVERVIEW_FAIL " + error.message; }
})();
"""
# Dragging a card: what a drop does is said beforehand, nothing happens before deliberate confirmation, and the line of the Agent can be sorted.
DRAG_HTTP = r"""
reports.push(gd1(69, "Đổi giờ mở cửa", "waiting-gd2", 4, { gd2_state: "pending", line: { stage: "gd2", running: false } }),
  gd1(70, "Ảnh bìa bị mờ", "waiting-gd2", 3, { gd2_state: "pending", line: { stage: "gd2", running: false } }),
  gd1(71, "Thêm nút gọi", "waiting-gd2", 2, { gd2_state: "pending", line: { stage: "gd2", running: false } }));
reports.find(item => item.number === 65).line = { stage: "gd2", running: true };
Object.assign(reports.find(item => item.number === 67), { answerable: true, actions: ["refresh"] });
reports.push(gd1(72, "Chờ bạn merge", "review-ready", 3));
for (const row of reports) if (row.state !== "closed") Object.assign(row, { can_cancel: true, csrf_token: "b".repeat(64) });
Object.assign(reports.find(item => item.number === 64), { actions: ["approve", "reject"], answerable: true, csrf_token: "b".repeat(64) });
tickets.push({ ...tickets.find(item => item.number === 62), number: 72, title: "Chờ bạn merge", state: "merge_wait", actions: ["merge", "stop_ticket"], updated_at: iso(3),
  pr: [{ number: 12, url: "#", state: "open", head_sha: "d".repeat(40), base_sha: "e".repeat(40), merge_sha: null, tickets: [{ number: 72, revision: 1 }], differs: [] }] });
let order = [], refuse = 0; const posted = [], dragFetch = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (options.method === "POST" && path !== "/api/logout") posted.push([path, JSON.parse(options.body)]);
  if (path === "/api/agent-reports/order") {
    if (refuse) return reply(refuse, { error: "order_changed" });
    order = JSON.parse(options.body).order;
    return reply(200, { order });
  }
  if (path === "/api/agent-reports/72/decision" && posted.at(-1)[1].action === "cancel") {
    Object.assign(reports.find(row => row.number === 72), { state: "cancelling", can_cancel: false });
    return reply(202, { accepted: true });
  }
  if (path === "/api/agent-reports/64/decision") {
    if ("confirm_password" in posted.at(-1)[1]) return reply(400, { error: "bad_request" });
    Object.assign(reports.find(item => item.number === 64), { state: "queued", actions: [], answerable: false, line: { stage: "gd3", running: false } });
    return reply(202, { accepted: true });
  }
  const response = await dragFetch(path, options);
  return path === "/api/agent-reports" ? reply(200, { ...await response.json(), order, csrf_token: "b".repeat(64) }) : response;
};
"""
DRAG_START = r"""
(async () => {
  // Virtual time draws no frames: animations are finished by hand, and a dialog says itself that it was closed.
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const until = async (check, what) => {
    for (let i = 0; i < 160; i++) { const value = check(); if (value) return value; await sleep(25); }
    throw new Error("timeout " + (typeof what === "function" ? what() : what));
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), card = number => document.querySelector(`#delivery-view [data-key="card-1498903305-${number}"]`);
  const column = place => document.querySelector(`.board-column[data-place="${place}"]`);
  const line = () => [...document.querySelectorAll(".board-line")].map(list => [...list.querySelectorAll(".board-card b")].map(b => b.textContent).join()).join(" / ");
  const middle = node => { const box = node.getBoundingClientRect(); return [box.left + box.width / 2, box.top + Math.min(box.height / 2, 60)]; };
  const kind = innerWidth < 768 ? "touch" : "mouse";
  const fire = (type, node, [x, y], more = {}) => node.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, pointerId: 5,
    pointerType: kind, isPrimary: true, button: 0, ...more }));
  const lift = async number => {
    card(number).scrollIntoView({ block: "center" });
    const at = middle(card(number));
    fire("pointerdown", card(number), at);
    if (kind === "touch") await sleep(350);
    else fire("pointermove", document.body, [at[0] + 9, at[1] + 2]);
    expect(document.querySelector(".board-ghost") && document.querySelector(".is-dragging"), "lifted " + number);
    document.getAnimations().forEach(one => one.finish());
    return at;
  };
  const target = place => document.querySelector('.board-dock > [data-place="' + place + '"]') || column(place).querySelector(".board-drop");
  const drop = at => { fire("pointermove", document.body, at); fire("pointerup", document.body, at); };
  const clean = what => expect(!document.querySelector(".board-ghost, .board-dock, .board-drop, .is-dragging, [data-lifted], [data-dim]"), "left behind after " + what);
  const dialog = $("delivery-confirm"), cancel = () => { $("delivery-cancel").click(); dialog.dispatchEvent(new Event("close")); };
  addEventListener("close", event => { if (event.isTrusted) event.stopImmediatePropagation(); }, true); // it would come seconds late
  try {
    location.hash = "#agent-reports"; dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => card(64) && line(), "board");
"""
DRAG_FLOW = DRAG_START + r"""
    expect(line() === "#69,#70,#71" && column("work").textContent.includes("Việc kế tiếp"), "line " + line());
    // The columns say what a drop does.
    await lift(64);
    expect(target("confirm").textContent.includes("Duyệt, cho Agent sửa") && target("done").textContent.includes("Từ chối đề xuất")
      && target("work").textContent.includes("Trả lời") && target("cancel").textContent.includes("đóng issue"), "words");
    expect("dim" in column("ship").dataset && !column("ship").querySelector(".board-drop"), "no step to that column");
    const dock = document.querySelector(".board-dock"), board = document.querySelector(".board");
    expect(Boolean(dock) === (board.scrollWidth > board.clientWidth + 1), "bar when targets are out of view");
    if (dock) expect(dock.children.length === 4 && dock.getBoundingClientRect().bottom <= innerHeight + 1 && dock.getBoundingClientRect().top >= 0, "bar in view");
    // Escape, a drop elsewhere and a short touch change nothing.
    dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    clean("escape");
    if (kind === "touch") {
      const at = await lift(64);
      fire("pointerup", document.body, at);
      clean("hold without dragging");
    }
    await lift(64); drop([2, 2]); clean("outside");
    await sleep(300);
    expect(!dialog.open && !posted.length && column("mine").contains(card(64)) && location.hash === "#agent-reports", "nothing happened");
    // A drop asks, with the proposal at hand; Cancel puts the card back.
    await lift(64); let to = middle(target("confirm"));
    fire("pointermove", document.body, to);
    expect("over" in target("confirm").dataset, "target marked");
    drop(to); clean("drop");
    await until(() => dialog.open, "dialog");
    expect(column("confirm").contains(card(64)) && card(64).textContent.includes("Chờ bạn xác nhận"), "card waits in its new column");
    expect($("delivery-confirm-title").textContent === "Duyệt đề xuất · #64" && dialog.textContent.includes("Giữ khung 4:3.") && dialog.textContent.includes("Agent sẽ làm"), dialog.textContent);
    expect(dialog.getBoundingClientRect().width <= innerWidth && !posted.length, "nothing sent yet");
    cancel();
    await until(() => !dialog.open && column("mine").contains(card(64)), () => "back " + [dialog.open, card(64)?.textContent, document.activeElement.outerHTML.slice(0, 80), $("delivery-view").textContent.slice(0, 200)]);
    await until(() => document.activeElement === card(64), "focus back");
    // Confirming the preview sends the scoped revision using only the signed-in session.
    await lift(64); drop(middle(target("confirm")));
    await until(() => dialog.open, "dialog again");
    const send = async () => {
      expect($("delivery-confirm-password").disabled && $("delivery-confirm-ask").hidden, "no ticket password");
      $("delivery-ok").click(); await sleep(150);
      if (!dialog.open) dialog.dispatchEvent(new Event("close"));
    };
    await send();
    await until(() => !dialog.open && line() === "#64 / #69,#70,#71", () => "approved " + [line(), dialog.open, card(64)?.textContent, JSON.stringify(posted), dialog.textContent.slice(-120)]);
    const [path, body] = posted.at(-1);
    expect(path === "/api/agent-reports/64/decision" && body.action === "approve" && body.revision === rev && !("note" in body), JSON.stringify(body));
    expect($("delivery-view").textContent.includes("Đã duyệt #64"), "said so");
    // A command of GĐ3 takes the same way; what is not possible now says why.
    await lift(72); drop(middle(target("ship")));
    await until(() => dialog.open, "merge dialog");
    expect($("delivery-confirm-title").textContent === "Merge vào main · #72" && dialog.textContent.includes("Squash vào main"), dialog.textContent);
    cancel();
    await until(() => !dialog.open, "closed");
    // The line of the Agent: up by hand, back with Undo, by keyboard in the menu.
    posted.length = 0;
    await lift(71);
    const first = middle(card(69));
    fire("pointermove", document.body, [first[0], first[1]]); await sleep(200);
    drop([middle(card(69))[0], card(69).getBoundingClientRect().top - 30]);
    await until(() => line() === "#64 / #71,#69,#70", () => "sorted " + line()); clean("sorting");
    expect(JSON.stringify(posted[0]) === JSON.stringify(["/api/agent-reports/order", { order: [71, 69, 70, 64], seen: [] }]), JSON.stringify(posted));
    await until(() => $("delivery-view").querySelector('.delivery-toast[data-tone="ok"]')?.textContent.includes("#71 là việc kế tiếp của Agent."), "confirmed order");
    [...document.querySelectorAll("#delivery-view button")].find(b => b.textContent === "Hoàn tác").click();
    await until(() => line() === "#64 / #69,#70,#71" && posted.length === 2, () => "undone " + line() + JSON.stringify(posted) + $("delivery-view").textContent.slice(0, 90));
    expect(JSON.stringify(posted[1][1]) === JSON.stringify({ order: [], seen: [71, 69, 70, 64] }), JSON.stringify(posted[1]));
    const menu = number => document.querySelector(`[data-key="more-1498903305-${number}"]`);
    menu(70).click();
    const entry = [...menu(70).nextElementSibling.children].find(b => b.textContent === "Lên một bậc");
    expect(document.activeElement.closest(".row-menu") && entry && !entry.disabled, "menu");
    entry.click();
    await until(() => line() === "#64 / #70,#69,#71", () => "menu sorts " + line());
    expect(document.activeElement === menu(70), "focus stays with the card");
    // Another page was faster: the board shows the order of the server again.
    refuse = 409; order = [71];
    menu(71).click(); [...menu(71).nextElementSibling.children].find(b => b.textContent === "Lên một bậc").click();
    await until(() => $("delivery-view").textContent.includes("Hàng chờ vừa đổi ở nơi khác") && line() === "#64 / #71,#69,#70", () => "refused " + line());
    expect($("delivery-view").querySelector('.delivery-toast[data-tone="danger"][role="alert"]') && !document.querySelector('[data-key="board-undo"]'), "failed order");
    // The step is in the menu too.
    menu(72).click();
    const choices = menu(72).nextElementSibling;
    expect(choices.querySelectorAll('[data-operation="merge"]').length === 1 && choices.textContent.includes("PR và triển khai · Merge vào main"), "one merge");
    choices.querySelector('[data-operation="merge"]').click();
    await until(() => dialog.open, "dialog from the menu");
    cancel();
    await until(() => !dialog.open, "closed again");
    // A written answer and refresh lead to the same column. A drop must let the Owner choose.
    await lift(67); drop(middle(target("work")));
    const choose = await until(() => document.querySelector(".board-menu[open]"), "choice after drop");
    expect(!dialog.open && choose.querySelector('[data-operation="answer"]'), "answer also available");
    choose.querySelector('[data-operation="refresh"]').click();
    await until(() => dialog.open, "refresh dialog");
    expect($("delivery-confirm-title").textContent === "Phân tích lại · #67", "same action as on the target");
    cancel();
    await until(() => !dialog.open, "closed after refresh");
    posted.length = 0;
    await lift(72); drop(middle(target("cancel")));
    await until(() => dialog.open, "cancel dialog");
    expect(!posted.length && dialog.textContent.includes("đóng issue trên GitHub") && dialog.textContent.includes("Tin nhắn GĐ1")
      && dialog.textContent.includes("vẫn mở") && dialog.textContent.includes("không được merge"), dialog.textContent);
    cancel();
    await until(() => column("mine").contains(card(72)) && !posted.length, "cancel dismissed");
    await lift(72); drop(middle(target("cancel")));
    await until(() => dialog.open, "cancel again");
    await send();
    await until(() => column("cancel").contains(card(72)) && card(72).textContent.includes("Đang hủy"), "cancel requested");
    expect(JSON.stringify(posted) === JSON.stringify([["/api/agent-reports/72/decision", { action: "cancel" }]])
      && !menu(72) && !document.querySelector('[data-key="board-undo"]'), "one permanent ticket decision " + JSON.stringify(posted));
    if (kind === "touch") {
      const at = middle(card(69));
      fire("pointerdown", card(69), at); fire("pointermove", document.body, [at[0], at[1] - 30]); await sleep(400);
      expect(!document.querySelector(".board-ghost"), "a finger that moves at once scrolls");
      fire("pointerup", document.body, at);
    }
    // A plain press still opens the ticket.
    fire("pointerdown", card(69), middle(card(69))); fire("pointerup", document.body, middle(card(69))); await sleep(20); card(69).click();
    await until(() => location.hash === "#agent-reports/1498903305/69", "opens");
    document.title = "DRAG_PASS";
  } catch (error) { document.title = "DRAG_FAIL " + error.message; }
})();
"""
# Each ticket has its own revision, CSRF token and response, even in one selection.
GROUP_HTTP = r"""
const proposal = reports.find(row => row.number === 64);
for (const number of [73, 74]) reports.push({ ...proposal, number, title: "Sửa mẫu " + number,
  revision: String(number).repeat(32), csrf_token: String(number + 1).repeat(32) });
reports.push(gd1(79, "Đợi sửa mã", "queued", 2, { can_cancel: true, line: { stage: "gd3", running: false } }));
tickets.push({ ...tickets.find(row => row.number === 61), number: 81, revision: 3, title: "Phản hồi khác" },
  { ...tickets.find(row => row.number === 72), number: 82, title: "Dùng chung PR" });
const groupFetch = window.fetch;
let wrongProject = false, rejected = 0, writing = false;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (wrongProject && path === "/api/agent-reports/73") return reply(200, { ...proposal, number: 73, project_id: "legacy" });
  if (path.endsWith("/decision") || path === "/api/delivery/commands") {
    const body = JSON.parse(options.body), number = body.ticket || Number(path.split("/")[3]);
    const row = reports.find(row => row.number === number);
    posted.push([path, body, options.headers["X-CSRF-Token"]]);
    if (writing || number === rejected) return reply(409, { error: "report_changed" });
    if ("confirm_password" in body) return reply(400, { error: "bad_request" });
    writing = true;
    await new Promise(resolve => setTimeout(resolve, 20));
    writing = false;
    if (row) Object.assign(row, { state: body.action === "cancel" ? "cancelling" : "queued", actions: [], answerable: false,
      line: body.action === "cancel" ? null : { stage: "gd3", running: false } });
    return reply(202, { accepted: true });
  }
  return groupFetch(path, options);
};
"""
GROUP_FLOW = DRAG_START + r"""
    const select = () => document.querySelector('[data-key="board-select"]');
    const actions = () => document.querySelector('[data-key="board-actions"]');
    const press = number => card(number).getAttribute("aria-pressed");
    const escape = () => dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    const send = async () => {
      expect($("delivery-confirm-password").disabled, "every ticket keeps its own approval");
      $("delivery-ok").click(); await sleep(180);
      if (!dialog.open) dialog.dispatchEvent(new Event("close"));
    };
    const pick = (...numbers) => {
      select().click();
      for (const number of numbers) card(number).click();
      expect(numbers.every(number => press(number) === "true"), "picked " + numbers.join());
    };
    const choose = action => {
      actions().click();
      const menu = document.querySelector(".board-menu[open]");
      expect(menu && menu.querySelector('[data-operation="' + action + '"]:enabled'), "choice " + action);
      menu.querySelector('[data-operation="' + action + '"]').click();
    };
    const drag = async (number, where) => {
      await lift(number);
      expect(document.querySelectorAll("[data-lifted]").length === 2 && document.querySelector(".board-drag-count").textContent === "2 thẻ", "group lifted");
      drop(middle(target(where))); clean("group drop"); await sleep(25);
    };
    card(64).dispatchEvent(new MouseEvent("click", { ctrlKey: true, bubbles: true }));
    expect(press(64) === "true" && press(69) === "false" && card(66).disabled, "shortcut and closed ticket");
    expect(document.querySelector('[data-key="card-legacy-47"]').disabled, "same number in a read-only project");
    card(64).click(); expect(press(64) === "false" && !actions(), "untick");
    escape(); expect(press(64) === null, "escape selection");
    pick(64, 61);
    expect(!card(64).parentElement.dataset.drag && !card(61).parentElement.dataset.drag
      && document.querySelector(".board-tools").textContent.includes("Không có thao tác chung"), "no guessed action for Xong");
    select().click();
    pick(64, 72);
    await lift(72);
    expect(!target("confirm") && !target("ship") && target("cancel"), "only a shared action");
    escape(); clean("escape group");
    expect(press(64) === "true" && press(72) === "true", "keep selection after drag cancelled");
    await drag(64, "cancel");
    await until(() => dialog.open, "cancel group");
    expect(!posted.length && dialog.textContent.includes("đóng issue trên GitHub") && dialog.querySelectorAll(".board-review").length === 2, "preview group");
    cancel();
    expect([64, 72].every(n => column("mine").contains(card(n)) && press(n) === "true") && !posted.length, "both restored");
    select().click();
    // Two non-adjacent cards are inserted in the order of the Agent, not click order.
    pick(71, 69);
    await lift(71);
    card(70).scrollIntoView({ block: "center" });
    const box = card(70).getBoundingClientRect();
    const before = [box.left + 25, box.top + 3];
    fire("pointermove", document.body, before);
    expect(document.querySelector('[data-insert="before"]')?.contains(card(70)) &&
      getComputedStyle(document.querySelector(".board-ghost .board-card")).visibility === "hidden", "insertion line not covered");
    drop(before); await sleep(120);
    await until(() => line() === "#79 / #69,#71,#70", () => "group queue " + line() + JSON.stringify(posted));
    expect(posted.length === 1 && posted[0][1].order.join() === "69,71,70,79", "one order");
    document.querySelector('[data-key="board-undo"]').click(); await sleep(100);
    expect(line() === "#79 / #69,#70,#71", "undo group " + line());
    posted.length = 0;
    pick(69, 71);
    const origin = await lift(71);
    order = [70, 69, 71, 79];
    document.dispatchEvent(new Event("visibilitychange")); await sleep(120);
    card(70).scrollIntoView({ block: "center" });
    const other = card(70).getBoundingClientRect();
    // Use a real move, even when centering the column brought the target under the finger.
    drop([other.left + 25, other.top + (Math.abs(other.top + 3 - origin[1]) < 7 ? 24 : 3)]);
    expect(!posted.length && line() === "#79 / #70,#69,#71" && $("delivery-view").textContent.includes("Hãy chọn lại vị trí."), "stale insertion");
    await sleep(25);
    choose("first");
    await until(() => posted.length && line() === "#79 / #69,#71,#70", "group menu above other tickets");
    expect(posted[0][1].seen.join() === "70,69,71,79" && posted[0][1].order.join() === "69,71,70,79", "queue seen");
    await sleep(120); posted.length = 0;
    pick(64, 73);
    wrongProject = true;
    await drag(73, "confirm");
    await until(() => $("delivery-view").textContent.includes("Không tải được #73"), "wrong project");
    expect(!dialog.open && !posted.length && column("mine").contains(card(64)), "no partial preview");
    wrongProject = false;
    choose("approve");
    await until(() => dialog.open, "guard every proposal");
    const changed = reports.find(row => row.number === 73);
    changed.revision = "c".repeat(64); changed.title = "Đã cập nhật";
    document.dispatchEvent(new Event("visibilitychange"));
    await until(() => card(73).textContent.includes("Đã cập nhật"), "new data during review");
    await send();
    expect(dialog.open && $("delivery-ok").disabled && !posted.length && dialog.textContent.includes("#73"), "preflight before first write");
    cancel();
    changed.revision = "73".repeat(32); changed.title = "Bản mới";
    document.dispatchEvent(new Event("visibilitychange"));
    await until(() => card(73).textContent.includes("Bản mới") && press(64) === "true", "selection survived refresh");
    choose("answer");
    await until(() => dialog.open, "separate answers");
    const fields = [...dialog.querySelectorAll("textarea")];
    expect(fields.length === 2 && fields[0].id !== fields[1].id && fields.every(field => field.labels.length), "answer IDs");
    cancel();
    await drag(64, "confirm");
    await until(() => dialog.open && [64, 73].every(n => column("confirm").contains(card(n))), "confirm group");
    expect(dialog.textContent.includes("Ticket #64") && dialog.textContent.includes("Ticket #73") && !posted.length, "both proposals");
    await send();
    await until(() => !dialog.open && press(64) === null, "both approved");
    expect(posted.length === 2 && posted[0][0].endsWith("/64/decision") && !("confirm_password" in posted[0][1]) &&
      posted[0][1].revision === rev && posted[0][2] === "b".repeat(64) && posted[1][0].endsWith("/73/decision") &&
      !("confirm_password" in posted[1][1]) && posted[1][1].revision === "73".repeat(32) && posted[1][2] === "74".repeat(32)
      && posted.every(([, body]) => body.action === "approve"), "individual checks " + JSON.stringify(posted));
    posted.length = 0;
    pick(72, 82); choose("merge");
    await until(() => dialog.open, "shared pull");
    await send();
    expect(dialog.open && dialog.textContent.includes("PR #12 trùng") && !posted.length, "reject duplicate pull");
    cancel(); select().click();
    pick(61, 81); await drag(61, "done");
    const menu = await until(() => document.querySelector(".board-menu[open]"), "explicit choice");
    expect(!dialog.open && menu.querySelector('[data-operation="skip"]') && !posted.length, "no guessed reply");
    menu.querySelector('[data-operation="skip"]').click();
    await until(() => dialog.open, "skip confirmation");
    const reasons = [...dialog.querySelectorAll("textarea")];
    reasons[0].value = "Một"; reasons[1].value = "Hai";
    await send();
    expect(!dialog.open && posted.length === 2 && posted.every(([path, body]) => path === "/api/delivery/commands" && body.action === "skip")
      && posted[0][1].payload.note === "Một" && posted[1][1].payload.note === "Hai" && posted[1][1].revision === 3, "independent commands " + JSON.stringify(posted));
    posted.length = 0;
    pick(69, 70, 71);
    rejected = 70;
    choose("cancel");
    await until(() => dialog.open, "partial cancellation");
    await send();
    expect(dialog.open && posted.length === 2 && posted[0][0].endsWith("/69/decision") && posted[1][0].endsWith("/70/decision") &&
      posted.every(([, body]) => body.action === "cancel" && !("revision" in body)) && $("delivery-ok").disabled
      && dialog.textContent.includes("1/3 thẻ (#69)") && dialog.textContent.includes("Dừng ở #70") && !dialog.textContent.includes("Chưa ghi nhận gì"),
      "stop after refusal " + JSON.stringify(posted));
    cancel();
    expect(column("cancel").contains(card(69)) && [70, 71].every(n => column("work").contains(card(n))), "only accepted card moved");
    pick(70, 71);
    $("board-project").value = "legacy"; $("board-project").dispatchEvent(new Event("change", { bubbles: true }));
    await until(() => !select() && !card(70), "read-only scope");
    $("board-project").value = "all"; $("board-project").dispatchEvent(new Event("change", { bubbles: true }));
    await until(() => card(70) && press(70) === null && !actions(), "selection cleared on project change");
    pick(70, 71);
    Object.assign(reports.find(row => row.number === 71), { state: "closed", can_cancel: false, line: null });
    document.dispatchEvent(new Event("visibilitychange"));
    await until(() => press(70) === null && !actions() && $("delivery-view").textContent.includes("Hãy chọn lại nhóm"), "stale group discarded");
    expect(document.documentElement.scrollWidth <= innerWidth && posted.length === 2, "no overflow or extra write");
    document.title = "GROUP_PASS";
  } catch (error) { document.title = "GROUP_FAIL " + error.message; }
})();
"""
# Long independent lines. A new heartbeat and the start of one job force a redraw.
BOARD_SCROLL_HTTP = r"""
for (let i = 0; i < 14; i++) {
  reports.push(gd1(100 + i, "Giữ bộ lọc khi xem lại báo cáo", "queued", i + 1, { can_cancel: true, line: { stage: "gd3", running: false } }));
  reports.push(gd1(200 + i, "Xem nhanh lịch hẹn trong ngày", "waiting-gd2", i + 1, { can_cancel: true, line: { stage: "gd2", running: false } }));
}
reports.push(gd1(90, "Bỏ trường địa chỉ thứ hai", "cancelled", 5),
  gd1(91, "Gộp nút tải báo cáo", "executing", 1, { can_cancel: true, line: { stage: "gd3", running: false } }));
tickets.push(gd3(81, "Chờ tạo PR", "pr_pending", 5, 2, { actions: ["create_pr"] }),
  gd3(82, "Đổi head", "approval_void", 5, 2, { actions: ["approve_head"], pr: [{ state: "open" }] }));
tickets.find(item => item.number === 61).actions = ["approve_send"];
tickets.find(item => item.number === 68).actions = ["approve_patch"];
const longFetch = window.fetch;
window.fetch = async (path, options) => {
  const response = await longFetch(path, options);
  if (path !== "/api/delivery") return response;
  const data = await response.json();
  data.overview.heartbeat_at = Math.floor(now);
  data.overview.capabilities.github_write = true;
  return new Response(JSON.stringify(data));
};
"""
BOARD_SCROLL_FLOW = r"""
(async () => {
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const until = async (check, name) => {
    for (let i = 0; i < 200; i++) { if (check()) return; await new Promise(resolve => setTimeout(resolve, 25)); }
    throw new Error("timeout " + name);
  };
  const find = selector => document.querySelector(selector);
  const board = () => find(".board"), column = place => find('.board-column[data-place="' + place + '"]');
  const stack = place => column(place).querySelector(".board-stack");
  const key = (button, value) => button.dispatchEvent(new KeyboardEvent("keydown", { key: value, bubbles: true, cancelable: true }));
  const trigger = id => find('[data-key="more-1498903305-' + id + '"]');
  const status = place => find('[data-key="status-' + place + '"]');
  const selected = place => status(place).getAttribute("aria-current") === "true";
  const jump = place => {
    status(place).click();
    const rect = column(place).getBoundingClientRect(), view = board().getBoundingClientRect();
    expect(rect.left >= view.left - 1 && rect.right <= view.right + 1 && selected(place), "in view " + place);
  };
  try {
    location.hash = "#agent-reports"; dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => trigger(100), "long board");
    expect(document.documentElement.scrollWidth <= innerWidth && board().scrollWidth > board().clientWidth, "only the board scrolls");
    expect(getComputedStyle(board()).scrollSnapType.includes("x"), "snap");
    if (innerWidth <= 390) expect(Math.abs(column("mine").offsetWidth / board().clientWidth - .86) < .01, "next column peeks");
    expect(status("confirm").textContent.includes("15") && status("cancel").textContent.includes("1"), "counts");
    expect(column("confirm").textContent.includes("Chờ sửa mã") && !column("work").textContent.includes("Chờ sửa mã"), "right queue");
    expect(column("ship").textContent.includes("Chưa rõ kết quả merge."), "locked on the card");
    for (const [id, step] of [[64, "approve"], [68, "approve_patch"], [81, "create_pr"], [82, "approve_head"], [72, "merge"], [61, "approve_send"]]) {
      const choices = trigger(id).nextElementSibling.querySelectorAll('[data-operation="' + step + '"]');
      expect(choices.length === 1 && !choices[0].disabled && choices[0].textContent.startsWith((id === 64 ? "Đã xác nhận" : id === 61 ? "Xong" : "PR và triển khai") + " · "), "one approval " + step);
    }
    expect(!trigger(67).nextElementSibling.textContent.includes("Đã xác nhận"), "no approval for refresh");
    jump("confirm");
    stack("confirm").scrollTop = 150;
    jump("work");
    stack("work").scrollTop = 220;
    const left = board().scrollLeft, first = board();
    expect(left > 0 && stack("work").scrollTop === 220 && stack("confirm").scrollTop === 150, "independent scroll");
    reports.find(row => row.number === 91).line.running = true;
    document.dispatchEvent(new Event("visibilitychange"));
    await until(() => board() !== first && column("work").textContent.includes("#91"), "agent started");
    expect(board().scrollLeft === left && selected("work") && stack("work").scrollTop === 220
      && stack("confirm").scrollTop === 150, "positions on redraw");
    // Let Chromium settle the restored scroll snap before the next keyboard gesture.
    await new Promise(resolve => setTimeout(resolve, 250));
    key(status("work"), "End");
    expect(selected("cancel") && document.activeElement === status("cancel") && column("cancel").textContent.includes("#90"), "end");
    key(status("cancel"), "Home"); key(status("mine"), "ArrowRight");
    expect(selected("confirm") && document.activeElement === status("confirm"), "keyboard");
    trigger(101).click();
    document.getAnimations().forEach(animation => animation.finish());
    const menu = find(".board-menu[open]"), box = menu.getBoundingClientRect();
    expect(menu.textContent.includes("Chuyển trạng thái") && menu.textContent.includes("Thứ tự trong hàng chờ"), "groups");
    expect(box.top >= 0 && box.bottom <= innerHeight + 1 && box.left >= 0 && box.right <= innerWidth + 1, "menu fits");
    if (innerWidth <= 390) expect(box.bottom >= innerHeight - 1 && [...menu.querySelectorAll("button")].every(button =>
      button.getBoundingClientRect().height >= 43.5), "sheet at the bottom with touch targets");
    key(document.activeElement, "Escape");
    expect(!menu.open && document.activeElement === trigger(101), "escape restores focus");
    trigger(101).click();
    menu.dispatchEvent(new MouseEvent("click", { bubbles: true, clientX: 1, clientY: 1 }));
    expect(!menu.open && document.activeElement === trigger(101), "backdrop restores focus");
    jump("ship");
    trigger(62).click();
    const locked = find('.board-menu[open] [data-operation="cancel"]');
    expect(locked.disabled && locked.textContent.includes("Chưa rõ kết quả merge."), "locked in menu");
    key(document.activeElement, "Escape");
    expect(!posted.length && document.documentElement.scrollWidth <= innerWidth, "no decision or page overflow");
    document.title = "SCROLL_PASS";
  } catch (error) { document.title = "SCROLL_FAIL " + error.message; }
})();
"""

MESSAGE_HTTP = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const inboxFetch = window.fetch;
const sampleMessages = [
  ["Minh Anh", "Ở màn hình thanh toán, bấm In hóa đơn nhưng máy không in."],
  ["Tuấn", "Mình thử lại trên hai máy tại quầy, cả hai đều gặp lỗi này."]
].map(([sender_name, text], i) => ({ sender_name, text, message_id: 121 + i, received_at: now - 120 + i * 20,
  chat_id: -1005964032909, decision: "issue", run_ids: [base + 43], issue_url: "https://github.com/PersonalProjectJob/microbig/issues/90",
  reply_id: 128 }));
Object.assign(allBatches[0], { started_at: now - 120, sender: sampleMessages[0].sender_name, preview: sampleMessages[0].text });
Object.assign(allBatches[1], { sender: "Thu Hà", outcome: "followup", tickets: [58] });
Object.assign(allBatches[2], { sender: "Khánh", outcome: "needs_human", tickets: [] });
const sampleRound = { run: shopRun(43, 2, { ticket_ref: "#90", ticket_url: sampleMessages[0].issue_url,
  rule_display: "R9 · Báo lỗi đủ dữ kiện · Nội dung khớp", decision_rule: "R9",
  proposal: [{ intent: "bug", message_ids: [121,122], title: "Không in được hóa đơn tại quầy" }],
  outcomes: [{message_ids: [121,122], final_state: "READY", rule: "R9"}] }), steps: [], inputs: sampleMessages, round_index: 1 };
const extra = [
  ["Hải", "Cảm ơn, mình đã nhận được rồi.", "skip"],
  ["Khánh", "Xem giúp mình tiến độ sửa lỗi hiển thị đơn hàng.", "reply"],
  ["Ngọc", "Màn hình đặt lịch bị trắng sau khi đăng nhập.", "error"],
  ["Tuấn", "Cần thêm bộ lọc theo ngày cho báo cáo.", "processing"]
];
window.fetch = async (path, options) => {
  const url = new URL(path, "http://admin.test");
  const reply = data => new Response(JSON.stringify(data));
  if (url.pathname === "/api/gd2/progress/90") return reply({ ...inShop,
    progress: { issue_number: 90, status: "running", last_detail: "Đang kiểm tra cách in hóa đơn." } });
  if (url.pathname === "/api/rounds/" + (base + 43)) return reply(sampleRound);
  if (url.pathname === "/api/runs/" + (base + 43)) return reply({ ...sampleRound, batch_id: "m-1", source_slot: 0 });
  const response = await inboxFetch(path, options);
  if (url.pathname === "/api/batches/m-1") return reply({ ...await response.json(), messages: sampleMessages });
  if (url.pathname === "/api/messages") {
    const data = await response.json();
    for (const row of data.items) {
      const info = extra[allRuns.findIndex(run => run.run_id === row.run_id)];
      if (info) [row.sender, row.preview, row.outcome] = info;
    }
    return reply(data);
  }
  return response;
};
"""
BATCHES_FLOW = MONITOR_FLOW + r"""
    const rows = () => [...$("batches-list").querySelectorAll(".batch-item")];
    await until(() => rows().length === 7, "initial rows");
    expect($("message-new").hidden && $("message-count").textContent === "7", "one count");
    expect(document.documentElement.scrollWidth <= innerWidth, "list overflow");
    const initial = location.hash;
    rows()[0].click();
    await until(() => first('#message-story a[href="#agent-reports/' + shop + '/90"]') &&
      $("message-story").textContent.includes("128") && $("message-story").textContent.includes("Không in"), "conclusion");
    expect(!$("message-tech").open && !$("batch-detail").innerText.includes("READY"), "technical data disclosed");
    expect($("batch-messages").children.length === 2 && !first("#batch-messages a button"), "inputs");
    if (innerWidth < 768) {
      expect(!$("batches-list").getClientRects().length && $("batch-detail").getClientRects().length, "detail step");
      expect($("choose-batch").getBoundingClientRect().height >= 44, "back target");
    }
    first("#message-tech > summary").click();
    expect($("message-tech").innerText.includes("READY") && first("#batch-rounds .round"), "technical record");
    expect(!first("#batch-rounds .steps") && first("#batch-rounds .round > .batch-note"), "compact missing steps");
    expect(document.documentElement.scrollWidth <= innerWidth, "detail overflow");
    first("#batch-rounds .batch-run-title a").click();
    await until(() => !$("run-detail").hidden && $("batch-messages").children.length === 2, "standalone thread");
    expect(rows()[0].ariaCurrent === "true", "source batch retained");
    history.back();
    await until(() => $("run-detail").hidden && first("#batch-rounds .round"), "back to batch");
    $("choose-batch").click();
    await until(() => location.hash === initial && $("batches-list").getClientRects().length, "list restored");
    $("batch-search").value = "iPhone";
    $("batch-search").dispatchEvent(new Event("input"));
    await until(() => rows().length === 1 && location.hash.includes("q=iPhone"), "server search");
    const search = location.hash;
    $("message-result").value = "issue";
    $("message-result").dispatchEvent(new Event("change"));
    await until(() => called.some(path => path.includes("result=issue")) && !rows().length, "no matches");
    history.back();
    await until(() => rows().length === 1 && location.hash === search && !$("message-result").value, "history");
    choose("legacy");
    await until(() => location.hash.includes("project=legacy"), "prior filter");
    location.hash = "#run-" + (base + 43);
    await until(() => location.hash.startsWith("#messages/b/0/m-1") && $("batch-messages").children.length === 2, "legacy run to batch");
    location.hash = "#rounds";
    await until(() => location.hash.startsWith("#messages?") && rows().length === 7, "rounds alias");
    location.hash = "#batches/m-1";
    await until(() => location.hash.startsWith("#messages/b/0/m-1"), "batch alias");
    document.title = "BATCHES_PASS";
  } catch (error) { document.title = "BATCHES_FAIL " + error.message; }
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
    expect(document.documentElement.scrollWidth <= innerWidth && box.left >= 0 && box.right <= innerWidth && box.width >= 280, id + " width " + box.left + " to " + box.right);
    expect($(id + "-pop").contains(top), id + " is covered by " + (top?.className || top?.tagName));
    const small = [...$(id + "-pop").querySelectorAll("button, input, [role=option]")].filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 43.5);
    expect(!small.length, id + " touch target " + small.map(n => n.className));
  };
  const bar = () => $("models-bar").hidden ? "" : $("models-bar-text").textContent;
  const confirm = password => { $("models-password").value = password; $("models-confirm-ok").click(); };
  const save = password => { $("models-save").click(); confirm(password); };
  const tryGroup = id => {
    $(id).click();
    if (!$("models-confirm").open || !$("models-password").disabled || !$("models-password").hidden
        || !$("models-confirm-list").children.length || !$("models-confirm-note").textContent.includes("hạn mức"))
      throw new Error("GĐ1 trial confirmation " + id);
    $("models-confirm-ok").click();
  };
"""
# The models of Microbig: Codex without a prefix, every other vendor by name. The server gets the ids unchanged.
MODELS_HTTP = r"""
const sent = [];
const one = (model, effort) => ({ model, effort });
const state = { configured: true, options: { "gpt-6.3-astra": ["low", "high"], "claude:claude-opus-5-6": ["low", "high"] }, catalog: "c".repeat(64), revision: "r".repeat(64),
  selected: { analysis: one("gpt-6.3-astra", "high"), execution: one("qwen:qwen4-coder", "medium") }, previous: null, check: null, shared: false, csrf_token: "b".repeat(64) };
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path !== "/api/agent-reports/models") return reply(404, {});
  if (options.method !== "POST") return reply(200, state);
  if (JSON.parse(options.body).confirm_password === "sai") return reply(401, { error: "reauth_failed" });
  sent.push(JSON.parse(options.body));
  Object.assign(state, { previous: state.selected, selected: sent[0].selected, shared: true, revision: "s".repeat(64),
    check: { state: "failed", selected: sent[0].selected, at: 1798095000, problem: "login", model: "claude:claude-opus-5-6" } });
  if (sent.length > 2) state.check = { state: "ok", selected: sent.at(-1).selected, only: sent.at(-1).only, at: 1798095000 };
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
    const spare = "mb-analysis-fallback", last = "mb-execution-fallback";
    expect(shown(spare) === "Không có, chờ hạn mức" && offered(spare) === "Không có, chờ hạn mức / gpt-6.3-astra | Codex / claude-opus-5-6 | Claude", offered(spare));
    expect($("mb-warning").textContent.includes("Chưa dùng chung") && !$("mb-adopt").hidden && $("mb-adopt").disabled, "one save makes it common");
    expect(!bar() && $("mb-check").disabled, "a quiet board has nothing to save, and a model that is gone cannot be tried");
    $("mb-execution").click();
    expect([...$("mb-execution-pop").querySelectorAll(".model-vendor")].map(b => b.title || b.textContent).join() === "Tất cả,Qwen,Codex,Claude", "one button per vendor");
    rows("mb-execution")[0].click();
    expect(shown("mb-execution").startsWith("qwen4-coder") && !bar(), "a model that is gone cannot be chosen");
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
    expect(bar() === "2 thay đổi chưa lưu trong 1 nhóm" && $("mb-execution").closest(".model-slot").innerText.includes("Đang dùng: Qwen · qwen4-coder · medium"), bar());
    pick(spare, "claude-opus-5-6"); shut(spare);
    expect($("models-save").disabled && bar().includes("GĐ2: dự phòng cần model của hãng khác"), "one quota for both " + bar());
    pick(spare, "gpt-6.3-astra"); slide(spare, 1); shut(spare);
    save("sai"); await until(() => $("models-confirm-error").textContent === "Sai mật khẩu Admin.", "wrong password");
    expect($("models-confirm-list").innerText.includes("Cấu hình cũ → Dùng chung dòng này"), "says what else changes");
    expect($("models-confirm-ok").textContent === "Lưu thay đổi" && $("models-confirm-note").innerText.includes("lưu trước") && $("models-password-note").innerText.includes("mật khẩu"), "scope and order");
    expect($("models-confirm").open && !$("models-password").value && shown("mb-analysis") === "claude-opus-5-6 | Claude · high" && sent.length === 0, "nothing is lost");
    confirm("x"); await until(() => bar() === "Đã lưu xong Phân tích và sửa lỗi. Xem kết quả chạy thử trong nhóm." && $("models-bar").dataset.tone === "need", "saved " + bar());
    expect(!$("models-confirm").open && $("models-save").hidden, "nothing left to save");
    const told = $("mb-result").textContent;
    expect($("mb-result").getAttribute("role") === "alert" && told === "Đã lưu. Chạy thử chưa thành công: Claude · claude-opus-5-6 đăng nhập hoặc khóa không được nhận, hãy kết nối lại.", told);
    expect(sent.map(body => body.action).join() === "save,check" && sent[1].revision === state.revision, "tried after it is saved");
    expect(!sent[0].only && sent[1].only.join() === "analysis,analysis_fallback,execution", "a slot without a model is not tried " + sent[1].only);
    slide(spare, 0); shut(spare); expect(shown(spare).endsWith("low"), shown(spare)); $("mb-check").click();
    expect($("models-confirm-list").innerText.includes("gpt-6.3-astra · low") && !$("models-confirm-list").innerText.includes("claude"), "names what is tried " + $("models-confirm-list").innerText);
    confirm("x"); await until(() => sent.length === 3 && $("mb-result").textContent.startsWith("Chạy thử thành công"), "tried one");
    expect(sent[2].only.join() === "analysis_fallback" && $("mb-result").textContent === "Chạy thử thành công · Dự phòng cho GĐ2 gpt-6.3-astra · low.", $("mb-result").textContent);
    expect(JSON.stringify(sent[0].selected) === JSON.stringify({ analysis: one("claude:claude-opus-5-6", "high"), execution: one("claude:claude-opus-5-6", "low"),
      analysis_fallback: one("gpt-6.3-astra", "high"), execution_fallback: null }), JSON.stringify(sent[0].selected));
    expect($("mb-adopt").hidden && !$("mb-warning").textContent.includes("Chưa dùng chung") && shown(last) === "Không có dự phòng", "common now");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "MODELS_PASS";
  } catch (error) { document.title = "MODELS_FAIL " + error.message; }
})();
"""
# Each project of the menu shows its three stages. A switch asks for the password and moves only when the server took it.
STAGES_HTTP = r"""
const stagePosts = [];
let stageProjects = { legacy: { gd2: true }, 7: { gd2: true, gd3: false } };
const stageList = { revision: "r", legacy_repo: "vlink/nexora", legacy_groups: [-1], wildcard: false, live_allowed: true, projects: [
  { id: 7, repo: "o/microbig", name: "Microbig", groups: [-2], titles: { "-2": "Microbig-DEV" }, mode: "live", running: true, custom: true, ops_chat_id: null, ops_title: "" },
  { id: 8, repo: "o/moi", name: "Dự án mới", groups: [-3], titles: { "-3": "Moi" }, mode: "shadow", running: true, custom: false, ops_chat_id: null, ops_title: "" }] };
const stageFetch = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/secrets/projects/list") return reply(200, stageList);
  if (path !== "/api/agent-reports/stages") return stageFetch(path, options);
  if (options.method !== "POST") return reply(200, { configured: true, projects: stageProjects, csrf_token: "b".repeat(64) });
  const { confirm_password: password, ...body } = JSON.parse(options.body);
  stagePosts.push({ ...body, csrf: options.headers["X-CSRF-Token"] });
  if (password !== "x") return reply(401, { error: "reauth_failed" });
  stageProjects = { ...stageProjects, [body.project]: { ...stageProjects[body.project], [body.stage]: body.on } };
  return reply(200, { projects: stageProjects });
};
"""
STAGES_FLOW = r"""
(async () => {
  const $ = id => document.getElementById(id);
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const line = id => document.querySelector(`.project-stages[data-project="${id}"]`);
  const read = id => [...line(id).children].map(item => item.innerText.replace(/\s+/g, " ").trim()).join(" / ");
  const send = password => { $("stages-password").value = password; $("stages-confirm-ok").click(); };
  try {
    await until(() => $("stage-7-gd2"), "switches");
    expect(read("legacy") === "GĐ1 · Đọc tin Ghi ticket thật / GĐ2 · Phân tích Đang bật / GĐ3 · Chưa có cho dự án này", read("legacy"));
    expect(read(7) === "GĐ1 · Đọc tin Ghi ticket thật / GĐ2 · Phân tích Đang bật / GĐ3 · Sửa lỗi Đang tắt", read(7));
    expect(read(8) === "GĐ1 · Đọc tin Thử nghiệm / GĐ2 · Chưa có cho dự án này / GĐ3 · Chưa có cho dự án này", read(8));
    expect($("stage-7-gd2").checked && !$("stage-7-gd3").checked && $("stage-7-gd2").getAttribute("aria-label") === "GĐ2 · Phân tích cho Microbig", "says which one");
    for (const input of document.querySelectorAll(".stage-switch")) expect(input.getBoundingClientRect().height >= 43.5, "touch target");
    $("stage-7-gd2").click();
    expect($("stages-confirm").open && $("stage-7-gd2").checked && document.activeElement === $("stages-password"), "asks first");
    expect($("stages-confirm-title").textContent === "Tắt GĐ2 · Phân tích cho Microbig" && $("stages-confirm-note").textContent.includes("vẫn làm xong"), $("stages-confirm-title").textContent);
    $("stages-confirm-ok").click(); expect(!stagePosts.length, "not without a password");
    send("sai"); await until(() => $("stages-confirm-error").textContent === "Sai mật khẩu Admin.", "refused");
    expect($("stages-confirm").open && !$("stages-password").value && $("stage-7-gd2").checked, "nothing moved");
    send("x"); await until(() => !$("stages-confirm").open && !$("stage-7-gd2").checked, "off");
    expect(JSON.stringify(stagePosts.at(-1)) === JSON.stringify({ project: "7", stage: "gd2", on: false, csrf: "b".repeat(64) }), JSON.stringify(stagePosts.at(-1)));
    expect(document.activeElement === $("stage-7-gd2") && $("project-status").textContent === "Đã tắt GĐ2 · Phân tích cho Microbig.", $("project-status").textContent);
    expect($("stage-legacy-gd2").checked, "the other project goes on");
    $("stage-7-gd3").click(); expect($("stages-confirm-ok").textContent === "Bật" && $("stages-confirm-note").textContent.includes("đã duyệt khi Agent sẵn sàng"), "on"); $("stages-confirm-cancel").click();
    expect(!$("stages-confirm").open && !$("stage-7-gd3").checked && stagePosts.length === 2, "cancel");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "STAGES_PASS";
  } catch (error) { document.title = "STAGES_FAIL " + error.message; }
})();
"""
# Codex ran out of quota: the Owner may name any connected provider, for messages and for pictures on their own.
LIMITS_HTTP = r"""
sessionStorage.clear();
const lmName = "assistant-limits", lmFlash = { connection: "deepseek", model: "deepseek-flash", effort: null };
wfStates[lmName] = { pair: { primary: lmFlash, fallback: null }, ref: "3".repeat(64), staged: false,
  allowed: { primary: ["deepseek", "app_server", "vendor"], fallback: PICTURES ? ["deepseek", "app_server", "vendor"] : [] } };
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
  const text = "assistant-limits-primary", picture = "assistant-limits-fallback", result = () => $(lmName + "-result").textContent.replace("Dự phòng: ", "");
  const told = () => JSON.parse(wfPosts.at(-1).body.value);
  try {
    await until(() => $(text) && !$(text).disabled && shown(text) === "DeepSeek Flash | DeepSeek · khóa của bot", "card");
    await until(() => $("mb-analysis") && shown("mb-analysis").startsWith("gpt"), "models");
    if (!PICTURES) {
      expect($(picture).disabled && shown(picture) === "Chờ model chính" && $(picture).closest(".model-slot").innerText.includes("Cấu hình máy chủ chưa cho phép"), "says why");
      $(picture).click(); expect($(picture + "-pop").hidden, "stays closed");
      document.title = "LIMITS_PASS"; return;
    }
    expect(offered(text) === "Chờ model chính / DeepSeek Flash | DeepSeek · khóa của bot / gpt-6.3-astra | Codex / gemini-4-neon | Antigravity / claude-opus-5-6 | Claude", offered(text));
    expect(offered(picture).startsWith("Chờ model chính / DeepSeek Flash Vision | DeepSeek"), offered(picture));
    pick(picture, "gpt-6.3-astra"); shut(picture);
    expect($("models-save").disabled && bar().includes("cần model của hãng khác"), "Codex cannot help Codex " + bar());
    pick(picture, "gemini-4-neon"); expect(shown(picture) === "gemini-4-neon | Antigravity · low", shown(picture));
    slide(picture, 2); expect(shown(picture) === "gemini-4-neon | Antigravity · high", shown(picture)); shut(picture);
    expect(document.activeElement === $(picture), "focus returns");
    pick(text, "claude-opus-5-6"); shut(text);
    tryGroup("assistant-models-check");
    await until(() => result() === "Chạy thử thành công. Chưa lưu.", "checked");
    expect(!$("assistant-models-result").textContent && !wfPosts.some(post => post.name === wfAssistant) && document.querySelector("#models-units .model-unit").contains($(text)), "one row, one button for both");
    const chosen = { primary: { connection: "vendor", model: "claude:claude-opus-5-6", effort: "low" }, fallback: { connection: "vendor", model: "antigravity:gemini-4-neon", effort: "high" } };
    expect(JSON.stringify(told()) === JSON.stringify(chosen) && !("confirm_password" in wfPosts.at(-1).body), JSON.stringify(told()));
    expect(bar() === "2 thay đổi chưa lưu trong 1 nhóm", "a check saves nothing");
    wfFailure = "picture_not_seen"; tryGroup("assistant-models-check");
    await until(() => result().includes("không nhìn thấy ảnh mẫu"), "picture"); wfFailure = null;
    save("x");
    await until(() => result() === "Đã lưu. Áp dụng từ lượt kế tiếp.", "saved");
    await until(() => bar() === "Đã lưu xong Dự phòng khi đọc tin.", bar());
    const before = wfPosts.length; pick(picture, "claude-opus-5-6"); shut(picture); tryGroup("assistant-models-check");
    await until(() => result() === "Dự phòng cho tin có ảnh Claude · claude-opus-5-6 · high dùng được. Chưa lưu.", "only the changed one");
    expect(wfPosts.length === before + 1 && wfPosts.at(-1).name === lmName, "the first model has not changed, so it is not tried again");
    pick(picture, "gemini-4-neon"); slide(picture, 2); shut(picture); expect(!bar().includes("chưa lưu"), "back " + bar());
    pick(text, "Chờ model chính"); expect($(text + "-pop").hidden && shown(text) === "Chờ model chính", "waiting is a choice");
    save("x");
    await until(() => told().primary === null, "one slot waits"); expect(JSON.stringify(told().fallback) === JSON.stringify(chosen.fallback), "the other slot stays");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "LIMITS_PASS";
  } catch (error) { document.title = "LIMITS_FAIL " + error.message; }
})();
"""
# One pool: Codex and every provider connected on the page, DeepSeek too, can be chosen in every slot of every job.
SPARE_HTTP = r"""
wfStates[wfAssistant].pair = { primary: wfInitial, fallback: lmFlash };
wfConnections.deepseek.models = ["deepseek-flash"];
Object.assign(modelExperiment.status, { fallback_model: null, fallback_effort: null, previous_fallback_model: null, previous_fallback_effort: null, custom_supported: true, selected_custom: false, previous_custom: false });
"""
SPARE_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  const repro = "codex-model-fallback", vendors = " / gemini-4-neon | Antigravity / claude-opus-5-6 | Claude", own = "gpt-fixture | Codex / gpt-catalog | Codex";
  const result = name => $(name + "-result").textContent, sent = () => modelExperiment.posts.at(-1).body.value;
  try {
    await until(() => $(repro) && !$(repro).disabled && shown("mb-analysis").startsWith("gpt"), "board");
    expect(!$("assistant-models-fallback") && !bar(), "GĐ2 has its own row");
    const main = "assistant-models-primary", codeMain = "codex-model-primary", astra = " / gpt-6.3-astra | Codex";
    expect(offered(main) === own + astra + vendors, offered(main));
    expect(offered(repro) === ["Không có dự phòng", defaultModel + " | Codex", otherModel + " | Codex"].join(" / ") + astra + vendors, offered(repro));
    expect(offered(codeMain) === [defaultModel + " | Codex", otherModel + " | Codex"].join(" / ") + astra + vendors, offered(codeMain));
    pick(main, "gpt-6.3-astra"); shut(main); tryGroup("assistant-models-check"); wfHoldCheck = false;
    const second = () => JSON.stringify(JSON.parse(wfPosts.findLast(post => post.name === wfAssistant).body.value).fallback);
    await until(() => result("assistant-models").includes("Chạy thử thành công"), "check");
    expect(!wfPosts.some(post => post.name === lmName), "the fallback for reading was not touched");
    expect(second() === JSON.stringify(lmFlash), "GĐ2 still uses what was saved here");
    lmModels.shared = true; location.hash = "#costs"; await until(() => $("secrets-dashboard").hidden, "away"); location.hash = "#secrets/models";
    await until(() => !$("secrets-dashboard").hidden && $("mb-adopt").hidden, "common"); tryGroup("assistant-models-check");
    await until(() => second() === "null", "GĐ2 has models of its own"); await until(() => !$("models-discard").hidden, "done");
    $("models-discard").click();

    pick(repro, "claude-opus-5-6"); shut(repro);
    expect(shown(repro) === "claude-opus-5-6 | Claude · low", shown(repro));
    modelExperiment.complete = true; modelExperiment.check = "auth"; tryGroup("codex-model-check");
    await until(() => result("codex-model").includes("chạy thử") || result("codex-model").includes("xác thực"), "refused");
    modelExperiment.check = null; tryGroup("codex-model-check");
    await until(() => result("codex-model").includes("dùng được. Chưa lưu."), result("codex-model"));
    expect(result("codex-model") === "Dự phòng Claude · claude-opus-5-6 · low dùng được. Chưa lưu." && sent() === defaultModel + " | claude:claude-opus-5-6 low", sent());
    save(sentinelPassword);
    await until(() => bar().startsWith("Đã lưu xong"), bar());
    $("secrets-refresh-btn").click(); await new Promise(r => setTimeout(r, 200));
    expect(shown(repro) === "claude-opus-5-6 | Claude · low" && !bar().includes("chưa lưu"), "saved " + shown(repro));

    // Removed on the server: the choice is named as gone, and another one repairs it.
    delete lmModels.options["antigravity:gemini-4-neon"]; delete lmModels.options["claude:claude-opus-5-6"];
    location.hash = "#costs"; await until(() => $("secrets-dashboard").hidden, "left"); location.hash = "#secrets/models";
    await until(() => shown(repro).includes("không khả dụng"), "gone " + shown(repro));
    pick(repro, "Không có dự phòng");
    expect(!$("models-save").disabled && document.documentElement.scrollWidth <= innerWidth, "repair");
    save(sentinelPassword); await until(() => bar().startsWith("Đã lưu xong"), "repaired " + bar());

    // DeepSeek is connected with the bot's key: the same entry in every slot, as a first model too.
    Object.assign(lmModels.options, { "deepseek:deepseek-flash": ["low", "high"], "antigravity:gemini-4-neon": ["low", "medium", "high"] });
    location.hash = "#costs"; await until(() => $("secrets-dashboard").hidden, "left again"); location.hash = "#secrets/models";
    await until(() => $("mb-analysis").getClientRects().length && offered("mb-analysis").includes("deepseek-flash"), "read again");
    for (const id of [main, lmName + "-primary", lmName + "-fallback", codeMain, repro, "mb-analysis", "mb-analysis-fallback", "mb-execution", "mb-execution-fallback"])
      for (const name of ["gpt-6.3-astra | Codex", "deepseek-flash | DeepSeek", "gemini-4-neon | Antigravity"])
        expect(offered(id).split(" / ").filter(row => row === name).length === 1, id + " has no " + name + ": " + offered(id));
    expect(!offered(lmName + "-fallback").includes("khóa của bot") && offered(lmName + "-primary").includes("khóa của bot"), "the bot's own connection stays only where it is saved");
    pick(main, "deepseek-flash"); slide(main, 1); shut(main);
    pick(lmName + "-primary", "gpt-6.3-astra"); shut(lmName + "-primary");
    pick(codeMain, "gemini-4-neon"); shut(codeMain); pick(repro, "gpt-6.3-astra"); shut(repro);
    expect(bar() === "4 thay đổi chưa lưu trong 3 nhóm" && !$("models-save").disabled, "Codex can help another provider " + bar());
    save(sentinelPassword); await until(() => bar().startsWith("Đã lưu xong"), bar());
    const told = name => JSON.parse(wfPosts.findLast(post => post.name === name).body.value).primary;
    expect(JSON.stringify(told(wfAssistant)) === JSON.stringify({ connection: "vendor", model: "deepseek:deepseek-flash", effort: "high" }), JSON.stringify(told(wfAssistant)));
    expect(JSON.stringify(told(lmName)) === JSON.stringify({ connection: "app_server", model: "gpt-6.3-astra", effort: "low" }), JSON.stringify(told(lmName)));
    expect(sent() === "antigravity:gemini-4-neon medium | gpt-6.3-astra", sent());
    pick(main, "gpt-fixture"); shut(main);
    expect($("models-save").disabled && bar().includes("cần model của hãng khác"), "going back to Codex asks for another helper " + bar());
    $("models-discard").click();
    document.title = "SPARE_PASS";
  } catch (error) { document.title = "SPARE_FAIL " + error.message; }
})();
"""
# Codex accounts, the other providers and the models that use them are one page.
AI_PAGE_HTTP = r"""
const pvAccounts = { managed: true, ref: "e".repeat(64), active: "work", accounts: [
  { alias: "work", account: "a***@example.com", plan: "plus", check: "verified", verified_at: stamp,
    quota: { state: "ok", windows: [{ minutes: 10080, used: 100, resets: 1798340400 }, { minutes: 300, used: 0, resets: 1798250400 }] } },
  { alias: "du-phong", account: "b***@example.com", plan: "team", check: "auth", verified_at: null, quota: { state: "login", windows: [] } },
  { alias: "kho", account: "c***@example.com", plan: "team", check: "verified", verified_at: stamp,
    quota: { state: "ok", windows: [{ minutes: 10080, used: 42, resets: 1798340400 }, { minutes: 300, used: 83, resets: 1798250400 }] } },
  { alias: "moi", account: "d***@example.com", plan: "plus", check: "verified", verified_at: stamp, quota: { state: "login", windows: [] } }] };
const pvVendors = { configured: true, csrf_token: "b".repeat(64), job: null, providers: [["openrouter", "OpenRouter"], ["openai", "OpenAI"]], vendors: [
  { name: "antigravity", label: "Antigravity", ways: ["link"], connected: true, models: 6, prefixes: [], hint: null },
  { name: "deepseek", label: "DeepSeek", ways: ["bot", "key"], connected: false, models: 0, prefixes: [""], hint: null },
  { name: "claude", label: "Claude", ways: ["link"], connected: true, models: 3, prefixes: [], hint: null }, { name: "moonshotai", label: "Moonshot AI", ways: ["key"], connected: true, models: 4, prefixes: [""], hint: null }] };
const pvLimit = (group, minutes, used) => ({ group, label: "", minutes, used, resets: 1798340400, left: null });
const pvQuota = { antigravity: { state: "ok", money: null, windows: [pvLimit("Gemini", 10080, 14), pvLimit("Gemini", 300, 0), pvLimit("Claude and GPT", 10080, 88), pvLimit("Claude and GPT", 300, 30)] },
  claude: { state: "unknown", windows: [], money: null }, moonshotai: { state: "ok", windows: [], money: { kind: "balance", amount: "12.50", currency: "USD" } } };
const pvPosts = [], pvAsked = [], pvFetch = window.fetch, pvRead = { codex: 1798200000, vendors: 1798200060 };
window.fetch = async (path, options = {}) => {
  if (path === "/api/agent-reports/vendors") return new Response(JSON.stringify(pvVendors));
  if (path === "/api/secrets/codex-auth/profile") { pvPosts.push(JSON.parse(options.body)); return new Response(JSON.stringify({ error: "accounts_changed" }), { status: 409 }); }
  if (path === "/api/quota") {
    pvAsked.push([options.method, options.headers["X-CSRF-Token"]]);
    if (pvAsked.length === 1) return new Response("{}", { status: 503 });
    pvRead.vendors = 1798201000; setTimeout(() => { pvRead.codex = 1798201020; pvQuota.moonshotai.money.amount = "9.10"; }, 2500);
    return new Response(JSON.stringify({ asked: 1798200990.5 }), { status: 202 });
  }
  const response = await pvFetch(path, options);
  return path === "/api/secrets" ? new Response(JSON.stringify({ ...await response.json(), codex_accounts: pvAccounts, vendor_quota: pvQuota, quota_read: pvRead })) : response;
};
"""
AI_PAGE_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = id => $(id).getClientRects().length > 0, top = id => $(id).getBoundingClientRect().top;
  const bar = document.querySelector(".app-topbar"), reads = id => { const y = top(id), low = bar.getBoundingClientRect().bottom; return y >= low - 1 && y < innerHeight - 60; };
  const accounts = "secret-card-codex-accounts", vendors = "secret-card-vendors";
  const checkRow = prefix => {
    const field = $(prefix + "-password").getBoundingClientRect();
    for (const suffix of ["-submit", "-close"]) {
      const button = $(prefix + suffix).getBoundingClientRect();
      expect(field.height === 44 && button.height === 44 && (innerWidth < 768
        ? field.left === button.left && field.right === button.right && button.top >= field.bottom
        : field.top === button.top && field.bottom === button.bottom), prefix + suffix + " alignment");
    }
  };
  try {
    await until(() => $(accounts).contains(document.activeElement) || document.activeElement === $(accounts), "the old address opens the accounts");
    await until(() => reads("profiles-title"), "their title can be read " + top("profiles-title"));
    expect($("secrets-dashboard").dataset.resourceTab === "models" && $("secrets-title").textContent === "AI & Provider", "one page");
    expect($("res-models-link").getAttribute("aria-current") === "true" && !document.querySelector('nav [href="#secrets/accounts"]'), "one entry in the menu");
    expect(seen("models-board") && seen(accounts) && top("models-board") < top(vendors) && $(vendors).contains($(accounts)), "the models, then one list");
    await until(() => document.querySelector('[data-vendor="deepseek"]'), "providers");
    expect([...document.querySelectorAll("#vendors-list > li > .provider-who > strong")].map(n => n.textContent).join() === "Codex,Antigravity,DeepSeek,Claude,Moonshot AI,Nhà cung cấp khác", "a row for each provider");
    const row = alias => document.querySelector(`#profiles-rows [data-alias="${alias}"]`), shown = root => [...root.querySelectorAll("button")].filter(b => b.getClientRects().length).map(b => b.textContent).join();
    expect([...document.querySelectorAll("#vendors-list > li > .provider-who > .model-icon")].filter(n => n.firstElementChild || n.textContent).length === 6, "every provider has its mark");
    expect($("profiles-current").textContent === "Đang dùng: work" && !seen("profiles-current") && $("profiles-count").textContent === "4 tài khoản" && row("work").querySelector("strong").textContent === "a***@example.com", "accounts");
    expect(shown(row("work")) === "⋯" && shown(row("du-phong")) === "Đăng nhập lại,⋯" && shown(row("kho")) === "Chuyển sang,⋯", "the next step of each account");
    const quota = root => [...root.querySelectorAll(".quota-line, .quota small")].filter(n => n.getClientRects().length).map(n => n.textContent.replace(/ lúc .*/, "")).join("|");
    expect(quota(row("work")) === "Tuầnđã dùng 100%|Đặt lại|5 giờđã dùng 0%|Đặt lại" && row("work").querySelector("progress").value === 100, "limits " + quota(row("work")));
    expect(quota(row("kho")) === "Tuầnđã dùng 42%|Đặt lại|5 giờđã dùng 83%|Đặt lại" && [...row("kho").querySelectorAll(".quota-line")].map(n => n.dataset.tone).join() === ",warn", "little left " + quota(row("kho")));
    expect(!quota(row("du-phong")) && quota(row("moi")) === "Bấm Kiểm tra để đọc mức đã dùng" && !quota(document.querySelector("#profiles-quota").parentElement), "no numbers");
    const other = name => quota(document.querySelector(`li[data-vendor="${name}"]`));
    expect(other("antigravity") === "Gemini|Tuầnđã dùng 14%|Đặt lại|5 giờđã dùng 0%|Đặt lại|Claude and GPT|Tuầnđã dùng 88%|Đặt lại|5 giờđã dùng 30%|Đặt lại", "a group of models has its own limits " + other("antigravity"));
    expect(other("moonshotai") === "Số dư $12.50" && other("claude") === "Hãng này chưa có cách đọc mức đã dùng" && !other("deepseek"), "money, or nothing to read");
    const said = () => $("quota-status").textContent, ask = $("quota-refresh"), first = $("quota-read").textContent;
    expect(seen("quota-ask") && /Codex \d{2}\/\d{2}\/\d{4} \d\d:\d\d · Các hãng khác \d{2}\/\d{2}\/\d{4} \d\d:\d\d/.test(first)
      && $("quota-read").getAttribute("aria-live") === "off", first);
    ask.focus(); ask.click(); await until(() => said().includes("Chưa gửi được yêu cầu") && !ask.hasAttribute("aria-disabled"), "refused " + said());
    expect($("quota-read").textContent === first && $("quota-status").getAttribute("role") === "alert", "retain both read times");
    ask.click(); ask.click(); expect(said() === "Đang đọc hạn mức…" && ask.getAttribute("aria-disabled") === "true" && document.activeElement === ask, "waiting");
    await until(() => pvRead.codex > 1798201000 || said() !== "Đang đọc hạn mức…", "reading"); expect(said() === "Đang đọc hạn mức…", "both readers have to answer");
    await until(() => !ask.hasAttribute("aria-disabled"), "read"); expect(!said() && $("quota-read").textContent !== first && other("moonshotai") === "Số dư $9.10", "new numbers " + said());
    expect(pvAsked.length === 2 && pvAsked.every(([method, token]) => method === "POST" && token === "a".repeat(64)), "one request for each press");
    $("models-more").click(); expect(document.activeElement === $(vendors), "to the list"); await until(() => reads("vendors-title"), "vendors title " + top("vendors-title"));
    $("profiles-toggle").click(); expect(!row("work").getClientRects().length && seen("profiles-current") && quota($("profiles-quota").parentElement).startsWith("Tuầnđã dùng 100%") && $("profiles-toggle").getAttribute("aria-expanded") === "false", "closed"); $("profiles-toggle").click();
    const more = row("kho").querySelector(".icon-btn"), key = name => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true }));
    more.click(); expect(shown(row("kho")) === "Chuyển sang,⋯,Kiểm tra,Đăng nhập lại,Gỡ" && document.activeElement.dataset.operation === "check", "menu " + shown(row("kho")));
    const box = document.activeElement.parentElement.getBoundingClientRect(); expect(box.left >= 0 && box.right <= innerWidth, "menu inside the page " + box.left + " " + box.right);
    key("Escape"); expect(shown(row("kho")) === "Chuyển sang,⋯" && document.activeElement === more, "Escape"); more.click(); $("profiles-toggle").focus(); expect(shown(row("kho")) === "Chuyển sang,⋯", "leaving closes it");
    more.click(); document.activeElement.click(); expect(row("kho").contains($("profiles-form")) && $("profiles-action").textContent === "Kiểm tra · kho" && document.activeElement === $("profiles-password"), "in the row of its account");
    checkRow("profiles");
    key("Escape"); expect(!seen("profiles-form") && document.activeElement === more, "back to the menu");
    $("vendors-provider").value = "openai"; $("vendors-provider").dispatchEvent(new Event("change", { bubbles: true })); $("vendors-add").click();
    checkRow("vendors");
    expect($("vendors-other").contains($("vendors-form")) && seen("vendors-form"), "OpenAI by key is not the row of Codex"); $("vendors-close").click();
    row("du-phong").querySelector('[data-operation="login"]').click(); expect(row("du-phong").contains($("profiles-form")) && document.activeElement === $("profiles-password"), "sign in again");
    $("profiles-password").value = "x"; $("profiles-submit").click();
    await until(() => pvPosts.length === 1, "sent"); expect(pvPosts[0].operation === "login" && pvPosts[0].alias === "du-phong", "what is sent");
    await until(() => $("profiles-message").textContent.startsWith("Danh sách đã thay đổi"), "answer " + $("profiles-message").textContent);
    expect(row("du-phong").contains($("profiles-message")), "the answer is in the same row");
    expect(document.documentElement.scrollWidth <= innerWidth, "width " + document.documentElement.scrollWidth);
    for (const tab of ["keys", "projects"]) { location.hash = "#secrets/" + tab; await until(() => $("secrets-dashboard").dataset.resourceTab === tab, tab); expect(!seen(accounts), "only on its page"); }
    location.hash = "#secrets/accounts"; await until(() => seen(accounts) && document.activeElement === $(accounts), "from another page");
    document.title = "AI_PAGE_PASS";
  } catch (error) { document.title = "AI_PAGE_FAIL " + error.message; }
})();
"""
# Connecting a vendor the way Orca connects an account: open the link, paste the code, done. Any other provider: a key.
VENDORS_HTTP = r"""
const sent = [], link = "https://claude.ai/oauth/authorize?I" + "a".repeat(200);
const vendor = (name, label, ways, connected = false) => ({ name, label, ways, connected, models: connected ? 3 : 0, prefixes: ways.includes("key") ? ["sk-ant-oat", "sk-ant-api"] : [], hint: null });
const state = { configured: true, csrf_token: "b".repeat(64), job: null, vendors: [vendor("antigravity", "Antigravity", ["link"]), vendor("claude", "Claude", ["link", "key"]), { ...vendor("deepseek", "DeepSeek", ["bot", "key"]), prefixes: [""] }],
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
  if (body.action === "answer") state.vendors = [state.vendors[0], vendor("claude", "Claude", ["link", "key"], true), state.vendors[2]];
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
    expect(!seen("vendors-tools") && !seen("secret-card-codex-accounts"), "nothing is open, and the list does not wait for Codex");
    press("deepseek", "Kết nối");
    expect($("vendors-ways").innerText.includes("Dùng khóa DeepSeek của bot") && $("vendors-ways").querySelector("[value=bot]").checked && !seen("vendors-key-field"), "the key of the bot needs no typing");
    confirm("x"); await until(() => sent.length === 1, "bot"); expect(JSON.stringify(sent.shift()) === '{"action":"connect","vendor":"deepseek","confirm_password":"x","way":"bot","key":""}', "bot way");
    job("done", { vendor: "deepseek", label: "DeepSeek", message: "Đã kết nối DeepSeek." }); await until(() => $("vendors-message").textContent === "Đã kết nối DeepSeek.", "bot done");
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
    expect(row("claude").contains($("vendors-message")) && row("claude").querySelector(".badge").textContent === "Đã kết nối" && row("claude").querySelector("small").textContent === "3 model", "row"); narrow("done");
    press("claude", "Kết nối lại"); $("vendors-ways").querySelector("[value=key]").click();
    expect(seen("vendors-key-field") && $("vendors-key-hint").textContent === "Khóa bắt đầu bằng sk-ant-oat hoặc sk-ant-api.", "key"); narrow("key");
    $("vendors-close").click(); expect(!seen("vendors-tools") && document.activeElement.getAttribute("aria-label") === "Thao tác khác với Claude", "closed");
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
    if (innerWidth < 768) (await until(() => document.querySelector('[data-key="card-1498903305-47"]'), "card")).click();
    else (await until(() => byText("Xử lý ticket"), "area")).click();
    const answer = () => document.getElementById("agent-answer");
    await until(answer, "inline answer");
    const box = answer().closest("section");
    expect(box.textContent.includes("Cần bổ sung thông tin") && !byText("Duyệt và thực thi"), "title");
    expect(box.querySelectorAll("ul.rich-list > li").length === 2 && ![...document.querySelectorAll("h3")].some(h => h.textContent === "Tệp liên quan"), "questions");
    byText("Gửi cho GĐ2").click();
    expect(sent.length === 0 && box.textContent.includes("Hãy ghi câu trả lời"), "empty");
    const next = document.querySelector(".delivery-next");
    expect(next === box && next.textContent.includes("Dừng ticket này") && next.querySelectorAll(".delivery-primary").length === 1, "next step");
    expect(box.querySelectorAll(".agent-picks button").length === 1, "ready answers");
    byText("Duyệt mẫu cho cả 27 sản phẩm").click(); byText("Duyệt mẫu cho cả 27 sản phẩm").click();
    expect(answer().value === "Duyệt mẫu cho cả 27 sản phẩm" && document.activeElement === answer(), "picked");
    byText("Gửi cho GĐ2").click();
    await until(() => box.textContent.includes("Admin đang bận"), "refused");
    expect(answer().value === "Duyệt mẫu cho cả 27 sản phẩm", "kept");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    if (new URLSearchParams(location.search).has("still")) { document.title = "STILL"; return; }
    expect(!box.querySelector('input[type="password"]') && !document.querySelector("dialog[open]"), "no password or dialog");
    byText("Gửi cho GĐ2").click();
    await until(() => !answer(), "closed");
    expect(sent.every(body => !("confirm_password" in body)) && sent[1].action === "answer" && sent[1].note === "Duyệt mẫu cho cả 27 sản phẩm" && sent[1].revision === "a".repeat(64), "body");
    document.title = "ANSWER_PASS";
  } catch (error) { document.title = "ANSWER_FAIL " + error.message; }
})();
"""


TICKET_HTTP = ANSWER_HTTP + BOARD_HTTP + DRAG_HTTP + BOARD_PROJECT_HTTP + r"""
const ticketFetch = window.fetch, bad = new Set(), traffic = [];
const mainProject = { project_id: "legacy", project_name: "Nexora" };
const shop = { project_id: "1498903305", project_name: "Microbig" };
let configured = true, late, slow = false;
const activeProgress = { ...mainProgress, ...mainProject, stage: "reproduce", started_at: Math.floor(now - 4200), updated_at: Math.floor(now - 180),
  provider: "codex", model: "gpt-6.3-astra", usage: { tokens_in: 1280, tokens_out: 331 }, evidence_count: 2,
  turn: 2, tool_calls_count: 1, cost_estimate: { cost_usd: 0.0125, billing_mode: "api" },
  trace_steps: [{ kind: "tool", round: 1, seq: 1, tool: "browser_navigate", summary: "Kiểm tra màn hình đặt lịch" },
    { kind: "message", round: 2, seq: 2, text: "Đã kiểm tra lịch hẹn." }] };
const review = reports.find(item => item.number === 64);
Object.assign(review, { actions: ["refresh", "reject"], answerable: false });
const merge = tickets.find(item => item.number === 72);
Object.assign(merge, { step: 5, open_pr: true, title: "Sửa lỗi đặt lịch hẹn" });
Object.assign(merge.pr[0], { files: ["app.js"], uncovered: [], checked: true, reasons: [] });
Object.assign(reports.find(item => item.number === 72), { title: merge.title, progress: ["gd2", "gd3"], changed: ["app.js"],
  patch: "+ const enabled = true;", plan: { ...report.plan, questions: [] } });
const mainRow = (number, title, status, more = {}) => ({ ...mainProject, number, title, status,
  updated_at: Math.floor(now - 180), ...more });
const mainRows = [mainRow(47, "Không thể đặt lịch vào ngày mai", "running", { stage: "reproduce", last_detail: activeProgress.last_detail }),
  mainRow(88, "Không lưu được ghi chú", "failed"), mainRow(89, "Thiếu bộ lọc lịch hẹn", "queued", { last_action: "quota" })];
const path47 = "/api/gd2/progress/47?project=legacy";
window.fetch = async (path, options = {}) => {
  const json = (data, status = 200) => new Response(JSON.stringify(data), { status });
  traffic.push(path);
  if (bad.has(path)) return json({}, 503);
  if (path === "/api/projects") return json({ complete: true, projects: [
    { ...mainProject, repo: "own/nexora", stages: ["gd1", "gd2"], owner_decisions: false },
    { ...shop, repo: "PersonalProjectJob/microbig", stages: ["gd1", "gd2", "gd3"], owner_decisions: true }] });
  if (path === "/api/delivery" && !configured) return json({ configured: false });
  if (path === "/api/agent-reports/34") return json({ ...shop, ...gd1(34, "Báo cáo cũ", "closed", 300) });
  if (path === "/api/agent-reports/72/progress") return json({ ...shop, number: 72, state: "review-ready",
    gd2: { status: "published" }, gd3: { status: "done", stage: "done",
      result_summary: "- **Kết luận:** Đã sửa lỗi đặt lịch." } });
  if (path === path47) {
    if (slow) await new Promise(resolve => { late = resolve; });
    return json({ ...mainProject, title: mainRows[0].title, headline: mainRows[0].headline, progress: activeProgress });
  }
  if (path === "/api/gd2/progress/89?project=legacy") return json({ ...mainProject, title: mainRows[2].title,
    progress: { ...mainRows[2], issue_number: 89, last_detail: "Dùng lại được từ 21 giờ." } });
  if (path === "/api/gd2/progress/88?project=legacy") return json({ ...mainProject, title: mainRows[1].title,
    progress: { ...mainRows[1], issue_number: 88, error: "Không tải được trang đặt lịch." } });
  if (path === "/api/gd2/progress/3?project=legacy") return json({ ...mainProject, title: "Lịch hẹn cũ",
    progress: { ...mainProject, issue_number: 3, status: "done", publish: { skipped: true },
      result_summary: "## Ghi nhận\n- **Kết luận:** Đã tìm ra nguyên nhân.\n- Dòng thứ ba vẫn còn.",
      recent_steps: [{ action: "read", turn: 1, detail: "Đọc lịch hẹn" }] } });
  if (path === "/api/gd2/progress/2?project=legacy") return json({ ...mainProject, progress: null });
  const response = await ticketFetch(path, options);
  if (path === "/api/gd2/progress?board=1") return json({ ...await response.json(), total: 51, items: mainRows });
  if (path === "/api/agent-reports") return json({ ...await response.json(), ...shop, total: 101 });
  if (path === "/api/delivery") {
    const data = await response.json();
    data.overview.capabilities.github_write = true;
    return json({ ...data, ...shop });
  }
  if (path === "/api/delivery/tickets/72") return json({ ...await response.json(), ...shop,
    issue_url: "https://github.com/PersonalProjectJob/microbig/issues/72" });
  return response;
};
"""

IMPACT_HTTP = TICKET_HTTP + r"""
const files = (source, ...names) => ({source, paths:names.map(path => ({repo:"",path}))});
const shared = ["src/calendar/Booking.tsx", "src/calendar/slots.ts"];
review.files = files("plan", ...shared);
review.actions = ["approve","reject"];
merge.files = files("patch", ...shared);
merge.pr[0].files = shared;
reports.find(t => t.number === 72).files = files("plan", "src/obsolete.ts");
reports.find(t => t.number === 65).files = files("plan", "src/calendar/Week.tsx");
reports.find(t => t.number === 66).files = tickets.find(t => t.number === 63).files = review.files;
reports.push(gd1(88,"Đã hủy","cancelled",3,{files:review.files}),gd1(89,"Đã từ chối","rejected",4,{files:review.files}),
  gd1(90,"Không liên quan","running",3,{files:files("plan","src/obsolete.ts","index.html")}),
  gd1(91,"Cùng gốc","running",4,{files:files("plan","src/test.ts","index.js")}));
"""

LINK_HTTP = TICKET_HTTP + BOARD_SCROLL_HTTP + r"""
const scope = (source, path) => ({source,paths:[{repo:"",path}]});
const queued = n => reports.find(t=>t.number===n);
Object.assign(queued(67), {state:"closed",actions:[],answerable:false});
Object.assign(tickets.find(t=>t.number===82), {state:"rejected",actions:[]});
order = Array.from({length:14}, (_,i)=>i+100);
queued(100).files = scope("plan","src/pay/submit.ts");
tickets.find(t=>t.number===62).files = scope("patch","src/pay/submit.ts");
review.files = queued(113).files = scope("plan","src/calendar/week.ts");
review.actions = ["approve","reject"];
tickets.find(t=>t.number===64).updated_at = iso(70);
for (let n=310; n<320; n++) reports.push(gd1(n,"Đã đóng","closed",n,{files:review.files}));
"""

TICKET_FLOW = r"""
(async () => {
  const $ = id => document.getElementById(id), find = selector => document.querySelector(selector);
  const card = key => find('[data-key="card-' + key + '"]'), visible = node => Boolean(node?.getClientRects().length);
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const go = hash => { location.hash = "#agent-reports/" + hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const pick = id => { $("board-project").value = id; $("board-project").dispatchEvent(new Event("change")); };
  const until = async (check, what) => {
    for (let i = 0; i < 260; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what + " " + location.hash);
  };
  const refresh = () => $("agent-refresh").click();
  try {
    CHECK_TICKET
    expect(document.documentElement.scrollWidth <= innerWidth, "page overflow");
    expect(!posted.length, "read-only flow sent a command");
    document.title = "TICKET_PASS";
  } catch (error) { document.title = "TICKET_FAIL " + error.message; }
})();
"""


class AdminStaticTests(unittest.TestCase):
    def read(self, name):
        return (STATIC_DIR / name).read_text(encoding="utf-8")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_manual_ticket_owner_create_retry_and_confirm_in_browser(self):
        mock = TICKET_HTTP + r"""
const manualFetch = window.fetch, commands = [];
let current = null, enabled = true;
window.fetch = async (path, options = {}) => {
  const json = (data, status = 200) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return json({ role:"owner", csrf_token:rev, authenticated:true });
  if (path === "/api/agent-reports") {
    const data = await (await manualFetch(path, options)).json();
    if (enabled) data.manual_create = {generation:"g1"};
    if (current) data.items.push(current);
    return json(data);
  }
  if (path === "/api/agent-reports/111") return json({...current, manual_details:"<a> Test"});
  if (options.method !== "POST") return manualFetch(path, options);
  const body = JSON.parse(options.body);
  commands.push({path, body, headers:options.headers});
  if (commands.length === 1) throw Error("lost response");
  if (path === "/api/agent-reports/create") {
    current = {...shop, ...gd1(111, body.title, "manual-pending", 0), manual_status:body.status};
  } else if (path === "/api/agent-reports/111/confirm-analysis") {
    current = {...current, state:"waiting-gd2", manual_status:"confirm"};
  } else return json({}, 400);
  return json({project_id:shop.project_id, number:111, status:current.manual_status});
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => find(".manual-toolbar"), "create");
    const toggle = () => find('[data-key="board-select"]');
    const count = () => document.querySelectorAll(".manual-create, .manual-add, .manual-toolbar").length;
    expect(count() === 5 && find("#board-confirm .board-stack").lastElementChild.matches(".manual-add"), "entry points");
    toggle().click();
    expect(!count(), "create during selection");
    toggle().click();
    find(".manual-toolbar").click();
    expect($("state-confirm").checked && !$("manual-project").value, "default status and project");
    expect(find('#manual-project option[value="legacy"]').disabled, "read only");
    $("manual-dismiss").click();
    await until(() => document.activeElement.matches(".manual-toolbar"), "focus restored");
    pick("legacy");
    await until(() => !count(), "read-only scope");
    pick(shop.project_id);
    await until(() => count() === 5, "project");
    find("#board-mine .manual-add").click();
    expect($("state-mine").checked && $("manual-project").value === shop.project_id, "column defaults");
    $("manual-kind").value = "feedback";
    const submit = $("manual-submit"), title = $("manual-title");
    title.value = "    "; $("manual-details").value = "  <a> Test  ";
    submit.click();
    expect(!title.checkValidity() && !commands.length, "whitespace accepted");
    title.value = "  <b> Hello "; title.dispatchEvent(new Event("input"));
    submit.click(); submit.click();
    await until(() => visible($("manual-error")), "lost response");
    expect(commands.length === 1 && title.value.trim() === "<b> Hello", "double submission or lost text");
    submit.click();
    await until(() => visible($("manual-done")), "receipt " + $("manual-error").textContent);
    const {body, headers} = commands[1];
    expect(headers["X-CSRF-Token"] === rev && headers["Content-Type"] === "application/json", "headers");
    expect(body.request_id === commands[0].body.request_id && /^[a-f0-9-]{36}$/.test(body.request_id), "retry id");
    expect(body.kind === "feedback" && body.details === "<a> Test" && body.title === "<b> Hello"
      && body.project_id === shop.project_id && body.generation === "g1" && body.status === "mine", "payload");
    expect(!$("manual-result").querySelector("b"), "title injected");
    $("manual-done").click();
    const row = () => card("1498903305-111");
    await until(() => row() && document.activeElement === row(), "card focus");
    expect(row().closest("#board-mine") && !row().closest("[data-drag]"), "manual card");
    row().click();
    await until(() => visible($("manual-confirm")), "confirmation");
    expect(!$("hold-details").querySelector("a") && $("hold-details").textContent === "<a> Test", "text");
    $("manual-confirm").click(); $("manual-confirm").click();
    await until(() => row()?.closest("#board-confirm"), "moved");
    expect(commands.length === 3 && commands[2].body.revision === rev && commands[2].body.project_id === shop.project_id
      && commands[2].body.generation === "g1" && commands[2].headers["X-CSRF-Token"] === rev, "confirm once");
    expect(row().textContent.includes("Chờ phân tích"), "no early execution");
    enabled = false; refresh();
    await until(() => !count(), "capability removed");
    row().click();
    await until(() => $("hold-sub").textContent.includes("Đã xác nhận"), "read confirmed");
    expect(!visible($("manual-confirm")), "duplicate confirmation");
""")
        for width in (375, 1440):
            with self.subTest(width=width):
                self.assertEqual(self.headless_title(width, mock, flow, "agent-reports", frames=True), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_manual_ticket_empty_board_and_generation_change(self):
        mock = TICKET_HTTP + r"""
const manualFetch = window.fetch, commands = [];
let generation = "first", created = null;
Object.defineProperty(crypto, "randomUUID", {value:undefined});
window.fetch = async (path, options = {}) => {
  const json = data => new Response(JSON.stringify(data));
  if (path === "/api/me") return json({ role:"owner", csrf_token:rev, authenticated:true });
  if (path === "/api/agent-reports") return json({...shop, configured:true, manual_create:{generation},
    items:created ? [created] : [], total:created ? 1 : 0});
  if (path === "/api/delivery") return json({configured:false});
  if (path === "/api/gd2/progress?board=1") return json({projects:[shop], items:[], complete:true, total:0});
  if (path === "/api/agent-reports/create") {
    const body = JSON.parse(options.body);
    commands.push(body);
    created = {...shop, ...gd1(119, body.title, "waiting-gd2", 0), manual_status:body.status};
    return json({project_id:shop.project_id, number:119, status:body.status});
  }
  return manualFetch(path, options);
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => find(".manual-toolbar"), "empty board");
    expect(!find(".board-item") && document.querySelectorAll(".manual-add").length === 2, "empty columns");
    find("#board-mine .manual-create").click();
    const open = () => {
      $("manual-project").value = shop.project_id;
      $("manual-title").value = "Cập nhật ảnh";
      $("manual-details").value = "Đổi ảnh nền";
      $("state-confirm").click();
    };
    open();
    generation = "second";
    const before = find(".manual-toolbar");
    refresh();
    await until(() => !before.isConnected, "fresh generation");
    $("manual-submit").click();
    expect(visible($("manual-error")) && !commands.length && $("manual-details").value === "Đổi ảnh nền", "stale request");
    $("manual-dismiss").click();
    await until(() => document.activeElement.matches("#board-mine .manual-create"), "focus after refresh");
    find("#board-mine .manual-create").click();
    open(); $("manual-submit").click();
    await until(() => visible($("manual-done")), "confirmed receipt");
    expect(commands.length === 1 && commands[0].status === "confirm" && commands[0].generation === "second"
      && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(commands[0].request_id), "HTTP UUID and status");
    $("manual-done").click();
    await until(() => card("1498903305-119")?.closest("#board-confirm"), "first card");
    created = {...created, state:"waiting-gd2", gd2_state:"running", line:{stage:"gd2", running:true}, manual_source:true, manual_status:undefined};
    refresh();
    await until(() => card("1498903305-119")?.closest("#board-work"), "running");
""")
        self.assertEqual(self.headless_title(375, mock, flow, "agent-reports", frames=True), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_manual_ticket_requires_explicit_owner_and_has_no_telegram_step(self):
        mock = TICKET_HTTP + r"""
const manualFetch = window.fetch;
const entry = {...shop, ...gd1(111, "Từ Admin", "manual-pending", 0), manual_status:"mine"};
const delivered = {...shop, ...gd3(112, "Đã xử lý", "skipped", 7, 0), source:{kind:"admin"}, reason:"admin_source"};
reports.push(entry); tickets.push(delivered);
window.fetch = async (path, options = {}) => {
  const json = data => new Response(JSON.stringify(data));
  if (path === "/api/me") return json({csrf_token:rev, authenticated:true});
  if (path === "/api/agent-reports") return json({...await (await manualFetch(path, options)).json(), manual_create:{generation:"g1"}});
  if (path === "/api/agent-reports/111") return json({...entry, manual_details:"Mô tả thử"});
  return manualFetch(path, options);
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("1498903305-111"), "manual board");
    expect(!find(".manual-toolbar, .manual-add, .manual-create"), "no legacy owner fallback");
    card("1498903305-111").click();
    await until(() => $("hold-details").textContent === "Mô tả thử", "review");
    expect(!visible($("manual-confirm")), "missing explicit owner");
    $("hold-back").click();
    await until(() => !$("hold-details").textContent, "closed");
    card("1498903305-112").click();
    await until(() => $("ticket-state")?.textContent === "Hoàn tất", "done");
    expect(!visible($("delivery-tab-reply")) && !$("ticket-reply") && !$("ticket-steps").textContent.includes("Phản hồi")
      && $("ticket-source").textContent.includes("Tạo từ Admin"), "no reply on admin ticket");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports", frames=True), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_start_page_scope_queue_retry_and_title(self):
        flow = r"""
const $ = id => document.getElementById(id);
const rows = () => [...$("overview-tasks").querySelectorAll(".overview-row")];
function expect(ok, why) { if (!ok) throw Error(why); }
async function until(check, why) {
  for(let i=0; i<100; i++) { if(check()) return; await new Promise(r=>setTimeout(r,25)); }
  throw Error(why + " " + $("overview-status").textContent);
}
(async () => {
  try {
    await until(()=>rows().length===4, "start");
    expect(location.hash==="#overview" && !$("overview-dashboard").hidden && $("secrets-dashboard").hidden, "route");
    expect($("nav-agent-count").textContent==="2" && document.title.startsWith("(2)"), "count " + document.title);
    expect(!startReads.some(([path,method])=>method!=="GET" || path.includes("/agent-reports") || path.includes("secrets")), "duplicate reads");
    expect($("overview-dashboard").scrollWidth <= innerWidth, "overflow");
    const summary = $("overview-summary");
    expect([...summary.querySelectorAll("a")].map(link=>link.hash).join()==="#messages,#costs,#secrets/models", "tiles open their page");
    const change = summary.querySelector(".cost-comparison");
    expect(change.textContent==="↓ 7,7% ($5.60)" && !change.closest("a"), "separate comparison");
    change.click();
    expect(location.hash==="#overview" && summary.querySelector(":popover-open").textContent.includes("7 ngày"), "comparison stays on overview");
    change.click();
    tasksCount=10; failedParts=["costs","quota"]; $("overview-refresh").click();
    await until(()=>rows().length===8 && $("overview-more"),"cap");
    expect(!$("overview-tasks").querySelector(".read-stale"), "only a part that could not be read is dim");
    expect(rows()[1].querySelector("a").hash.endsWith("/56"),"oldest first");
    expect($("overview-status").querySelectorAll("button").length===1 && $("overview-summary").querySelectorAll(".read-stale").length===2, "shared retry");
    expect(summary.textContent.includes("66.80") && !summary.querySelector(".cost-comparison").textContent.includes("%"),"kept total only");
    $("overview-more").click(); expect(rows().length===12, "expand");
    failedParts=[]; $("overview-status").querySelector("button").click();
    await until(()=>$("overview-status").hidden && !$("overview-summary").querySelector(".read-stale"),"recovered");
    $("overview-projects").querySelector("a").click();
    await until(()=>location.hash==="#agent-reports" && !$("agent-dashboard").hidden && $("overview-dashboard").hidden
      && $("nav-agent-count").hidden && $("project-scope-name").textContent==="Nexora", "go to board");
    expect(document.title==="Listener Admin","zero count");
    $("overview-link").click();
    await until(()=>startReads.some(([path])=>path==="/api/overview?project=legacy") && $("overview-projects").querySelectorAll(".overview-row").length===1,"scope");
    expect(!rows().some(row=>row.textContent.includes("Microbig")),"foreign ticket");
    document.title="START_PASS";
  } catch(e) {document.title="START_FAIL "+e.message;}
})();
"""
        for width, fragment in [(390, ""), (1366, "secrets")]:
            with self.subTest(width=width):
                self.assertEqual(self.headless_title(width, ANSWER_HTTP + START_HTTP, flow, fragment), "START_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_overview_login_and_price_link_land_on_the_named_model(self):
        fixture = ANSWER_HTTP + START_HTTP + r"""
let signedIn = false;
const relay = window.fetch;
window.fetch = async (path, options = {}) => {
  if (path === "/api/me" && !signedIn) return new Response("{}", {status:401});
  if (path === "/api/login") { signedIn = true; return new Response(null, {status:204}); }
  if (path === "/api/prices") return new Response(JSON.stringify({
    writable:true, table:[], plans:[], totals:[], proposals:[], failed:[], month:"2026-12",
    missing:{"a":1, "abc/test-model":2}
  }));
  if (path === "/api/overview") {
    const data = await (await relay(path, options)).json();
    data.prices = {unpriced:{"abc/test-model":startNow-1}, proposals:[]};
    data.costs.current = {unknown:3, total:null};
    return new Response(JSON.stringify(data));
  }
  return relay(path, options);
};
"""
        flow = r"""
(async () => {
  const $ = id => document.getElementById(id);
  const until = async (fn, msg) => {
    for (let i=0; i<100; i++) { if (fn()) return; await new Promise(r=>setTimeout(r,30)); }
    throw Error(msg + " " + location.hash);
  };
  try {
    await until(()=>!$("login-view").hidden, "login");
    $("password").value="sample";
    $("login-form").requestSubmit();
    const action = ()=>$("overview-tasks").querySelector('a[href*="prices-missing"]');
    await until(()=>action() && !$("overview-dashboard").hidden, "overview");
    if (location.hash!=="#overview" || $("overview-summary").textContent.includes("$") || $("password").value) throw Error("price or password");
    action().click();
    await until(()=>document.activeElement?.dataset?.model==="abc/test-model" && !$("secrets-dashboard").hidden, "price target");
    if (document.activeElement.closest("#prices-missing")==null || $("price-dialog").open) throw Error("wrong destination");
    document.title="LINK_PASS";
  } catch(e) { document.title="LINK_FAIL "+e.message; }
})();
"""
        self.assertEqual(self.headless_title(390, fixture, flow, "costs"), "LINK_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_personal_overview_uses_only_my_actions_and_has_no_owner_controls(self):
        mock = ANSWER_HTTP + START_HTTP + r"""
const scopedFetch = window.fetch;
const personal = {name:"Mai", role:"ROLE", projects:["1498903305"], merge:[], csrf_token:rev};
window.fetch = async (path, options) => {
  const reply = data => new Response(JSON.stringify(data));
  if (path === "/api/me") return reply(personal);
  if (path === "/api/projects") return reply({projects:startProjects.slice(1), complete:true});
  if (path === "/api/overview") {
    const data = await (await scopedFetch(path, options)).json();
    const own = data.projects[1];
    if (personal.role==="viewer") own.reports.forEach(row=>{row.actions=[];delete row.answerable;});
    return reply({projects:[own],missing:[],server_time:data.server_time});
  }
  return scopedFetch(path,options);
};
"""
        flow = r"""
(async () => {
  const $ = id => document.getElementById(id);
  for(let i=0; i<100 && $("overview-projects").hidden; i++) await new Promise(r=>setTimeout(r,20));
  const count = personal.role==="viewer" ? 0 : 2;
  const links = [...$("overview-tasks").querySelectorAll("a")];
  const page = $("overview-dashboard");
  const ok = !page.hidden && $("overview-summary").hidden && !page.querySelector('input, [href^="#secrets"]')
    && $("overview-projects").querySelectorAll(".overview-row").length===1 && !page.textContent.includes("Nexora")
    && links.length===count && links.every(a=>a.hash.startsWith("#agent-reports/1498903305/"))
    && $("nav-agent-count").hidden===!count && document.title===(count ? "(2) Cần bạn · Listener Admin" : "Listener Admin");
  document.title = ok ? "PERSONAL_PASS" : "PERSONAL_FAIL " + page.textContent;
})();
"""
        for role in ("reviewer", "viewer"):
            with self.subTest(role=role):
                self.assertEqual(self.headless_title(390, mock.replace("ROLE", role), flow, "overview"), "PERSONAL_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_cost_comparison_fits_and_explains_the_selected_period(self):
        mock = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const readCosts = window.fetch, sample = costsOf(null, "all");
sample.comparison = {delta:16.39, percent:27.9};
Object.assign(sample.summary, {total_cost_usd:75.19, oauth_equivalent_usd:75.19});
window.fetch = async (path, options) => path.startsWith("/api/costs?")
  ? new Response(JSON.stringify(sample)) : readCosts(path, options);
"""
        flow = MONITOR_FLOW + r"""
    const button = () => first("#costs-kpis .cost-comparison");
    const sub = () => first("#costs-kpis .batch-note");
    const oneLine = node => node.offsetHeight <= parseFloat(getComputedStyle(node).lineHeight) + 1;
    const check = (short, period, reason) => {
      const node = button(), full = node.getAttribute("aria-label");
      expect(oneLine(node) && node.textContent===short, "compact " + short);
      expect(full.includes(period) && full.includes(reason), "explanation " + full);
      node.click();
      expect(first("#costs-kpis :popover-open")?.textContent===full, "visible explanation");
      node.click();
    };
    const select = async (days, comparison) => {
      sample.comparison = comparison;
      const old = sub();
      first('[data-cost-days="' + days + '"]').click();
      await until(()=>!old.isConnected && sub(), "period " + days);
    };
    await until(button, "comparison");
    check("↑ 27,9% ($16.39)", "7 ngày", "$16.39");
    expect(oneLine(sub()) && sub().textContent.includes("$75.19") && !sub().textContent.includes("$0"), "conversion only");
    const cards = [...$("costs-kpis").children];
    expect(cards.every(card=>card.offsetHeight===cards.find(other=>other.offsetTop===card.offsetTop).offsetHeight), "even rows");
    Object.assign(sample.summary, {api_cost_usd:75.19, oauth_equivalent_usd:0});
    await select(1, {delta:-1.3, percent:-10.5});
    check("↓ 10,5% ($1.30)", "24 giờ", "$1.30");
    expect(oneLine(sub()) && sub().textContent.includes("$75.19") && !sub().textContent.includes("$0"), "direct only");
    Object.assign(sample.summary, {api_cost_usd:5, oauth_equivalent_usd:70.19});
    await select(30, {delta:0, percent:0});
    check("Không đổi", "30 ngày", "không đổi");
    expect(sub().textContent.includes("$5.00") && sub().textContent.includes("$70.19"), "both costs");
    await select(7, {reason:"zero_previous"});
    check("Kỳ trước $0", "7 ngày", "$0");
    for (const [reason, detail] of [["short_history","lịch sử"], ["missing_source","dữ liệu"], ["unpriced","chưa có giá"]]) {
      await select(7, {reason});
      check("Chưa so sánh được", "7 ngày", detail);
    }
    await select(0, null);
    expect(!button(), "no comparison across all history");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        for width in (390, 1366):
            with self.subTest(width=width):
                self.assertEqual(self.headless_title(width, mock, flow, "costs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_cost_trend_keyboard_ticket_table_and_phone_width(self):
        mock = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const normal = window.fetch;
window.fetch = async (path, options) => {
  if (!path.startsWith("/api/costs?")) return normal(path, options);
  const data = costsOf(null, "all");
  const start = Date.parse("2026-11-27T00:00:00+07:00") / 1000;
  data.trend = {unit:"day", bars:Array.from({length:31}, (_,i) => ({
    start:start+i*86400, end:start+i*86400+(i===30 ? 38580 : 86400), partial_end:i===30,
    turns:3, total_cost_usd:6, gd1_cost_usd:1, gd2_cost_usd:2, gd3_cost_usd:3,
    total_unknown_model_turns:i===29 ? 1 : 0, top_ticket:{...inShop,ticket_label:"#"+(100+i),cost_usd:5}
  }))};
  data.summary.unknown_model_turns=1;
  data.comparison={reason:"unpriced"};
  Object.assign(data.by_ticket[0], {unknown_model_turns:1, gd2_turns:5, gd2_unknown_model_turns:1});
  Object.assign(data.by_ticket[1], {unknown_model_turns:2, total_cost_usd:null,
    gd1_cost_usd:null, gd1_unknown_model_turns:1, gd2_cost_usd:null, gd2_unknown_model_turns:1});
  Object.assign(data.recent_turns[0], {stage:"gd1", run_id:41, final_state:"HOLD", activity_label:"GĐ1 · Trích xuất (Trợ lý)"});
  return new Response(JSON.stringify(data));
};
"""
        flow = MONITOR_FLOW + r"""
    first('[data-cost-days="30"]').click();
    await until(()=>first(".trend-bar"), "trend");
    const bars = [...document.querySelectorAll(".trend-bar")];
    const cards = [...$("costs-kpis").children];
    expect(new Set(cards.map(card=>card.offsetLeft)).size === (innerWidth < 1024 ? 2 : 4), "KPI columns");
    expect(cards.every(card=>card.scrollWidth<=card.clientWidth), "KPI overflow");
    const rect = node => node.getBoundingClientRect();
    const middle = box => box.top + box.height/2;
    const aligned = (...boxes) => boxes.every(b=>b.height>0 && Math.abs(middle(b)-middle(boxes[0]))<=1);
    const rows = $("costs-ticket-rows").rows;
    const [num, hub] = [...rows[0].querySelectorAll(".ticket-links a")].map(rect);
    const tag = rect(rows[0].querySelector(".proj-tag")), date = rect(rows[0].querySelector(".batch-note"));
    expect(aligned(tag, num, hub), "ticket links and project");
    expect(hub.left>num.right && Math.abs((hub.left-num.right)-(tag.left-hub.right))<=1, "equal gaps");
    if (innerWidth<768) expect([num,hub].every(b=>b.width>=44 && b.height>=44), "phone link targets");
    const next = rect(rows[1].querySelector(".ticket-links a"));
    expect(date.top>=num.bottom-1 && date.top-num.bottom<next.top-date.bottom, "date stays with ticket");
    const oneLine = node => rect(node).height <= parseFloat(getComputedStyle(node).lineHeight)+1;
    const wrap = $("costs-ticket-table").parentElement;
    expect(wrap.scrollWidth<=wrap.clientWidth+1, "ticket table width " + wrap.scrollWidth + "/" + wrap.clientWidth);
    expect(oneLine(rows[0].querySelector(".ticket-date")), "date and run fit");
    for (const cell of [rows[0].cells[2], rows[0].cells[5]]) {
      const price = cell.querySelector(".ticket-amount"), note = cell.querySelector(".ticket-cost-note");
      expect(oneLine(price) && oneLine(note) && rect(note).top>=rect(price).bottom-1, "separate missing price note");
      expect(price.textContent.includes("$") && !price.textContent.endsWith("·") && note.textContent.startsWith("1 "), "price and count");
    }
    expect(!rows[1].cells[5].textContent.includes("$") && !rows[1].querySelector(".ticket-cost-note"), "no invented price");
    if (innerWidth===768) {
      const [ticket, gd1, gd2, gd3, tokens, total] = [...rows[0].cells].map(rect);
      expect(ticket.top===tokens.top && tokens.top===total.top && gd1.top>ticket.top &&
        gd1.top===gd2.top && gd2.top===gd3.top, "ticket summary above stage amounts");
    }
    const turn = $("costs-turns-rows").rows[0];
    expect(aligned(rect(turn.querySelector(".proj-tag")), rect(turn.querySelector('a[href^="#messages"]'))), "activity and project");
    expect(aligned(rect(turn.querySelector(".badge")), ...[...turn.querySelectorAll(".ticket-links a")].map(rect)), "status and ticket");
    expect(bars.length===31 && bars.every(b=>b.querySelectorAll("rect").length===3), "stacks");
    const table=first("#costs-trend table");
    expect(table.tBodies[0].rows.length===31 && table.rows[31].cells[0].textContent.includes("10:43"), "Vietnam time");
    expect($("costs-trend").scrollWidth <= $("costs-trend").clientWidth && bars.every(b=>b.getBoundingClientRect().right<=innerWidth), "overflow");
    const labels = [...document.querySelectorAll(".trend-label")].filter(e=>e.offsetWidth).map(e=>e.getBoundingClientRect());
    expect(labels.length>=3 && labels.every((r,i)=>!i || r.left >= labels[i-1].right), "labels");
    bars[30].focus();
    bars[30].dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowLeft"}));
    expect(document.activeElement===bars[29] && bars[29].querySelector(".trend-star"), "focus and missing price");
    expect(first(".trend-detail a").hash==="#agent-reports/"+shop+"/129", "ticket link");
    bars[0].click();
    expect(first(".trend-detail a").hash==="#agent-reports/"+shop+"/100", "first column");
    $("costs-refresh").click();
    await until(()=>!bars[0].isConnected && first(".trend-bar"), "refresh");
    expect(first('.trend-bar[aria-pressed="true"]')===first(".trend-bar"), "kept column");
    document.title="FLOW_PASS";
  } catch (error) { document.title="FLOW_FAIL "+error.message; }
})();
"""
        for width in (390, 768, 979, 1075, 1200, 1252, 1366):
            with self.subTest(width=width):
                self.assertEqual(self.headless_title(width, mock, flow, "costs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_costs_partial_refresh_keeps_totals_and_only_dims_incomplete_project(self):
        mock = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const originalCosts = window.fetch;
let broken=false;
window.fetch = async (path, options) => {
  if (!broken || !path.startsWith("/api/costs?")) return originalCosts(path, options);
  const data = costsOf(null, "all");
  data.summary.total_cost_usd=2;
  data.missing_sources=[{...inShop,stage:"gd1"}];
  Object.assign(data.by_project[1], {partial:true, missing_stages:["gd1"], cost_usd:0});
  return new Response(JSON.stringify(data));
};
"""
        flow = MONITOR_FLOW + r"""
    const amount = ()=>$("costs-kpis").querySelector("strong")?.textContent;
    const row = ()=>$("costs-project-rows").rows[1];
    await until(()=>amount() && row(), "initial");
    const before = amount(), subtotal = row().querySelector("strong").textContent;
    broken=true;
    $("costs-refresh").click();
    await until(()=>$("costs-status").querySelectorAll("button").length===1, "shared retry");
    expect(amount()===before && row().querySelector("strong").textContent===subtotal, "lost complete data");
    expect(row().classList.contains("read-stale") && !$("costs-project-rows").rows[0].classList.contains("read-stale"), "wrong scope");
    broken=false;
    $("costs-status").querySelector("button").click();
    await until(()=>!$("costs-dashboard").querySelector(".read-stale"), "recovery");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        self.assertEqual(self.headless_title(390, mock, flow, "costs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_cost_cards_use_the_actual_columns_and_fit_the_viewport(self):
        flow = r"""
(async () => {
  const $ = id => document.getElementById(id);
  for(let i=0; i<100 && !$("costs-stage-foot").rows.length; i++) await new Promise(r=>setTimeout(r,20));
  const total = $("costs-stage-foot").querySelector("td:last-child");
  const mobile = innerWidth < 600;
  const correct = total && total.textContent===$("costs-kpis").querySelector("strong").textContent
    && (getComputedStyle(total).display==="grid")===mobile
    && (!mobile || [...document.querySelectorAll(".costs-table-wrap")].every(box=>box.scrollWidth<=box.clientWidth+1)
      && [...document.querySelectorAll(".costs-table td:not([colspan])")].every(cell=>cell.dataset.label && cell.getBoundingClientRect().right<=innerWidth));
  document.title = correct ? "CARDS_PASS" : "CARDS_FAIL";
})();
"""
        for width in (390, 599, 600):
            with self.subTest(width=width):
                self.assertEqual(self.headless_title(width, ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP, flow, "costs"), "CARDS_PASS")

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
        self.assertIn('["SUPERSEDED", ["Đã thay thế", "idle"]]', script)
        self.assertIn('["SUPERSEDED", "Đã thay thế"]', script)

    def test_code_repro_run_labels_and_listener_step(self):
        script = self.read("app.js")
        self.assertIn('["CODE_REPRO", ["Tái hiện trên mã nguồn", "idle"]]', script)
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
            "message-tech": "details", "pause-button": "button", "message-new": "button",
            "message-result": "select", "message-chat": "select", "message-days": "select", "load-more": "button",
            "batch-dashboard": "main", "batches-list": "ol", "batch-messages": "ol",
            "batch-trace": "section", "batch-scope": "select", "batch-rounds": "div",
            "choose-batch": "button", "batch-view-link": "a",
        }.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], expected)
        self.assertEqual(ids["password"][1]["type"], "password")
        self.assertIn(("label", {"for": "password"}), markup.elements)
        self.assertIn(("label", {"for": "batch-scope"}), markup.elements)
        self.assertEqual(ids["batch-trace"][1]["aria-labelledby"], "batch-trace-title")
        self.assertEqual(ids["batch-view-link"][1]["href"], "#messages")
        self.assertNotIn("run-view-link", ids)
        self.assertNotIn("open", ids["message-tech"][1])
        self.assertEqual(ids["pause-button"][1]["aria-label"], "Tạm dừng cập nhật trực tiếp")
        for label in (
            "Mật khẩu", "Đầu vào", "Thinking & công cụ", "Đầu ra của trợ lý",
            "Code quyết định", "Tải thêm",
        ):
            with self.subTest(label=label):
                self.assertIn(label, markup.text)

    def test_secret_form_markup_has_no_plaintext_named_input_or_inline_script(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident in ("secret-value", "secret-confirm", "models-password"):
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

    def headless_title(self, viewport, mock, flow, fragment="secrets/models", height=900, *, frames=False, browser_flags=()):
        """Run the shipped page in Chromium with fake HTTP and read the isolated flow verdict."""
        executable = Path(os.environ["TG_TRIAGE_TEST_HEADLESS"])
        self.assertTrue(executable.is_file(), "TG_TRIAGE_TEST_HEADLESS must point to an installed executable")
        markup = self.read("index.html").replace(
            '<link rel="stylesheet" href="/static/app.css">', "<style>" + self.read("app.css") + "</style>"
        ).replace('<script defer src="/static/app.js"></script>', "")
        if frames:
            # A virtual time budget can finish before Chromium paints even the first animation frame.
            flow += """
new MutationObserver(() => {
  if (document.title.startsWith("TICKET_")) console.log("BOARD_RESULT[" + document.title + "]");
}).observe(document.querySelector("title"), {childList:true});
"""
        else:
            # The app now owns the tab title even after a flow ends (ticket polling).
            # Isolate the fixture's result writes. Assertions still read the live browser title.
            flow = re.sub(r"document\.title\s*=(?!=)", 'document.getElementById("flow-result").textContent =', flow)
            markup = markup.replace("</body>", '<output hidden id="flow-result"></output></body>')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture.html"
            fixture.write_text(markup.replace("</body>", "".join(
                "<script>" + script + "</script>" for script in (mock, self.read("app.js"), flow)
            ) + "</body>"), encoding="utf-8")
            options = [
                str(executable), "--headless", "--disable-background-networking",
                "--disable-component-update", "--disable-sync", "--no-first-run",
                "--no-default-browser-check", "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-gpu",
                # The offline fixture has a fake fetch. Keep Chromium's normal
                # process model because single-process mode crashes on Windows.
                "--disable-software-rasterizer", "--no-sandbox", *browser_flags,
                "--user-data-dir=" + str(root / "profile"),
                f"--window-size={viewport},{height}",
            ]
            url = fixture.as_uri() + "?viewport=" + str(viewport) + "#" + fragment
            if frames:
                with subprocess.Popen([*options, "--enable-logging=stderr", url], stderr=subprocess.PIPE,
                                      encoding="utf-8", errors="replace") as browser:
                    timeout = threading.Timer(30, browser.kill)
                    timeout.start()
                    try:
                        for line in browser.stderr:
                            if outcome := re.search(r"BOARD_RESULT\[(.+)\]", line):
                                return outcome[1]
                        self.fail("Chromium did not finish the board interaction")
                    finally:
                        timeout.cancel()
                        browser.terminate()
            result = subprocess.run([*options, "--virtual-time-budget=22000", "--dump-dom", url],
                                    capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        title = re.search(r'<output[^>]*id="flow-result"[^>]*>([^<]*)</output>', result.stdout)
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
    def test_switching_project_clears_the_old_run_and_stale_costs_in_browser(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const original = window.fetch;
let fail = false;
allRuns[0].cost_estimate = { cost_usd: null, billing_mode: "unknown" };
window.fetch = async (path, options) => {
  if (path.startsWith("/api/costs?") && fail) return new Response("", { status: 503 });
  return original(path, options);
};
"""
        flow = MONITOR_FLOW + r"""
    await until(() => first('[data-key="r/812"] button'), "initial list");
    first('[data-key="r/812"] button').click();
    await until(() => $("run-meta").textContent.includes("Chưa có giá"), "unpriced run");
    expect(!$("run-meta").textContent.includes("$0"), "unknown treated as zero");
    first('[data-key="r/' + (base + 41) + '"] button').click();
    await until(() => !$("run-detail").hidden && $("run-meta").textContent.includes("Microbig"), "shop run");
    choose("legacy");
    expect(location.hash === "#messages?project=legacy", "old address");
    await until(() => first('[data-key="r/812"] button'), "main list");
    first('[data-key="r/812"] button').click();
    await until(() => !$("run-detail").hidden && $("run-meta").textContent.includes("Nexora"), "main run");
    expect(!$("run-detail").textContent.includes("Microbig") && $("nav-agent-count").hidden, "wrong scope");
    location.hash = "#messages/r/" + (base + 41) + "?project=legacy";
    await until(() => !$("batch-detail-status").hidden && $("run-detail").hidden, "direct address outside scope");
    location.hash = "#costs";
    await until(() => $("costs-stage-rows").rows.length === 2, "main stage rows");
    expect(first('[data-cost-stage="gd3"]').hidden && $("costs-stages-note").textContent.includes("Nexora không có GĐ3"), "absent stage");
    expect(!$("costs-stage-foot").textContent.includes("3 giai đoạn"), "three-stage total");
    fail = true;
    $("costs-refresh").click();
    await until(() => $("costs-status").querySelector("button") && $("costs-kpis").classList.contains("read-stale"), "same scope");
    expect(!$("costs-kpis").hidden, "old scope lost");
    first('[data-cost-days="30"]').click();
    await until(() => $("costs-status").querySelector("button"), "new scope failure");
    expect($("costs-kpis").hidden && !$("costs-stage-rows").rows.length && !$("costs-status").querySelector("time"), "stale amounts");
    fail = false;
    choose(String(shop));
    await until(() => $("costs-stage-rows").rows.length === 3, "shop stage rows");
    expect(!$("message-count").textContent && !first('[data-cost-stage="gd3"]').hidden, "old count or stage");
    if (innerWidth < 768) expect(!document.body.classList.contains("sidebar-open") && document.activeElement === $("sidebar-toggle"), "drawer");
    first('[data-cost-stage="gd3"]').click();
    await until(() => $("costs-stage-rows").rows.length === 1, "GĐ3");
    choose("legacy");
    await until(() => $("costs-stage-rows").rows.length === 2, "reset unsupported stage");
    expect(first('[data-cost-stage="all"]').getAttribute("aria-pressed") === "true", "all stages");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, fixture, flow, "runs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_monitor_pause_and_source_recovery_in_browser(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const original = window.fetch;
let reads = 0, broken = true, holdRefresh = false, releaseRefresh;
window.fetch = async (path, options) => {
  if (holdRefresh && path.startsWith("/api/runs/" + (base + 41))) {
    holdRefresh = false;
    await new Promise(resolve => { releaseRefresh = resolve; });
  }
  if (path.startsWith("/api/gd2/progress/90?project=")) {
    reads++;
    return broken ? new Response("", {status: 503}) : new Response(JSON.stringify({
      project_id: String(shop), progress: { issue_number: 90, status: "failed", last_detail: "Thất bại" }
    }));
  }
  return original(path, options);
};
"""
        flow = MONITOR_FLOW + r"""
    await until(() => first(".batch-item"), "initial messages");
    choose(String(shop));
    await until(() => first('[data-key="r/' + (base + 41) + '"] button'), "shop");
    first('[data-key="r/' + (base + 41) + '"] button').click();
    await until(() => !$("run-detail").hidden, "run #41");
    $("message-tech").querySelector("summary").click();
    const gd2 = () => $("run-gd2").textContent;
    await until(() => gd2().includes("Không tải được tiến trình"), "read error");
    expect(first(".journey-timeline").textContent.includes("Không tải được tiến trình"), "read error in summary");
    expect(!gd2().includes("đang chờ") && !first("#run-gd2 .gd2-stepper"), "invented queue");
    holdRefresh = true;
    emit("run.updated", allRuns.find(row => row.run_id === base + 41));
    await until(() => releaseRefresh, "refresh in flight");
    $("pause-button").click();
    const before = reads;
    releaseRefresh();
    await sleep(5300);
    expect(reads === before && $("connection-label").textContent.includes("Tạm dừng lúc"), "auto refresh while paused");
    broken = false;
    $("pause-button").click();
    await until(() => gd2().includes("GĐ2 gặp lỗi") && first(".journey-timeline").textContent.includes("GĐ2 gặp lỗi"), "summary and panel");
    $("message-result").value = "hold-errors";
    $("message-result").dispatchEvent(new Event("change"));
    await until(() => !first(".batch-item") && called.some(p => p.includes("result=hold-errors")), "server error filter");
    $("pause-button").click();
    const run = shopRun(92, 0, { has_error: true });
    allRuns.unshift(run, oneRun(923, 0, { has_error: true }), shopRun(91, 0));
    emit("run.created", run);
    expect(!first(".batch-item"), "changed while paused");
    $("pause-button").click();
    await until(() => $("message-count").textContent === "1", "server error flag");
    missing = ["Microbig"];
    emit("sources", { missing });
    await until(() => !$("messages-problem").hidden && first("#messages-problem button"), "missing source");
    expect(first(".batch-item"), "lost stale row");
    missing = [];
    first("#messages-problem button").click();
    await until(() => $("messages-problem").hidden, "source recovered");
    location.hash = "#batches";
    await until(() => $("message-count").textContent === "6", "first read while switching screens");
    $("batch-search").value = "iPhone";
    $("batch-search").dispatchEvent(new Event("input"));
    await until(() => $("message-count").textContent === "1", "batch count follows search");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, fixture, flow, "runs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_catalogue_unavailable_never_makes_a_chat_a_project_in_browser(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const original = window.fetch;
window.fetch = async (path, options) => {
  if (path === "/api/projects" || path.includes("progress?board=1")) return new Response("", {status: 503});
  return original(path, options);
};
"""
        flow = MONITOR_FLOW + r"""
    await until(() => document.querySelectorAll(".batch-item").length === 7, "old server");
    $("project-switcher-btn").click();
    await until(() => $("project-switcher-list").textContent.includes("Tải lại"), "retry after catalogue failure");
    expect(!first('[data-project-id^="chat:"]'), "chat offered as a project");
    first('[data-project-id="legacy"]').click();
    await until(() => document.querySelectorAll(".batch-item").length === 3, "fallback by project");
    expect(!called.some(path => path.includes("chat=")), "sent chat for a project");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        for viewport in (1440,):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, fixture, flow, "runs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_monitor_filters_survive_a_reload_without_changing_the_address_in_browser(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const reloaded = performance.getEntriesByType("navigation")[0]?.type === "reload";
"""
        flow = MONITOR_FLOW + r"""
    await until(() => $("costs-stage-rows").rows.length, "first stage");
    if (!reloaded) {
      choose(String(shop));
      first('[data-cost-days="30"]').click();
      first('[data-cost-stage="gd2"]').click();
      first('[data-cost-sort="latest"]').click();
      await until(() => $("costs-stage-rows").rows.length === 1 && $("costs-status").textContent.includes("30 ngày"), "saved filters");
      location.reload();
      return;
    }
    expect(location.hash === "#costs" && !location.search.includes("project"), "address");
    expect($("project-switcher-label").textContent === "Microbig" && $("topbar-title").textContent === $("costs-view-link").textContent.trim() &&
      document.title === ($("nav-agent-count").hidden ? "Listener Admin" : "(" + $("nav-agent-count").textContent + ") Cần bạn · Listener Admin"), "project, breadcrumb and tab count");
    expect(first('[data-cost-stage="gd2"]').getAttribute("aria-pressed") === "true" &&
      first('[data-cost-days="30"]').getAttribute("aria-pressed") === "true", "restored controls");
    const query = new URL(called.find(path => path.startsWith("/api/costs?")), "http://admin.test").searchParams;
    expect(query.get("project") === String(shop) && query.get("days") === "30" && query.get("stage") === "gd2", "restored before fetching");
    expect(query.get("sort") === "latest" && first('[data-cost-sort="latest"]').getAttribute("aria-pressed")==="true", "saved ticket order");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, fixture, flow, "costs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_monitor_ticket_links_use_repository_and_project_in_browser(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const original = window.fetch;
const issueIn = project => "https://github.com/" + project.repo + "/issues/90";
allRuns[0].ticket_ref = "#90";
allRuns[0].ticket_url = issueIn(catalogue[0]);
allRuns[0].created_at = allRuns[0].updated_at = now - 400 * 86400;
window.fetch = async (path, options) => {
  const reply = await original(path, options);
  if (path.startsWith("/api/batches/")) {
    const data = await reply.json();
    data.messages = [{message_id: 1, run_ids: [], text: "test", issue_url: issueIn(catalogue[data.batch.project ? 1 : 0])}];
    return new Response(JSON.stringify(data));
  }
  return reply;
};
"""
        flow = MONITOR_FLOW + r"""
    const checkLinks = (root, project) => {
      const links = [...root.querySelectorAll(".ticket-links a")];
      expect(links.length === 2 && links[0].hash === "#agent-reports/" + project.project_id + "/90"
        && links[1].href === issueIn(project) && links[1].textContent === "GitHub", "ticket links " + links.map(a => a.href));
    };
    await until(() => first('[data-key="b/0/m-1"] button'), "shop batch");
    first('[data-key="b/0/m-1"] button').click();
    await until(() => first("#message-story .ticket-links"), "batch links");
    checkLinks($("message-story"), catalogue[1]);
    expect(!first("#batch-messages button a"), "ticket link inside button");
    choose("legacy");
    await until(() => first('[data-key="b/0/n-1"] button'), "main batch");
    first('[data-key="b/0/n-1"] button').click();
    await until(() => first('#message-story a[href="#agent-reports/legacy/90"]'), "main batch");
    checkLinks($("message-story"), catalogue[0]);
    location.hash = "#messages/r/812?project=legacy";
    await until(() => first("#run-decision .ticket-links a"), "decision");
    checkLinks($("run-decision"), catalogue[0]);
    expect($("run-decision").textContent.includes("Sẵn sàng tạo ticket"), "decision vocabulary");
    const year = String(new Date(allRuns[0].created_at * 1000).getFullYear());
    expect($("run-meta").textContent.includes(year), "year of old run");
    location.hash = "#costs";
    await until(() => $("costs-stage-rows").rows.length === 2, "main costs");
    choose("all");
    await until(() => $("costs-ticket-rows").rows.length === 2, "all costs");
    checkLinks($("costs-ticket-rows").rows[0], catalogue[1]);
    checkLinks($("costs-ticket-rows").rows[1], catalogue[0]);
    checkLinks($("costs-turns-rows").rows[0], catalogue[1]);
    expect($("costs-ticket-rows").rows[1].cells[3].textContent === "Không áp dụng", "unsupported GĐ3");
    expect($("costs-turns-rows").textContent.includes("gặp lỗi"), "failure vocabulary");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, fixture, flow, "batches"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_monitor_partial_costs_and_unpriced_turns_in_browser(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const otherFetch = window.fetch;
window.fetch = async (path, options) => {
  if (!path.startsWith("/api/costs?")) return otherFetch(path, options);
  const data = costsOf("legacy", "gd1");
  data.missing_sources = [{ ...inShop, stage: "gd1" }];
  if (path.includes("days=1&")) {
    Object.assign(data.by_project[0], { missing_stages: ["gd1"], partial: true });
    data.missing_sources = [{ ...inMain, stage: "gd1" }];
    return new Response(JSON.stringify(data));
  }
  data.by_project.push({ ...inShop, partial: true, missing_stages: ["gd1"], turns: 0, model_turns: 0, cost_usd: null, gd1_cost_usd: null });
  for (const row of [data.summary, data.by_project[0], ...data.by_stage, ...data.by_activity, ...data.by_ticket, data.ticket_totals]) {
    Object.assign(row, { unknown_model_turns: 1, model_turns: 1, turns: 1, total_turns: 1, gd1_unknown_model_turns: 1,
      gd1_cost_usd: null, cost_usd: null, total_cost_usd: null, avg_cost_usd: null, avg_cost_per_model_turn: null,
      avg_cost_per_ticket: null, api_cost_usd: null, oauth_equivalent_usd: null });
  }
  return new Response(JSON.stringify(data));
};
"""
        flow = MONITOR_FLOW + r"""
    await until(() => $("costs-project-rows").rows.length === 2, "partial projects");
    const status = $("costs-status").textContent;
    expect(status.includes("Tạm tính") && status.includes("Microbig · GĐ1") && status.includes("1 lượt chưa có bảng giá"), status);
    expect($("costs-kpis").textContent.includes("0/1 lượt có giá"), "wrong model denominator");
    for (const id of ["costs-kpis", "costs-stage-rows", "costs-activity-rows", "costs-ticket-summary"]) {
      const text = $(id).textContent;
      expect(text.includes("Chưa có giá") && !text.includes("$0"), id + " " + text);
    }
    const [main, shopRow] = $("costs-project-rows").rows;
    expect(shopRow.textContent.includes("Thiếu GĐ1") && shopRow.cells[1].textContent === "—" && shopRow.cells[2].textContent === "—", shopRow.textContent);
    expect(main.lastElementChild.textContent === "—" && shopRow.lastElementChild.textContent === "—", "partial share");
    expect(document.documentElement.scrollWidth <= innerWidth, "horizontal overflow");
    first('[data-cost-days="1"]').click();
    await until(() => $("costs-project-rows").rows.length === 1, "one partly readable source");
    const partly = $("costs-project-rows").rows[0];
    expect(partly.cells[2].textContent.includes("Tạm tính") && partly.cells[5].textContent.includes("Tạm tính"), partly.textContent);
    location.hash = "#batches";
    await until(() => first('[data-key="b/0/m-1"] button'), "shop batch list");
    first('[data-key="b/0/m-1"] button').click();
    await until(() => $("batch-kpis").textContent.includes("GĐ3"), "shop batch");
    choose("legacy");
    await until(() => first('[data-key="b/0/n-1"] button'), "main batch list");
    first('[data-key="b/0/n-1"] button').click();
    await until(() => $("batch-kpis").textContent.includes("GĐ2") && !$("batch-content").hidden, "main batch");
    expect(!$("batch-kpis").textContent.includes("GĐ3"), "unsupported related stage");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, fixture, flow, "costs"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_every_project_is_on_the_overview_pages_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP, OVERVIEW_FLOW, "batches"), "OVERVIEW_PASS")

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
    def test_the_board_shows_who_holds_each_ticket_in_browser(self):
        for viewport in (390, 1024, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP + BOARD_PROJECT_HTTP, BOARD_FLOW, "batches"), "BOARD_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_card_is_dragged_to_its_next_step_or_up_the_line_in_browser(self):
        for viewport in (320, 390, 1024, 1440, 2048):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP + DRAG_HTTP, DRAG_FLOW, "batches"), "DRAG_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_drags_selected_cards_as_a_group_in_browser(self):
        for viewport in (320, 390, 1440):
            with self.subTest(viewport=viewport):
                mock = ANSWER_HTTP + BOARD_HTTP + DRAG_HTTP + BOARD_PROJECT_HTTP + GROUP_HTTP
                self.assertEqual(self.headless_title(viewport, mock, GROUP_FLOW, "batches"), "GROUP_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_impact_filter_emphasis_links_and_unknown_files(self):
        mock = IMPACT_HTTP + r"""
const hostile = '<img src=x onerror="bad()">', hostilePath = "src/calendar/"+hostile+".ts";
merge.title = hostile;
review.files.paths[1].path = merge.files.paths[1].path = hostilePath;
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const row = n => card("1498903305-"+n), filter = () => find('[data-key="board-impact"]');
    await until(()=>row(64), "proposal");
    expect(filter()?.textContent === "Có ảnh hưởng (2)" && row(64).parentElement.textContent.includes("Trùng 2 tệp với #72"),"exact files");
    expect(document.querySelectorAll(".board-impact").length === 2 && !find(".board img")
      && !find(".board").textContent.includes("Cùng thư mục") && !row(68).textContent.includes("Chưa đủ dữ liệu"),"compact cards");
    const related = row(72).parentElement;
    row(64).focus();
    row(64).dispatchEvent(new MouseEvent("mouseleave"));
    expect(related.hasAttribute("data-related") && getComputedStyle(row(72)).outlineStyle === "dashed"
      && !row(65).parentElement.hasAttribute("data-related"), "focus");
    row(64).blur(); expect(!related.hasAttribute("data-related"), "blur");
    row(64).dispatchEvent(new MouseEvent("mouseenter")); expect(related.hasAttribute("data-related"), "hover");
    row(64).dispatchEvent(new MouseEvent("mouseleave")); expect(!related.hasAttribute("data-related"), "leave");
    const badge = $("nav-agent-count").textContent;
    filter().click();
    expect(filter().getAttribute("aria-pressed")==="true" && document.querySelectorAll(".board-card").length===2
      && document.querySelectorAll(".board-column").length===6 && $("nav-agent-count").textContent===badge, "filter and all columns");
    pick("legacy"); await until(()=>!filter() && card("legacy-47"),"no matches");
    pick("1498903305"); await until(()=>row(65) && filter()?.getAttribute("aria-pressed")==="false","reset filter");
    row(64).click();
    const section = () => find(".ticket-impact .impact");
    await until(()=>section()?.textContent.includes("Trùng tệp"), "detail");
    const text=section().textContent;
    expect(find(".ticket-content").contains(section()) && !find("#delivery-card .ticket-impact"),"impact follows the decision");
    expect(text.includes("Ảnh hưởng tới ticket khác") && text.includes(hostile) && text.includes(hostilePath)
      && text.includes("Nên hoàn tất #72 trước.") && text.includes("Chờ bạn merge") && !section().querySelector("img"),"safe names and order "+text);
    expect(text.includes("Cùng thư mục") && text.includes("src/calendar/") && !text.includes("#66")
      && section().querySelector("a").hash==="#agent-reports/1498903305/72","related details");
    section().querySelector("a").click();
    await until(()=>find('#agent-list [aria-current="true"]')?.dataset.key==="1498903305-72","open other ticket");
    go("1498903305/68"); await until(()=>section()?.textContent.includes("Chưa đủ dữ liệu"),"unknown");
    go("1498903305/90"); await until(()=>section()?.textContent.includes("các tệp đã biết"),"known files");
    expect(!section().textContent.includes("Cùng thư mục"),"no root or src grouping");
    expect(section().closest("details") && !section().closest("details").open, "unrelated impact starts closed");
""")
        for w in (360, 390, 1641):
            with self.subTest(width=w):
                self.assertEqual(self.headless_title(w, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_impact_order_follows_actual_progress_and_the_agent_queue(self):
        mock = IMPACT_HTTP + r"""
order = [94,93];
for (const [n,state] of [[92,"executing"],[93,"queued"],[94,"queued"],[95,"awaiting-approval"]])
  reports.push(gd1(n,"Lịch "+n,state,2,{files:review.files,
    line:state==="awaiting-approval"?null:{stage:"gd3",running:state==="executing"}}));
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(()=>card("1498903305-93"),"queue");
    expect(/Trùng tệp với #\d+, #\d+ \+3/.test(card("1498903305-93").parentElement.textContent),"compact group");
    const check = async (id, earlier) => {
      go("1498903305/"+id);
      await until(()=>find('#agent-list [aria-current="true"]')?.dataset.key==="1498903305-"+id && find(".impact-row"),"open "+id);
      const rows = [...document.querySelectorAll(".ticket-impact .impact-row")];
      for (const [n,first] of earlier) {
        const pair = rows.find(r=>r.querySelector("a").hash.endsWith("/"+n));
        expect(pair?.textContent.includes(first ? "Nên hoàn tất #"+first+" trước." : "Hãy chọn thứ tự."), "order "+id+" and "+n);
      }
    };
    await check(93,[[94,94],[92,92],[64,93],[72,72]]);
    await check(92,[[72,72],[64,92],[94,92]]);
    await check(64,[[95,null]]);
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_board_card_edges_and_round_menus(self):
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("1498903305-64") && card("legacy-47"), "both projects");
    await document.fonts.ready;
    const size = innerWidth < 768 ? 44 : 32;
    const check = (selector, menus) => {
      let left, right, seen = 0;
      for (const row of document.querySelectorAll(selector)) {
        const box = row.closest(".board-column, #agent-list").getBoundingClientRect();
        const rect = s => row.querySelector(s)?.getBoundingClientRect();
        const n = rect(".card-head b"), time = rect(".card-head .agent-note"), tag = row.querySelector(".delivery-tag");
        left ??= n.left - box.left;
        right ??= box.right - time.right;
        for (const r of [n, rect(".delivery-tag"), rect("strong"), rect(".board-foot")].filter(Boolean))
          expect(Math.abs(r.left - box.left - left) < 1, "left edge " + n.x);
        expect(Math.abs(box.right - time.right - right) < 1, "time edge");
        const css = getComputedStyle(tag);
        expect(tag.clientHeight <= parseFloat(css.lineHeight) + 2 * parseFloat(css.paddingTop) + 1, tag.textContent);
        const m = rect(".icon-btn");
        if (m) {
          seen++;
          expect(m.width === size && m.height === size && Math.abs(m.y + size/2 - time.y - time.height/2) < 1, "menu");
        }
      }
      expect(left > 0 && Boolean(seen) === menus, selector);
    };
    check(".board-item", true);
    find('[data-key="board-select"]').click();
    check(".board-item", false);
    if (innerWidth >= 768) {
      go("1498903305/72");
      await until(() => find("#agent-list .card-head")?.checkVisibility(), "ticket list");
      check("#agent-list li:has(.card-head)", false);
    }
""")
        for w in (360, 390, 1366, 1920):
            with self.subTest(width=w):
                self.assertEqual(self.headless_title(w, IMPACT_HTTP, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_board_links_follow_actual_cards_scrollers_resize_and_filter(self):
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const key = n => "1498903305-"+n, item = n => card(key(n)).parentElement;
    const path = n => find('.board-links path[data-to="'+key(n)+'"]');
    const nextFrame = () => new Promise(requestAnimationFrame);
    const paint = async () => { await nextFrame(); await nextFrame(); await nextFrame(); };
    await until(()=>path(100) && path(64),"links");
    const board = find(".board"), layer = find(".board-links"), stack = find("#board-confirm .board-stack");
    expect(board.querySelectorAll("svg.board-links").length===1 && layer.getAttribute("aria-hidden")==="true"
      && getComputedStyle(layer).pointerEvents==="none" && getComputedStyle(path(100)).pointerEvents==="none","one passive layer");
    const verify = (from, to, off) => {
      const link = path(to);
      expect(link?.dataset.from===key(from) && link.hasAttribute("marker-end"),"arrow "+from+" to "+to);
      for (const n of [from,to]) {
        const point = link.getPointAtLength(n===from ? 0 : link.getTotalLength()).matrixTransform(link.getScreenCTM());
        const rect = item(n).getBoundingClientRect(), visible = item(n).closest(".board-stack").getBoundingClientRect();
        const label = find('.board-links text[data-peer="'+key(n)+'"]');
        if (off && n===off[0]) {
          const edge = off[1]==="↑" ? visible.top : visible.bottom;
          expect(label?.textContent==="#"+n+" "+off[1] && Math.abs(point.y-edge)<10
            && point.x>visible.left && point.x<visible.right, "edge "+n+" "+label?.textContent+" "+point.y+" "+edge);
        } else {
          expect(!label && Math.min(Math.abs(point.x-rect.left),Math.abs(point.x-rect.right))<2
            && point.y>=Math.max(visible.top,rect.top) && point.y<=Math.min(visible.bottom,rect.bottom),
            "wrong endpoint "+n+" "+JSON.stringify([point.x,point.y,rect.left,rect.top,rect.bottom,visible.top,visible.bottom]));
        }
      }
    };
    verify(62,100); verify(113,64,[113,"↓"]);
    const more = $("board-done").querySelector("details");
    expect(!more.open && !card(key(319)).checkVisibility() && !layer.textContent.includes("#319"),"finished tickets stay out");
    more.querySelector("summary").click(); await paint();
    expect(more.open && card(key(319)).checkVisibility() && layer.querySelectorAll("g path").length===2,"expanded without false links");
    verify(62,100); verify(113,64,[113,"↓"]);
    const middle = $("board-work").getBoundingClientRect(), body = find("#board-work .board-stack").getBoundingClientRect();
    for(let step=1;step<50;step++){
      const point = path(100).getPointAtLength(path(100).getTotalLength()*step/50).matrixTransform(path(100).getScreenCTM());
      expect(point.x<middle.left || point.x>middle.right || point.y<body.top,"crossed another card");
      expect(!document.elementFromPoint(point.x,point.y)?.closest(".board-links"),"line intercepted a click");
    }
    stack.scrollTop=stack.scrollHeight; await paint();
    verify(62,100,[100,"↑"]); verify(113,64);
    board.scrollLeft=board.scrollWidth; await paint();
    expect(board.scrollLeft>0,"horizontal scroll"); verify(62,100,[100,"↑"]); verify(113,64);
    const oldWidth=board.clientWidth;
    $("sidebar-toggle").click(); await new Promise(r=>setTimeout(r,400)); await paint();
    expect(board.clientWidth!==oldWidth,"board resized"); verify(62,100,[100,"↑"]); verify(113,64);
    find('[data-key="board-impact"]').click(); await new Promise(r=>setTimeout(r,300)); await paint();
    expect(document.querySelectorAll(".board-links g path").length===2,"redrawn after filter");
    verify(62,100); verify(113,64);
    card(key(100)).focus();
    await paint();
    expect(path(100).dataset.emphasis==="strong" && path(64).dataset.emphasis==="faint","focus emphasis");
    card(key(100)).blur(); await paint();
    expect(!path(100).dataset.emphasis,"normal after blur");
""")
        self.assertEqual(self.headless_title(1641, LINK_HTTP, flow, "agent-reports", 893, frames=True), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_many_links_only_light_up_on_demand_and_ties_have_no_arrow(self):
        mock = IMPACT_HTTP + r"""
tickets.find(t=>t.number===64).updated_at=iso(180);
for (const n of [92,93,94]) reports.push(gd1(n,"Lịch "+n,"awaiting-approval",2,
  {files:review.files,can_cancel:true,actions:["approve"],updated_at:iso(n===92 ? 170 : 2)}));
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const links = () => [...document.querySelectorAll(".board-links g path")];
    const self = () => card("1498903305-64");
    await until(()=>self() && find(".board-links"),"group");
    const frame = async () => { await new Promise(requestAnimationFrame); await new Promise(requestAnimationFrame); };
    await frame(); expect(!links().length,"busy board");
    self().dispatchEvent(new MouseEvent("mouseenter")); await frame();
    expect(links().length===4 && links().every(p=>[p.dataset.from,p.dataset.to].includes("1498903305-64")),"hover pairs");
    const tie = links().find(p=>p.dataset.to==="1498903305-92");
    const mine = $("board-mine").getBoundingClientRect();
    expect(tie && !tie.hasAttribute("marker-end") && tie.getBoundingClientRect().right<=mine.left+16,"same column and tie");
    self().dispatchEvent(new MouseEvent("mouseleave")); await frame();
    expect(!links().length,"no hover");
    self().focus(); await frame(); expect(links().length===4,"keyboard pairs"); self().blur();
    find('[data-key="board-select"]').click(); self().click(); await frame();
    expect(links().length===4 && self().getAttribute("aria-pressed")==="true","selected pairs");
    find('[data-key="board-impact"]').click(); await frame();
    expect(links().length===10,"all filtered pairs");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports", frames=True), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_impact_text_jumps_without_dragging_opening_or_selecting(self):
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(()=>find(".board-links"),"links");
    const row = n => card("1498903305-"+n).parentElement;
    const jump = row(64).querySelector(".board-impact button"), phone = innerWidth<768;
    await new Promise(requestAnimationFrame);
    if (phone) expect(!find(".board-links g path") && !visible(find(".board-links")),"no mobile lines");
    const event = type => jump.dispatchEvent(new PointerEvent(type,{bubbles:true,isPrimary:true,
      pointerId:3,pointerType:phone?"touch":"mouse",button:0,clientX:type==="pointermove"?90:65,clientY:200}));
    event("pointerdown");
    if(phone) await new Promise(r=>setTimeout(r,350));
    event("pointermove");
    expect(!find(".board-ghost") && !find(".is-dragging"),"text cannot lift the card");
    event("pointerup"); jump.click();
    await until(()=>row(113).hasAttribute("data-arrived"),"peer indicated");
    const box = row(113).getBoundingClientRect(), stack = row(113).closest(".board-stack").getBoundingClientRect();
    expect(document.activeElement===card("1498903305-113") && box.left>=0 && box.right<=innerWidth+1 && box.top>=stack.top-1
      && box.bottom<=Math.min(innerHeight,stack.bottom)+1 && (!phone || find(".board").scrollLeft>0),"jump to visible ticket");
    expect(location.hash==="#agent-reports" && !$("delivery-confirm").open && !find(".board-card[aria-pressed=true]"),"jump only");
    await until(()=>!row(113).hasAttribute("data-arrived"),"temporary mark");
""")
        for w in (360, 390, 1641):
            with self.subTest(width=w):
                self.assertEqual(self.headless_title(w, LINK_HTTP, flow, "agent-reports", 844, frames=True), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_filtered_drag_keeps_the_complete_queue_and_its_positions(self):
        mock = IMPACT_HTTP + r"""
order = [93,94,95,96,97,69,70,71];
for (const n of order.slice(0,5)) reports.push(gd1(n,"Lịch "+n,"queued",2,{
  line:{stage:"gd3",running:false}, can_cancel:true, files:[94,96].includes(n) ? files("plan","src/form/Day.ts") : undefined
}));
"""
        flow = DRAG_START + r"""
    document.querySelector('[data-key="board-impact"]').click();
    expect(line()==="#94,#96" && card(94).textContent.includes("Thứ 2") && card(96).textContent.includes("Thứ 4"),"positions "+line());
    await lift(96);
    expect(getComputedStyle(document.querySelector(".board-links")).visibility==="hidden" || kind==="touch","hide while dragging");
    drop([middle(card(94))[0],card(94).getBoundingClientRect().top+8]);
    await until(()=>posted.length,()=>line()+" "+$("delivery-view").textContent.slice(0,80));
    expect(posted[0][0]==="/api/agent-reports/order" && posted[0][1].seen.join()==="93,94,95,96,97,69,70,71"
      && posted[0][1].order.join()==="93,96,94,95,97,69,70,71","queue "+JSON.stringify(posted));
    clean("filtered drag");
    expect(getComputedStyle(document.querySelector(".board-links")).visibility==="visible","restore after drop");
    document.title = "FILTER_PASS";
  } catch (error) { document.title = "FILTER_FAIL " + error.message; }
})();
"""
        for w in (390, 1440):
            with self.subTest(width=w):
                self.assertEqual(self.headless_title(w, mock, flow, "batches"), "FILTER_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_impact_in_single_and_group_confirmations_including_internal_pairs(self):
        mock = IMPACT_HTTP + GROUP_HTTP + r"""
const patchTicket = tickets.find(t=>t.number===68);
Object.assign(patchTicket,{patch:"+ sửa lịch",files:files("patch","src/shop/Cart.ts")});
tickets.push({...patchTicket,number:80,title:"Đổi giá bán"});
review.files = reports.find(t=>t.number===73).files = files("plan","src/form/Field.ts");
reports.find(t=>t.number===74).files = files("plan","src/form/Other.ts");
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(()=>card("1498903305-64"),"proposal");
    const button = name => find('[data-key="'+name+'"]'), dialog = $("delivery-confirm");
    // As in the drag flow, send exactly one close event per dialog under virtual time.
    addEventListener("close", e => { if (e.isTrusted && e.target === dialog) e.stopImmediatePropagation(); }, true);
    for (const [action,n,peer,path] of [["approve",64,73,"Field.ts"],["approve_patch",68,80,"Cart.ts"],["merge",72,82,"Booking.tsx"]]) {
      for (const group of [false,true]) {
        if (group) {
          button("board-select").click();
          for (const id of [n,peer]) card("1498903305-"+id).click();
          button("board-actions").click();
        } else button("more-1498903305-"+n).click();
        const option = find('.board-menu[open] [data-operation="'+action+'"]');
        expect(option && !option.disabled,"allowed "+action);
        option.click();
        await until(()=>dialog.open,"open "+action);
        const warning = dialog.querySelector(".impact");
        expect(warning?.textContent.includes("Trùng tệp") && warning.textContent.includes("#"+peer) && warning.textContent.includes(path)
          && warning.textContent.includes("phân tích lại") && !warning.textContent.includes("Cùng thư mục")
          && warning.querySelectorAll(".impact-row").length===1 && !$("delivery-ok").disabled, "one advisory "+action+" "+group+" "+warning?.textContent);
        expect(!group || warning.textContent.includes("#"+n), "both selected numbers");
        expect(dialog.scrollWidth<=dialog.clientWidth+1,"dialog width");
        $("delivery-cancel").click(); dialog.dispatchEvent(new Event("close"));
        if(group) button("board-select").click();
      }
    }
""")
        for w in (390, 1440):
            with self.subTest(width=w):
                self.assertEqual(self.headless_title(w, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_board_uses_the_space_after_the_tools_and_headers_stay_above_the_cards(self):
        mock = TICKET_HTTP + BOARD_SCROLL_HTTP + r"""
const withAlerts = window.fetch;
window.fetch = async (path, options) => {
  const response = await withAlerts(path, options);
  if (path !== "/api/delivery") return response;
  const data = await response.json();
  data.overview.alerts = [{ticket: 62, kind: "merge_unknown", first_at: now}];
  return new Response(JSON.stringify(data));
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("1498903305-100"), "long lines");
    await document.fonts.ready;
    const panel = $("agent-dashboard"), view = $("delivery-view"), board = find(".board");
    expect(!/Cảnh báo Admin|Chế độ cho ticket mới|Giao hàng ·/.test(view.textContent), "project panels on board");
    expect(find(".board-warnings")?.textContent.includes("Cần kiểm tra") && card("1498903305-62").textContent.includes("Đang merge"), "warnings and state");
    const phone = innerWidth < 768;
    if (!phone) {
      for (const box of [document.documentElement, panel, view])
        expect(box.scrollHeight <= box.clientHeight + 1, "outer scroll " + box.id);
    } else {
      expect(board.offsetHeight > innerHeight - 22 * 16 && getComputedStyle(board).scrollSnapType.includes("x"), "taller phone board with snap");
      panel.scrollTop = panel.scrollHeight;
    }
    expect(Math.abs(innerHeight - board.getBoundingClientRect().bottom) <= 16, "bar at window bottom");
    expect(board.offsetHeight >= 240 && (innerWidth >= 1920 || board.scrollWidth > board.clientWidth), "scroll inside board");
    find('[data-key="status-confirm"]').click();
    const heading = find("#board-confirm h3"), stack = find("#board-confirm .board-stack");
    const top = heading.getBoundingClientRect().top;
    window.scrollBy(0, 68); view.scrollTop = 68; stack.scrollTop = stack.scrollHeight;
    const edge = heading.getBoundingClientRect(), last = [...stack.querySelectorAll(".board-card")].at(-1);
    expect(edge.top === top && edge.top >= find(".app-topbar").getBoundingClientRect().bottom
      && heading.contains(document.elementFromPoint(edge.left+20, edge.top+12)), "header covered");
    expect(stack.scrollTop > 0 && last.getBoundingClientRect().bottom <= Math.min(innerHeight, stack.getBoundingClientRect().bottom)+1, "last card");
""")
        for w, h in ((1366, 768), (1641, 893), (1920, 1080), (360, 800), (390, 844)):
            with self.subTest(width=w, height=h):
                self.assertEqual(self.headless_title(w, mock, flow, "agent-reports", h), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_board_scroll_and_sheet_on_long_columns_in_browser(self):
        for viewport in (320, 390, 768, 1024):
            with self.subTest(viewport=viewport):
                mock = ANSWER_HTTP + BOARD_HTTP + DRAG_HTTP + BOARD_SCROLL_HTTP
                self.assertEqual(self.headless_title(viewport, mock, BOARD_SCROLL_FLOW, "batches"), "SCROLL_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_board_project_fits_beside_the_area_without_repeating_the_name_in_browser(self):
        mock = TICKET_HTTP.replace("Nexora", "telegram-agent") + r"""
Object.assign(mainRows[0], { title: "[task] xem video này đã up dùng được ko — video này đã up", headline: "Kiểm tra video đã tải lên" });
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("legacy-47") && card("1498903305-47"), "both projects");
    pick("legacy");
    await until(() => visible($("agent-scope")), "read-only project");
    await document.fonts.ready;
    const picker = $("board-project");
    expect(picker.selectedOptions[0].text === "telegram-agent" && visible(picker), "project name");
    expect(!visible(find(".board-project .control-full")), "clipped project repeated on a new line");
    expect(!visible($("delivery-stop")) && !visible($("delivery-phase")), "GĐ2 only");
    $("agent-scope-clear").click();
    expect(picker.value === "all" && document.activeElement === picker, "return to all projects");
    const row = card("legacy-47");
    expect(row.querySelector("strong").textContent === mainRows[0].headline && !row.textContent.includes("[task]"), "concise card");
    row.click();
    await until(() => find("#delivery-card h2")?.textContent.includes(mainRows[0].headline), "same headline in detail");
    expect(find("#delivery-card h2").title === mainRows[0].title, "original title available");
""")
        for viewport in (320, 390, 768, 1440, 1920):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_board_without_delivery_and_old_ticket_addresses_in_browser(self):
        mock = TICKET_HTTP + r"""
configured = false;
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("legacy-47") && card("1498903305-47"), "both projects");
    expect(visible($("board-project")) && !visible($("delivery-stop")) && !visible($("delivery-tab-pr")), "GĐ3 not configured");
    expect($("delivery-view").textContent.includes("Đang hiện 3/51") && $("delivery-view").textContent.includes("/101"), "limits");
    expect($("delivery-notice").textContent.includes("Chưa cấu hình"), "not a disabled policy");
    pick("legacy");
    expect(!visible($("nav-agent-count")) && find(".board-warnings").textContent.includes("#88")
      && card("legacy-88").querySelector('[data-tone="danger"]'), "only a warning");
    expect(card("legacy-89").querySelector('[data-tone="hold"]').textContent === "Chờ hạn mức", "quota on card");
    for (const key of ["mine", "confirm", "ship", "cancel"]) expect($("board-" + key).textContent.includes("Không áp dụng"), key);
    card("legacy-89").click();
    await until(() => find('#ticket-steps .gd2-step[data-state="hold"]'), "waiting step");
    expect(!$("agent-body").textContent.includes("quota") && !$("agent-body").querySelector(".gd2-pulse-dot")
      && $("agent-body").textContent.includes("21 giờ"), "wait reason");
    go("legacy/3");
    await until(() => $("agent-body").textContent.includes("Dòng thứ ba vẫn còn"), "outside 50");
    expect(find('#ticket-steps .gd2-step[data-state="skipped"]') && $("agent-body").textContent.includes("Đọc lịch hẹn"), "old trace");
    expect(!traffic.includes("/api/agent-reports/3"), "no report lookup for main");
    go("34");
    await until(() => $("agent-body").textContent.includes("Báo cáo cũ"), "outside 100");
    expect(location.hash === "#agent-reports/1498903305/34", "old address");
""")
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_ticket_read_errors_are_independent_and_recoverable_in_browser(self):
        mock = TICKET_HTTP + r"""
bad.add("/api/agent-reports");
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const notice = $("delivery-notice");
    await until(() => card("legacy-47") && card("1498903305-68"), "surviving sources");
    expect(!card("1498903305-47")?.textContent.includes("Cần bổ sung") && notice.textContent.includes("báo cáo Agent"), "report outage");
    bad.clear(); bad.add("/api/gd2/progress?board=1"); notice.querySelector("button").click();
    await until(() => card("1498903305-65") && notice.textContent.includes("tiến trình GĐ2"), "board outage");
    expect(card("legacy-47") && notice.textContent.includes("Lần đọc thành công"), "retained data");
    bad.clear(); bad.add("/api/delivery"); refresh();
    await until(() => notice.textContent.includes("trạng thái GĐ3"), "delivery outage");
    expect(card("1498903305-68") && !card("1498903305-68").closest("[data-drag]"), "stale action disabled");
    bad.clear(); bad.add(path47); card("legacy-47").click();
    await until(() => find('#delivery-notice [data-tone="danger"]'), "read failure");
    expect(!find(".delivery-toast") && location.hash === "#agent-reports/legacy/47", "single error with address");
    bad.clear(); $("delivery-notice").querySelector("button").click();
    await until(() => $("agent-body").textContent.includes(mainRows[0].title), "retry");
    go("legacy/2");
    await until(() => $("agent-body").textContent.includes("Chưa có tiến trình"), "empty");
    expect(!$("agent-body").textContent.includes("Không tải được") && !find('#agent-body [role="alert"]'), "different empty state");
""")
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_ticket_inline_decision_keeps_text_and_uses_the_session_model(self):
        mock = TICKET_HTTP + r"""
const hostile = '<img src=x onerror="window.attacked=true">' + "A".repeat(160);
const proof = "https://github.com/user-attachments/assets/aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb";
let version = 1;
report.progress = ["gd2"];
report.models = {analysis:{model:"gpt-6.3-astra",effort:"high"}, execution:{model:"another",effort:"low"}};
report.issue_url = "https://github.com/PersonalProjectJob/microbig/issues/47";
report.original = {...ticket.source, text: "Yêu cầu " + hostile, images:[
  {label: "Ảnh gốc", url: proof}, {label:"bad",url:"javascript:alert()"}, {label:"bad2",url:"https://evil.example/a.png"}]};
report.plan.proposed.push(hostile, "Ba", "Bốn", "Năm");
report.plan.options.push("Giữ ảnh " + hostile);
ticket.title += " " + hostile;
const originalFetch = window.fetch;
window.fetch = (path, options) => {
  if (path.endsWith("/47/progress")) return Promise.resolve(new Response(JSON.stringify({...shop,number:47,state:report.state,
    gd2:{status:"published",provider:"antigravity",model:"gemini-helium",started_at:now-90,finished_at:now-61,
      updated_at:now-60,verdict:hostile,turn:version,usage:{tokens_in:1111},trace_steps:[],
      result_summary:"- **Lý do:** Một\n- **Kết luận:** Hai\n- **Đề xuất:** Ba\n- **Tệp:** " + hostile}})));
  return originalFetch(path, options);
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const decision = await until(() => $("ticket-decision"), "decision");
    const detail = find(".agent-detail"), tech = find('details[data-key="technical"]'), status = $("ticket-state");
    await until(() => tech.textContent.includes("antigravity · gemini-helium"), "actual model");
    const title = find("#delivery-card h2"), bar = find("#ticket-steps .gd2-stepper");
    expect(!find("#delivery-card .delivery-tag") && !title.textContent.includes(status.textContent)
      && title.getAttribute("aria-describedby") === "ticket-state" && title.nextElementSibling.href === report.issue_url, "one heading");
    expect(status.textContent === "Cần bổ sung thông tin" && bar.dataset.current === "2"
      && bar.querySelector("[aria-current]").closest("li").dataset.state === "wait", "waiting at GĐ2");
    expect(detail.querySelectorAll(".gd2-stepper").length === 1 && bar.children.length === 7, "one timeline");
    expect(!tech.open && tech === find(".ticket-content").lastElementChild && !tech.textContent.includes("gpt-6.3-astra")
      && !detail.innerText.includes("main @") && !detail.innerText.includes("gemini-helium"), "closed technical details");
    expect(find("#ticket-source a").href === proof && $("ticket-source").querySelectorAll("a").length === 1
      && !find(".agent-detail img") && !window.attacked, "only the bound picture, no executable markup");
    expect(find("#ticket-proposal").innerText.includes("Giữ khung") && !find("#ticket-proposal").innerText.includes("Năm")
      && find("#ticket-proposal").textContent.includes("Năm"), "full proposal retained");
    const results = $("ticket-analysis");
    expect(results.innerText.includes("Hai") && results.innerText.includes("Ba") && !results.innerText.includes("Một")
      && results.textContent.includes("Một"), "long result folded");
    const box = $("agent-answer");
    expect(decision.contains(box) && decision.querySelectorAll(".delivery-primary").length === 1 &&
      decision.querySelectorAll(".agent-picks button").length === 2 && decision.innerText.includes("Ảnh tách nền"), "inline choices");
    const wide = innerWidth >= 1100;
    const surface = find(".ticket-content").getBoundingClientRect(), side = decision.getBoundingClientRect();
    expect(wide ? side.left > surface.right && getComputedStyle(decision).position === "sticky" : side.bottom <= surface.top, "decision placement");
    expect(detail.scrollWidth <= detail.clientWidth + 1 && decision.scrollWidth <= decision.clientWidth + 1, "no clipped text");
    const note = find('[data-key="step-1"]');
    note.focus();
    expect(visible($("step-note-1")) && $("step-note-1").textContent.includes("gemini-helium")
      && $("step-note-1").textContent.includes("29") && !find("#ticket-steps img"), "real note");
    note.dispatchEvent(new KeyboardEvent("keydown", {key:"Escape",bubbles:true}));
    expect(!visible($("step-note-1")), "note dismissed");
    note.dispatchEvent(new KeyboardEvent("keydown", {key:"ArrowLeft",bubbles:true}));
    expect(document.activeElement.dataset.key === "step-0", "arrow navigation");
    note.click();
    expect(document.activeElement === decision, "current step goes to decision");
    tech.open = true;
    results.querySelector("details").open = true;
    box.focus(); box.value = "Đang gõ tiếng Việt"; box.dispatchEvent(new Event("input")); box.setSelectionRange(2, 8);
    const scroller = innerWidth < 768 ? $("agent-dashboard") : detail;
    scroller.scrollTop = 54;
    const y = scroller.scrollTop;
    version = 8; report.attempts++; refresh();
    await until(() => tech.textContent.includes("8 vòng"), "updated session without replacing the answer");
    expect(document.activeElement === box && box.value === "Đang gõ tiếng Việt" && box.selectionStart === 2 && box.selectionEnd === 8
      && tech.open && $("ticket-analysis").querySelector("details").open && scroller.scrollTop === y, "draft/focus/scroll/disclosures");
    expect(bar === find("#ticket-steps .gd2-stepper") && !visible($("decision-dock")), "no repeated emphasis or dock over keyboard");
    bad.add("/api/agent-reports/47"); bad.add("/api/delivery/tickets/47");
    refresh();
    await until(() => $("delivery-notice").textContent.includes("báo cáo"), "load failure while typing");
    expect(document.activeElement === box && box.isConnected && box.value === "Đang gõ tiếng Việt", "outage lost draft");
    bad.clear(); version = 9; refresh();
    await until(() => tech.textContent.includes("9 vòng"), "recovery");
    if (innerWidth < 768) {
      for (const button of bar.querySelectorAll("button")) {
        const rect = button.getBoundingClientRect();
        expect(rect.width >= 44 && rect.height >= 44, "step hit area");
      }
      box.blur();
      scroller.scrollTop = scroller.scrollHeight;
      scroller.dispatchEvent(new Event("scroll"));
      expect(visible($("decision-jump")) && scroller.getBoundingClientRect().bottom <= $("decision-dock").getBoundingClientRect().top + 1,
        "dock has its own space");
      $("decision-jump").click();
      expect(document.activeElement === decision && document.querySelectorAll("#agent-answer").length === 1, "jump without duplicate controls");
    }
""")
        for viewport in (360, 390, 1366, 1920):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports/1498903305/47"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_ticket_step_line_states_updates_and_reduced_motion(self):
        mock = TICKET_HTTP + r"""
report.progress = ["gd2"];
const progress = {...activeProgress,...shop,updated_at:now-10,status:"running",last_detail:"Đang kiểm tra"};
Object.assign(report,{state:"running",actions:[],answerable:false});
const load = window.fetch;
window.fetch = (path,options) => {
  if(path.endsWith("/47/progress") && !bad.has(path)) return Promise.resolve(new Response(JSON.stringify({...shop,number:47,
    state:report.state, gd2:progress})));
  return load(path, options);
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const steps = () => find("#ticket-steps .gd2-stepper");
    const current = () => steps()?.querySelector("[aria-current=step]")?.closest("li");
    const stage = async (n, state) => {
      await until(() => current()?.dataset.state === state && steps().dataset.current === String(n), state + " at " + n);
      const dots = [...steps().querySelectorAll(".gd2-step-dot")], lines = [...steps().querySelectorAll(".gd2-step-line")];
      expect(dots.length === 7 && lines.length === 6 && steps().querySelectorAll(".filled").length === n-1, "one line per gap to " + n);
      lines.forEach((line, i) => {
        const box = line.getBoundingClientRect(), a = dots[i].getBoundingClientRect(), b = dots[i+1].getBoundingClientRect();
        expect(box.width > 0 && box.left >= a.right && box.right <= b.left && box.top > a.top && box.bottom < a.bottom
          && line.classList.contains("filled") === (i < n-1), "line stops at current, gap " + i);
      });
      expect(!steps().querySelector("button:not([aria-controls])") && !steps().querySelector("button:not([aria-describedby])"), "button targets");
    };
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const animation = () => getComputedStyle(current().querySelector(".gd2-step-line"), "::after").animationName;
    await stage(2,"active");
    expect(!find(".filling, .completed") && animation() === (reduced ? "none" : "ticket-flow"), "only current Agent animates");
    expect(!steps().lastElementChild.querySelector("button") && steps().lastElementChild.dataset.state === "pending", "empty future is not a button");
    const line = current().querySelector(".gd2-step-line");
    Object.defineProperty(document,"hidden",{configurable:true,value:true});
    document.dispatchEvent(new Event("visibilitychange"));
    expect(reduced || getComputedStyle(line,"::after").animationPlayState==="paused","work stops in a hidden tab");
    delete document.hidden; document.dispatchEvent(new Event("visibilitychange"));
    expect(reduced || getComputedStyle(line,"::after").animationPlayState==="running","resume only in a visible tab");
    progress.turn = 7; progress.updated_at++; refresh();
    await until(() => $("agent-body").textContent.includes("7 vòng"), "poll");
    expect(current().contains(line), "poll restarted the active line");
    progress.updated_at = now-1900; refresh();
    await stage(2,"hold");
    expect(animation() === "none", "stale session stopped");
    progress.updated_at = now; refresh();
    await stage(2,"active");
    bad.add("/api/agent-reports/47/progress"); refresh();
    await until(() => find(".progress-error"), "unreadable");
    await stage(2,"hold");
    expect(animation() === "none" && visible(find(".progress-error")), "visible error stopped animation");
    bad.clear(); Object.assign(progress, {status:"failed",error:"Dừng vì lỗi đọc dữ liệu"});
    Object.assign(report, {state:"waiting-gd2",gd2_state:"failed"}); refresh();
    await stage(2,"failed");
    expect(current().querySelector(".gd2-step-dot").textContent === "!" && animation() === "none", "failure icon");
    Object.assign(progress,{status:"published",error:"",finished_at:now});
    Object.assign(report,{state:"gd2-unclear",gd2_state:"published",answerable:true}); refresh();
    await stage(2,"wait");
    const waiting = current().querySelector(".gd2-step-dot");
    expect(waiting.textContent === "?" && getComputedStyle(waiting).animationIterationCount === "1", "one emphasis");
    // The report and its separate progress request can finish in the same frame. The new
    // analysis then replaces the proposal as the GĐ2 target, without restarting the animation.
    Object.assign(report,{state:"awaiting-approval",actions:["approve","reject"]});
    progress.result_summary = "- **Kết luận:** Đã kiểm tra khung ảnh.";
    refresh();
    await stage(3,"wait");
    await until(() => find('#ticket-steps [data-key="step-1"][aria-controls="ticket-analysis"]'), "analysis target");
    const filled = find("#ticket-steps .filling"), check = find("#ticket-steps .completed");
    expect(filled && check.textContent === "✓" && getComputedStyle(filled,"::before").animationName === (reduced ? "none" : "ticket-fill")
      && getComputedStyle(check).animationName === (reduced ? "none" : "ticket-check"), "one completion");
    const analysis = find('#ticket-steps [data-key="step-1"]');
    analysis.focus();
    progress.result_summary = ""; progress.turn = 9; refresh();
    await until(() => $("agent-body").textContent.includes("9 vòng"), "next poll");
    expect(filled === find("#ticket-steps .filling") && check === find("#ticket-steps .completed"), "poll replayed completion");
    expect(document.activeElement === analysis && analysis.getAttribute("aria-controls") === "ticket-proposal", "retarget without losing focus");
    analysis.click();
    expect(document.activeElement === $("ticket-proposal"), "follow the current target");
    Object.assign(report,{state:"rejected",actions:[],answerable:false}); refresh();
    await stage(3,"skipped");
    expect(current().querySelector(".gd2-step-dot").textContent === "–", "skipped icon");
    go("1498903305/68"); await stage(4,"wait");
    go("1498903305/72"); await stage(5,"wait");
    expect(!find("#ticket-steps .filling"), "no animation for an earlier ticket");
    $("ticket-pr").open = false;
    find('#ticket-steps [data-key="step-5"]').click();
    expect($("ticket-pr").open && document.activeElement === $("ticket-deploy"), "open nested PR evidence");
    Object.assign(merge,{state:"deploy_wait",step:6,actions:["recheck"]}); refresh();
    await stage(6,"hold");
    go("1498903305/61"); await stage(7,"wait");
    go("1498903305/63"); await stage(7,"done");
    expect(steps().querySelectorAll('[data-state="done"]').length === 7, "completed");
""")
        for viewport, reduced in ((360, False), (390, True), (1366, False)):
            with self.subTest(viewport=viewport):
                flags = ("--force-prefers-reduced-motion",) if reduced else ()
                scenario = flow.replace("await stage(2,\"active\");", "expect(reduced, 'motion preference'); await stage(2,\"active\");", 1) if reduced else flow
                self.assertEqual(self.headless_title(viewport, mock, scenario, "agent-reports/1498903305/47", browser_flags=flags), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_ticket_heading_keeps_the_state_in_the_decision_on_every_tab(self):
        mock = TICKET_HTTP + r"""
merge.paused=true;
merge.actions=["resume_ticket"];
merge.pr[0].url="javascript:alert(1)";
merge.title="Một tiêu đề rất dài cần xuống dòng trên điện thoại mà vẫn đọc được liên kết GitHub";
merge.history=[{action:"merge",actor:"admin-ui.0",at:now-500,after:"merging"}];
Object.assign(review,{actions:["approve","reject"],answerable:true,models:{analysis:{model:"chosen", effort:"high"}}});
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const state = async (word, project, step) => {
      const label = await until(() => $("ticket-state")?.textContent === word && $("ticket-state"), word);
      const title = find("#delivery-card h2"), header = $("delivery-card");
      const bar = find("#ticket-steps .gd2-stepper");
      expect(title.getAttribute("aria-describedby") === label.id && $("ticket-decision").contains(label), "accessible state " + word);
      expect(!header.textContent.replace(title.textContent, "").includes(word) && !header.querySelector(".delivery-tag") &&
        header.querySelector(".agent-note").textContent === project && !header.textContent.includes("merge thủ công"), "quiet header " + word);
      expect(bar?.children.length === 7 && bar.dataset.current === String(step) && bar.querySelectorAll("[aria-current]").length === 1,
        "same steps " + word);
    };
    await state("Đã tạm dừng","Microbig",5);
    for (const tab of ["pr","ticket","reply"]) {
      const button = await until(() => $("delivery-tab-"+tab), tab);
      button.click();
      await state("Đã tạm dừng","Microbig",5);
      expect(find("#delivery-card h2 + a").textContent === "GitHub" && !find('.agent-detail a[href^="javascript:"]'), "links");
      expect(find('details[data-key="technical"]').textContent.includes("merge thủ công") &&
        !find(".agent-detail").innerText.includes("merge thủ công"), "technical details closed");
      expect($("step-note-4").textContent.includes("Bạn") && !$("step-note-4").textContent.includes("admin-ui"), "who acted");
    }
    go("1498903305/64"); await state("Chờ duyệt đề xuất","Microbig",3);
    const options = find('details[data-key="adjust-proposal"]');
    expect(options && !options.open && !$("ticket-planned").textContent.includes("chosen"), "no assumed model");
    options.querySelector("summary").click();
    expect(visible($("agent-answer")) && visible(find('#ticket-decision [data-key="action-answer"]')), "ask for changes in card");
    go("1498903305/66"); await state("Ticket đã đóng","Microbig",2);
    go("1498903305/67"); await state("Agent gặp lỗi","Microbig",4);
    Object.assign(merge,{paused:false,state:"cancelled",actions:[]});
    go("1498903305/72"); await state("Đã hủy","Microbig",5);
    Object.assign(merge,{state:"unknown"});refresh();
    await state("Chưa xác định","Microbig",5);
    go("legacy/47"); await state("Đang tái hiện lỗi","Nexora",2);
    activeProgress.stage="codex";refresh(); await state("Đang phân tích","Nexora",2);
    go("legacy/89"); await state("Chờ hạn mức","Nexora",2);
    go("legacy/88"); await state("GĐ2 gặp lỗi","Nexora",2);
    go("legacy/2"); await state("Chưa có tiến trình GĐ2","Nexora",2);
""")
        for viewport in (360, 390, 1366):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports/1498903305/72"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_ticket_roles_and_named_decisions_survive_refresh(self):
        mock = TICKET_HTTP + r"""
const personalFetch = window.fetch;
const person = {name:"Minh",role:"ROLE",projects:[shop.project_id],merge:[],csrf_token:rev};
const named = reports.find(row => row.number === 72);
const waitingReply = tickets.find(row => row.number === 61);
Object.assign(waitingReply, {auto:{send:false,merge:false}, actions:person.role==="viewer"?[]:["approve_send"],
  draft:{revision:3,text:"Đã cập nhật giao diện."}});
Object.assign(named,{decision_actor_name:"Lan",decision_action:"approve",decided_at:now-480,
  decision_history:[{actor_name:"Lan",action:"approve",at:now-480},{actor_name:"Hà",action:"answer",at:now-720}]});
Object.assign(merge,{reason:"merge_permission",needs_owner_merge:true,actions:person.role==="viewer"?[]:["stop_ticket"],
  history:[{action:"create_pr",actor:"admin-ui.abcdef123456",actor_name:"Hà",at:now-150}]});
window.fetch = async (path, options) => {
  if(path==="/api/me")return new Response(JSON.stringify(person));
  if(path==="/api/projects")return new Response(JSON.stringify({complete:true,
    projects:[{...shop,repo:"PersonalProjectJob/microbig",stages:["gd1","gd2","gd3"],owner_decisions:true}]}));
  return personalFetch(path.replace("?project="+shop.project_id,""),options);
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const cardNode = await until(()=>$("ticket-decision"),"decision");
    expect(!visible($("delivery-stop")) && $("delivery-tab-config").hidden
      && $("delivery-area").querySelector('[value="config"]').hidden,"settings");
    expect(cardNode.textContent.includes("Cần Chủ merge") && cardNode.textContent.includes("quyền đã bị thu hồi"),"permission");
    expect(!find('[data-key="action-merge"]') && !find('[data-key="action-create_pr"]'),"no owner actions");
    expect($("step-note-2").textContent.includes("Lan") && $("step-note-4").textContent.includes("Hà")
      && !$("step-note-4").textContent.includes("Bạn"),"step actors");
    const history = () => find('[data-key="decisions"]');
    history().querySelector("summary").click();
    expect(history().innerText.includes("Lan") && history().innerText.includes("Hà"),"decision history");
    named.decision_history[0].actor_name="Lan Anh";refresh();
    await until(()=>history()?.open && history().innerText.includes("Lan Anh"),"history remains open");
    if(person.role==="viewer"){
      expect(!find("#ticket-decision button") && cardNode.textContent.includes("chờ Chủ"),"viewer read only");
      go("1498903305/64");
      await until(()=>$("ticket-state")?.textContent==="Cần phân tích lại","proposal");
      expect(!find("#ticket-decision button") && $("ticket-decision").textContent.includes("Chủ hoặc Người duyệt"),"viewer proposal");
    }else expect(find('#ticket-decision [data-key="action-stop_ticket"]'),"reviewer can stop this ticket");
    go("1498903305/61");
    await until(()=>$("ticket-decision")?.textContent.includes("Chờ Chủ hoặc Người duyệt gửi"),"manual reply");
    expect(Boolean(find('#ticket-decision [data-key="action-approve_send"]')) === (person.role==="reviewer"),"send rights");
    expect(!find('#ticket-decision [data-key="action-skip"]'),"skip belongs to the Owner");
""")
        for role in ("viewer", "reviewer"):
            with self.subTest(role=role):
                self.assertEqual(self.headless_title(390, mock.replace("ROLE", role), flow,
                                                     "agent-reports/1498903305/72"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
    def test_ticket_confirmation_scope_duplicate_clicks_and_next_ticket(self):
        mock = TICKET_HTTP + r"""
const sentToServer = [], beforeAction = window.fetch;
let stopped = false, dropReply = false, hold;
Object.assign(review,{actions:["approve","reject","refresh"]});
const responseTicket = tickets.find(t=>t.number===61);
Object.assign(responseTicket,{draft:{text:"Đã sửa nút gửi.",revision:3,draft_sha:rev},source:{...ticket.source,source_sha:rev}});
window.fetch = async (path, options={}) => {
  if (options.method === "POST") {
    const body=JSON.parse(options.body);
    sentToServer.push([path,body,options.headers["X-CSRF-Token"]]);
    if(dropReply)throw new Error("Lost answer");
    if(body.action==="approve"){
      await new Promise(r=>{hold=r});
      Object.assign(review,{state:"queued",actions:[],answerable:false});
    }
    if(body.action==="emergency_stop")stopped=true;
    return new Response(JSON.stringify({accepted:true}),{status:202});
  }
  const reply=await beforeAction(path,options);
  if(path==="/api/delivery"){
    const data=await reply.json();
    data.overview.policy.stopped=stopped;
    return new Response(JSON.stringify(data));
  }
  return reply;
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const dialog = $("delivery-confirm");
    const action = name => find('[data-key="action-'+name+'"]');
    const cancel = () => { $("delivery-cancel").click(); dialog.dispatchEvent(new Event("close")); };
    const confirm = (name,n,what) => {
      action(name).click();
      expect(dialog.open && dialog.textContent.includes("Microbig") && dialog.textContent.includes("#"+n) &&
        dialog.textContent.includes(what) && !visible($("delivery-confirm-password")) && $("delivery-confirm-password").disabled &&
        !sentToServer.length, "review scope "+name);
    };
    await until(() => action("approve"), "approval");
    confirm("reject",64,"Agent không sửa"); cancel();
    find('details[data-key="other-actions"]').open=true;
    confirm("cancel",64,"GitHub"); cancel();
    go("1498903305/72"); await until(()=>action("merge"),"merge");
    confirm("merge",72,"khách hàng"); cancel();
    go("1498903305/61"); await until(()=>action("approve_send"),"reply");
    confirm("approve_send",61,"Đã sửa nút gửi.");
    expect(dialog.textContent.includes("121"), "source message missing"); cancel();
    go("1498903305/64"); await until(()=>action("approve"),"back");
    confirm("approve",64,"Giữ khung");
    // The previous dialog's native close event can arrive after the next one opens.
    dialog.dispatchEvent(new Event("close"));
    expect(dialog.open && $("delivery-confirm-body").textContent.includes("Giữ khung"), "late close cleared approval");
    $("delivery-ok").click(); $("delivery-ok").click();
    await until(()=>hold,"pending");
    expect(sentToServer.length===1 && sentToServer[0][1].revision===rev && sentToServer[0][2]==="b".repeat(64),"one approval");
    hold();
    const next = await until(()=>find('[data-key="next-ticket"]'), "next offer");
    expect(!dialog.open && location.hash.endsWith("/64") && $("ticket-decision").textContent.includes("Agent sẽ sửa")
      && /^Ticket tiếp theo cần bạn \([1-9]\d*\)$/.test(next.textContent), "no automatic navigation");
    next.click(); await until(()=>!location.hash.endsWith("/64"),"follow offer");
    go("1498903305/47"); await until(()=>$("agent-answer"), "answer");
    dropReply=true;
    const answer = $("agent-answer"), button = action("answer");
    answer.value="Giữ khung"; answer.dispatchEvent(new Event("input"));
    button.click(); button.click();
    await until(()=>$("ticket-decision").textContent.includes("Chưa rõ kết quả"),"lost answer");
    refresh();
    await new Promise(r=>setTimeout(r,150));
    expect(sentToServer.length===2 && sentToServer[1][1].action==="answer" && !dialog.open && !action("answer"), "lost response resubmitted");
    dropReply=false;
    go("1498903305/67"); await until(()=>action("refresh"),"refresh");
    action("refresh").click();
    await until(()=>sentToServer.length===3,"re-analysis without dialog");
    expect(!dialog.open && sentToServer[2][1].action==="refresh","re-analysis");
    $("delivery-stop").click();
    expect(dialog.open && !visible($("delivery-confirm-password")), "emergency stop");
    $("delivery-ok").click();
    await until(()=>$("delivery-stop").textContent==="Tiếp tục GĐ3","stopped");
    expect(sentToServer.length===4 && sentToServer.every(([,body])=>!("confirm_password" in body)), "no password on ticket steps or stop");
    $("delivery-stop").click();
    expect(dialog.open && visible($("delivery-confirm-password")) && $("delivery-confirm-password").required,"project resume");
    $("delivery-ok").click(); expect(sentToServer.length===4,"no resume without password");
""")
        for viewport in (390, 1366):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports/1498903305/64"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_ticket_decisions_and_current_state_are_consistent_in_browser(self):
        mock = TICKET_HTTP
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("1498903305-72"), "ticket board");
    const menu = n => find('[data-key="more-1498903305-' + n + '"]').nextElementSibling;
    expect(menu(61).querySelector('[data-operation="skip"]:not(:disabled)') &&
      menu(61).querySelector('[data-operation="approve_send"]:not(:disabled)'), "send and skip");
    expect(menu(64).querySelector('[data-operation="refresh"]') && !menu(64).querySelector('[data-operation="approve"],[data-operation="answer"]'),
      "queue does not grant approval");
    const count = $("nav-agent-count").textContent;
    card("1498903305-64").click();
    await until(() => find(".agent-approval"), "proposal");
    expect(!find("#agent-answer") && !$("delivery-card").textContent.includes("Trả lời GĐ2")
      && $("agent-body").textContent.includes("Phân tích lại"), "actual choices");
    expect(find('#agent-list [data-key="1498903305-68"]') && find('#agent-list [data-key="legacy-47"]')
      && find('#agent-list [data-key="1498903305-47"]'), "one list");
    expect($("agent-list").querySelector("h3").textContent === "Cần bạn (" + count + ")", "same count");
    expect($("agent-list").querySelector("button").dataset.key === "1498903305-67", "same first decision");
    find('#agent-list [data-key="1498903305-72"]').click();
    await until(() => $("ticket-state")?.textContent === "Chờ bạn merge" && find("#ticket-steps .gd2-stepper"), "merge");
    expect(find("#ticket-steps .gd2-stepper").dataset.steps === "7" && find("#ticket-steps .gd2-stepper").dataset.current === "5", "one timeline");
    expect(find('#delivery-card a[href="https://github.com/PersonalProjectJob/microbig/issues/72"]'), "GitHub issue");
    $("delivery-tab-ticket").click();
    await until(() => $("ticket-state").textContent === "Chờ bạn merge" && find("#ticket-steps .gd2-stepper"), "same status");
    expect(!$("agent-body").textContent.includes("Đã sửa xong") && $("agent-body").textContent.includes("Đã xong phiên sửa mã"), "session under ticket");
    expect(find('#agent-list [aria-current="true"]').dataset.key === "1498903305-72", "selection");
    find('#agent-list [data-key="1498903305-68"]').click();
    await until(() => find("#ticket-steps .gd2-stepper")?.dataset.steps === "7", "seven steps");
    expect(find('#agent-list [aria-current="true"]').dataset.key === "1498903305-68", "shipping only");
""")
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_switching_project_outside_the_board_updates_the_ticket_count_in_browser(self):
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("legacy-47") && $("nav-agent-count").textContent, "board");
    const expected = $("nav-agent-count").textContent;
    location.hash = "#batches";
    await until(() => $("agent-dashboard").hidden, "outside board");
    const choose = id => {
      $("project-switcher-btn").click();
      find('#project-switcher-list [data-project-id="' + id + '"]').click();
    };
    choose("legacy");
    expect($("nav-agent-count").hidden, "no decisions on this project");
    choose("1498903305");
    expect(!$("nav-agent-count").hidden && $("nav-agent-count").textContent === expected, "same count without a new poll");
""")
        self.assertEqual(self.headless_title(1440, TICKET_HTTP, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_read_only_problem_and_a_changed_decision_in_browser(self):
        mock = TICKET_HTTP + r"""
tickets.push(gd3(79, "Không thấy kết quả merge", "merge_hold", 5, 1, { actions: ["recheck"] }));
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("1498903305-79"), "failed merge");
    expect(find('.board-warnings a[href="#agent-reports/1498903305/79"]')
      && card("1498903305-79").closest(".board-column").dataset.place === "ship", "read-only verification is not a decision");
    card("1498903305-64").click();
    const button = await until(() => find('[data-key="action-refresh"]'), "decision");
    button.focus();
    Object.assign(review, { revision: "f".repeat(64), title: "Đề xuất đã thay đổi" });
    tickets.find(item => item.number === 64).title = review.title;
    refresh();
    await until(() => find('#agent-list [data-key="1498903305-64"]').textContent.includes(review.title), "new revision");
    button.click();
    expect(!traffic.some(path => path.endsWith("/decision")) && !$("delivery-confirm").open, "old control refused");
""")
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_ticket_progress_preserves_the_trace_across_polls_in_browser(self):
        mock = TICKET_HTTP
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => find('#ticket-steps .gd2-stepper[data-steps="7"]'), "direct page");
    expect($("delivery-card").querySelector('a[href="https://github.com/own/nexora/issues/47"]') && $("agent-body").textContent.includes("0.0125"), "cost and link");
    find('details[data-key="technical"]').open = true;
    const filter = find('#agent-body [data-mode="message"]');
    expect(filter.textContent === "Kết luận (1)" && !find('#agent-body [data-mode="thinking"]'), "types");
    filter.focus(); filter.click();
    const opened = () => find('#agent-body details[data-key="gd2-round-2"]');
    expect(opened().open, "conclusion open");
    Object.assign(activeProgress, { turn: 3, last_detail: "Đã sang vòng tiếp theo" });
    await until(() => $("agent-body").textContent.includes("Đã sang vòng tiếp theo"), "live reading");
    expect(opened().open && document.activeElement.dataset.mode === "message" && find('#agent-body [data-mode="message"]').ariaPressed === "true", "focus and filter");
    bad.add(path47); refresh();
    await until(() => find(".progress-error"), "error with data");
    expect($("agent-body").textContent.includes("Đã sang vòng tiếp theo"), "kept reading");
    bad.clear();
    Object.assign(activeProgress, { status: "published", publish: { commentId: 31, uploadedImages: 2 } });
    find(".progress-error button").click();
    await until(() => $("agent-body").textContent.includes("GitHub #31"), "result");
    expect(!find(".progress-error") && !find(".agent-approval") && !visible($("delivery-stop")) &&
      !traffic.some(path => path.startsWith("/api/agent-reports/47")), "no project collision");
""")
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports/legacy/47"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_ticket_switch_ignores_a_late_same_number_response_in_browser(self):
        mock = TICKET_HTTP + r"""
slow = true;
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => late, "held progress");
    go("1498903305/47");
    await until(() => $("agent-answer"), "report");
    late();
    await new Promise(r => setTimeout(r, 80));
    expect($("agent-answer") && !$("agent-body").textContent.includes(mainRows[0].title), "no stale result");
    expect(find('#agent-list [aria-current="true"]').dataset.key === "1498903305-47", "selected project");
    slow = false; find('#agent-list [data-key="legacy-47"]').click();
    await until(() => find("#ticket-steps .gd2-stepper"), "main progress");
    expect(!find(".agent-approval") && !visible($("delivery-stop")) && location.hash === "#agent-reports/legacy/47", "no owner controls");
""")
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports/legacy/47"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_run_uses_the_shared_ticket_progress_in_browser(self):
        mock = PROVIDER_HTTP + "const runFetch = window.fetch;" + TICKET_HTTP + r"""
Object.assign(detail.run, { project_id: "legacy", project_name: "Nexora", ticket_url: activeProgress.ticket_url, gd2_progress: activeProgress });
const withTicket = window.fetch;
window.fetch = async (path, options) => (path.startsWith("/api/runs") || path.startsWith("/api/messages")) ? runFetch(path, options) : withTicket(path, options);
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => find('#run-gd2 .gd2-stepper[data-steps="4"]'), "same stepper");
    expect(find('#run-gd2 a[href="#agent-reports/legacy/47"]') && find('#run-gd2 a[target="_blank"]').textContent === "GitHub", "separate links");
    expect(find('#run-gd2 [data-mode="message"]').textContent === "Kết luận (1)", "same trace");
    Object.assign(activeProgress, { status: "done", publish: { skipped: true } });
    await until(() => find('#run-gd2 .gd2-step[data-state="skipped"]'), "same reader");
    expect(traffic.includes(path47) && !traffic.includes("/api/agent-reports/47/progress"), "scoped read");
""")
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "run-9"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_message_pages_keep_200_rows_and_reader_through_refresh_and_failure(self):
        fixture = MESSAGE_HTTP + r"""
const fetchPage = window.fetch;
let newer = false, offline = false;
const dataset = Array.from({length: 200}, (_, i) => ({ ...allBatches[0], batch_id: String(200-i),
  started_at: now - 60 * (i + 1), preview: "Nội dung " + (200-i), outcome: i === 99 ? "FUTURE" : "skip" }));
window.fetch = async (path, options) => {
  const url = new URL(path, "http://admin.test");
  const reply = data => new Response(JSON.stringify(data));
  if (url.pathname === "/api/messages") {
    if (offline) return new Response("", {status:503});
    const from = Number(url.searchParams.get("before") || 0);
    const page = dataset.slice(from, from+50);
    if (newer && !from) page.unshift({...page[0], batch_id:"201", preview:"Mới"});
    return reply({items:page.slice(0,50), next_before:from < 150 ? String(from+50) : null});
  }
  if (url.pathname.startsWith("/api/batches/")) {
    const id = url.pathname.split("/").at(-1);
    return reply({batch:dataset.find(row => row.batch_id === id),messages:[{message_id:1,text:"Nội dung " + id,run_ids:[]}]});
  }
  return fetchPage(path, options);
};
"""
        flow = MONITOR_FLOW + r"""
    const rows = () => document.querySelectorAll("#batches-list .batch-item");
    await until(() => rows().length === 50, "first page");
    for (const n of [100, 150, 200]) {
      $("load-more").click();
      await until(() => rows().length === n, "page " + n);
    }
    expect($("load-more").hidden && rows()[99].textContent.includes("FUTURE"), "unknown outcome");
    const row = rows()[130];
    row.scrollIntoView({block:"center"});
    row.click();
    await until(() => $("batch-messages").textContent.includes("Nội dung 70"), "selected");
    const top = row.getBoundingClientRect().top;
    newer = true;
    emit("run.created", {});
    await until(() => !$("message-new").hidden, "pending row");
    expect(row === rows()[130] && row.ariaCurrent === "true" && row.getBoundingClientRect().top === top, "reader moved");
    offline = true;
    $("message-new").click();
    await until(() => !$("messages-problem").hidden, "failure");
    expect(rows().length === 200 && row.ariaCurrent === "true" && $("batch-messages").textContent.includes("Nội dung 70"), "stale data");
    offline = false;
    first("#messages-problem button").click();
    await until(() => $("messages-problem").hidden && rows().length === 201, "recover");
    expect(row === rows()[131] && row.ariaCurrent === "true" && $("message-new").hidden, "selection after merge");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        self.assertEqual(self.headless_title(1366, fixture, flow, "messages"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_batch_list_says_what_came_of_each_batch_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MESSAGE_HTTP, BATCHES_FLOW, "batches"), "BATCHES_PASS")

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

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_connected_providers_can_stand_in_for_codex_in_browser(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;" + WORKFLOW_HTTP + LIMITS_HTTP + SPARE_HTTP)
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, SPARE_FLOW.replace("PICKER", PICKER)), "SPARE_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_codex_accounts_and_the_other_providers_share_the_page_of_the_models_in_browser(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;" + WORKFLOW_HTTP + LIMITS_HTTP + AI_PAGE_HTTP)
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, AI_PAGE_FLOW, "secrets/accounts"), "AI_PAGE_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_each_project_has_a_switch_for_its_stages_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODEX_HTTP + STAGES_HTTP, STAGES_FLOW, "secrets/projects"), "STAGES_PASS")

    def assert_settings_flow(self, mock, steps, fragment="secrets/models", widths=(390, 1440)):
        flow = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { if (check()) return; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
""" + PICKER + """
  try {
""" + steps + """
    expect(document.documentElement.scrollWidth <= innerWidth, "horizontal overflow");
    document.title = "SETTINGS_PASS";
  } catch (e) { document.title = "SETTINGS_FAIL " + e.message; }
})();
"""
        for viewport in widths:
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, fragment), "SETTINGS_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_transferred_batches_follow_the_physical_database(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const beforeOutage = window.fetch;
const moved = { ...allBatches[0], source_project_id: "legacy" };
let offline = null;
window.fetch = async (path, options) => {
  if (!path.startsWith("/api/messages?")) return beforeOutage(path, options);
  return new Response(JSON.stringify({ items: offline === inMain ? [] : [moved],
    missing_sources: offline ? [{ ...offline, stage: "gd1", history_for: offline === inMain ? [String(shop)] : [] }] : [] }));
};
"""
        flow = MONITOR_FLOW + r"""
    const list = $("batches-list");
    await until(() => list.textContent.includes(moved.preview), "initial batch");
    choose(String(shop));
    const poll = () => { $("pause-button").click(); $("pause-button").click(); };
    await until(() => list.textContent.includes(moved.preview), "scoped list");
    offline = inMain; poll();
    await until(() => list.textContent.includes("Dữ liệu cũ"), "retained transferred batch");
    expect($("messages-problem").textContent.includes("Nexora"), "source hidden by project filter");
    offline = inShop; moved.preview = "Bản mới của nhóm đã chuyển"; poll();
    await until(() => list.textContent.includes(moved.preview), "fresh main row wins");
    expect(!list.textContent.includes("Dữ liệu cũ"), "wrong database marked stale");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        self.assertEqual(self.headless_title(1440, fixture, flow, "batches"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_project_change_resumes_the_batch_list_and_runs(self):
        fixture = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const next = allBatches.shift();
allBatches.splice(1);
"""
        flow = MONITOR_FLOW + r"""
    await until(() => first(".batch-item"), "main batch");
    $("pause-button").click();
    expect($("pause-button").ariaPressed === "true", "paused");
    allBatches.push(next);
    choose(String(shop));
    await until(() => $("batches-list").textContent.includes(next.preview), "new list");
    expect($("pause-button").ariaPressed === "false", "batch pause leaked");
    location.hash = "#runs";
    await until(() => document.querySelectorAll('[data-key^="r/"] button').length === 2, "shop runs");
    $("pause-button").click();
    emit("run.created", shopRun(99, 0));
    choose(String(shop));
    expect($("pause-button").ariaPressed === "true" && $("message-new").hidden,
      "selecting the same project lost the pause or pending changes");
    choose("legacy");
    await until(() => first('[data-key="r/812"] button'), "main runs");
    expect($("pause-button").ariaPressed === "false", "run pause leaked");
    document.title = "FLOW_PASS";
  } catch (error) { document.title = "FLOW_FAIL " + error.message; }
})();
"""
        self.assertEqual(self.headless_title(1440, fixture, flow, "batches"), "FLOW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_ticket_without_a_report_reads_its_own_projects_gd2(self):
        mock = TICKET_HTTP + r"""
configured = false;
const scoped = "/api/gd2/progress/19?project=1498903305", beforeProgress = window.fetch;
window.fetch = async (path, options) => {
  if (path !== scoped) return beforeProgress(path, options);
  traffic.push(path);
  return new Response(JSON.stringify({ ...shop, title: "Trước báo cáo", progress: {
    ...activeProgress, ...shop, issue_number: 19, ticket_url: "https://github.com/PersonalProjectJob/microbig/issues/19" } }));
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => find("#ticket-steps .gd2-stepper"), "scoped GĐ2 before Agent report");
    expect(traffic.includes(scoped) && $("agent-body").textContent.includes("Trước báo cáo"), "wrong source");
    expect(!find(".agent-approval, #agent-answer") && !visible($("delivery-stop")) &&
      !find('#agent-body [data-operation]'), "unexpected decision controls");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports/1498903305/19"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_board_order_preserves_the_slots_of_unloaded_tickets(self):
        mock = TICKET_HTTP + r"""
reports.push(gd1(74, "Chờ sửa mã", "queued", 1, { line: { stage: "gd3", running: false } }));
order = [5, 69, 74, 2, 70, 71];
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const menu = () => find('[data-key="more-1498903305-70"]');
    await until(() => menu(), "queue");
    menu().click();
    [...menu().nextElementSibling.children].find(b => b.textContent === "Lên một bậc").click();
    await until(() => posted.length, "save order");
    const [path, body] = posted.shift();
    expect(path === "/api/agent-reports/order" && body.seen.join() === "5,69,74,2,70,71" &&
      body.order.join() === "5,70,74,2,69,71", JSON.stringify(body));
    expect(!find(".delivery-toast"), "partial queue should not claim first place");
    find('[data-key="board-select"]').click();
    for (const number of [71, 69]) find('[data-key="card-1498903305-' + number + '"]').click();
    find('[data-key="board-actions"]').click();
    find('.board-menu[open] [data-operation="first"]').click();
    await until(() => posted.length, "save group order");
    const [groupPath, group] = posted.shift();
    expect(groupPath === path && group.seen.join() === body.order.join() && group.order.join() === "5,69,74,2,71,70", JSON.stringify(group));
    expect(!find(".delivery-toast"), "group keeps unloaded and other-stage slots");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_hanging_ticket_source_times_out_retries_and_aborts_on_leave(self):
        mock = TICKET_HTTP + r"""
const beforeHang = window.fetch, schedule = window.setTimeout, timeouts = [];
let hangs = 0, aborted = 0;
window.setTimeout = (fn, delay, ...args) => schedule(fn, delay === 15000 ? 150 : delay, ...args);
AbortSignal.timeout = ms => {
  timeouts.push(ms);
  const timer = new AbortController();
  schedule(() => timer.abort(), ms === 8000 ? 500 : ms);
  return timer.signal;
};
window.fetch = async (path, options = {}) => {
  if (path !== "/api/delivery") return beforeHang(path, options);
  hangs++;
  return new Promise((_, reject) => options.signal?.addEventListener("abort", () => {
    aborted++; reject(new DOMException("aborted", "AbortError"));
  }));
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("legacy-47") && card("1498903305-65") && $("delivery-notice").textContent.includes("trạng thái GĐ3"), "other sources");
    expect(aborted === 1 && timeouts.includes(8000), "eight second deadline");
    await until(() => hangs === 2, "automatic retry");
    location.hash = "#batches";
    await new Promise(resolve => setTimeout(resolve, 60));
    expect(aborted >= 2, "pending read survived navigation");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_partial_board_keeps_the_previous_gd2_rows_until_recovery(self):
        mock = TICKET_HTTP + r"""
let partial = false;
const beforePartial = window.fetch;
window.fetch = async (path, options) => {
  const result = await beforePartial(path, options);
  if (!partial || path !== "/api/gd2/progress?board=1") return result;
  return new Response(JSON.stringify({ ...await result.json(), records_incomplete: true,
    items: [mainRow(89, "Đã đọc bản mới", "running")] }));
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const note = $("delivery-notice");
    await until(() => card("legacy-47"), "initial read");
    partial = true; refresh();
    await until(() => note.textContent.includes("tiến trình GĐ2"), "record warning");
    expect(card("legacy-47") && card("legacy-89").textContent.includes("Đã đọc bản mới") &&
      note.textContent.includes("Lần đọc thành công") && !note.textContent.includes("danh sách dự án"), "wrong rows or source");
    partial = false; mainRows.shift(); note.querySelector("button").click();
    await until(() => !card("legacy-47") && !note.textContent.includes("tiến trình GĐ2"), "complete source replaces cache");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_older_navigation_poll_cannot_replace_a_newer_count(self):
        mock = TICKET_HTTP + r"""
configured = false;
let release, calls = 0, scheduled = 0;
const beforePoll = window.fetch, schedule = window.setTimeout;
window.setTimeout = (fn, delay, ...args) => {
  if (fn.name === "watchTickets" && delay === 60000) scheduled++;
  return schedule(fn, delay, ...args);
};
window.fetch = async (path, options) => {
  if (path === "/api/agent-reports" && ++calls === 1) {
    await new Promise(resolve => { release = resolve; });
    return new Response(JSON.stringify({ ...shop, items: [] }));
  }
  return beforePoll(path, options);
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => release && $("project-switcher-btn"), "first poll");
    $("project-switcher-btn").click();
    find('#project-switcher-list [data-project-id="1498903305"]').click();
    const count = await until(() => $("nav-agent-count").textContent, "second poll");
    release();
    await new Promise(resolve => setTimeout(resolve, 80));
    expect($("nav-agent-count").textContent === count && scheduled === 1, "stale count or extra timer " + scheduled);
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "batches"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_ticket_read_times_require_a_real_read_of_the_same_detail(self):
        mock = TICKET_HTTP + r"""
configured = false;
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const notice = $("delivery-notice");
    await until(() => $("agent-answer"), "report only");
    expect(!traffic.includes("/api/delivery/tickets/47"), "delivery disabled");
    configured = true; bad.add("/api/delivery/tickets/47"); refresh();
    await until(() => notice.textContent.includes("chi tiết GĐ3 của ticket"), "first delivery failure");
    const invented = notice.textContent.includes("Lần đọc thành công");
    bad.clear(); bad.add("/api/agent-reports/72"); go("1498903305/72");
    await until(() => notice.textContent.includes("báo cáo của ticket"), "second ticket report failure");
    expect(!invented && !notice.textContent.includes("Lần đọc thành công"), "time belongs to another read");
    bad.clear(); refresh();
    await until(() => !notice.textContent.includes("báo cáo của ticket") && traffic.filter(p => p === "/api/agent-reports/72").length > 1, "recovery");
    bad.add("/api/agent-reports/72"); refresh();
    await until(() => notice.textContent.includes("Lần đọc thành công"), "last good read of this ticket");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "agent-reports/1498903305/47"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_run_live_progress_keeps_an_earlier_round_open_and_focused(self):
        mock = PROVIDER_HTTP + "const runFetch = window.fetch;" + TICKET_HTTP + r"""
Object.assign(detail.run, { ...mainProject, ticket_url: activeProgress.ticket_url, gd2_progress: activeProgress });
const withTicket = window.fetch;
window.fetch = async (path, options) => (path.startsWith("/api/runs") || path.startsWith("/api/messages")) ? runFetch(path, options) : withTicket(path, options);
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    const round = () => find('#run-gd2 details[data-key$="gd2-round-1"]');
    await until(() => round(), "first round");
    $("message-tech").querySelector("summary").click();
    round().open = true; round().querySelector("summary").focus();
    activeProgress.last_detail = "Đã có bước mới";
    await until(() => $("run-gd2").textContent.includes("Đã có bước mới"), "live update");
    expect(round().open && document.activeElement === round().querySelector("summary"), "lost disclosure or focus");
""")
        self.assertEqual(self.headless_title(1440, mock, flow, "run-9"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_queued_models_require_the_confirmed_revision(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;"
                + WORKFLOW_HTTP + LIMITS_HTTP + r"""
modelExperiment.complete = true;
let release, postedModels = 0, reads = 0;
const queued = window.fetch;
window.fetch = async (path, options = {}) => {
  if (wfJob && path === "/api/secrets/jobs/" + wfJob.id) await new Promise(resolve => { release = resolve; });
  if (path === "/api/agent-reports/models") {
    if (options.method === "POST") postedModels++;
    else reads++;
  }
  return queued(path, options);
};
""")
        self.assert_settings_flow(mock, r"""
    const first = "assistant-models-primary", repro = "codex-model-primary", next = "mb-analysis";
    await until(() => shown(first).includes("gpt-fixture") && shown(repro).includes(defaultModel) && shown(next).includes("gpt"), "groups");
    pick(first, "gpt-catalog"); shut(first);
    pick(repro, otherModel); shut(repro);
    pick(next, "gemini-4-neon"); shut(next);
    save(sentinelPassword);
    await until(() => release && !$("models-confirm").open, "first job accepted");
    const locked = $(next).disabled && $(repro).disabled, before = reads;
    lmModels.revision = "s".repeat(64);
    $("secrets-refresh-btn").click();
    await until(() => reads > before, "new revision");
    await new Promise(resolve => setTimeout(resolve, 50));
    release();
    await until(() => modelExperiment.posts.length && !modelExperiment.job &&
      !$(first).disabled && !$(repro).disabled && !$(next).disabled, "queue done");
    expect(locked && !postedModels && wfPosts.length === 1, "pending lock " + locked + ", unexpected posts " + postedModels);
    expect(modelExperiment.posts.length === 1 && modelExperiment.posts[0].body.confirm_password === sentinelPassword,
      "unchanged group skipped or password lost");
    expect(shown(next).includes("gemini") && $("mb-result").textContent.includes("Chưa gửi"), "draft needs confirmation");
""", widths=(1440,))

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_navigation_clears_credentials_and_closes_confirmations(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;"
                + WORKFLOW_HTTP + LIMITS_HTTP + STAGES_HTTP)
        self.assert_settings_flow(mock, r"""
    const change = async tab => {
      location.hash = "#secrets/" + tab;
      await until(() => $("secrets-dashboard").dataset.resourceTab === tab, tab);
    };
    await until(() => $("stage-7-gd3") && shown("mb-analysis").includes("gpt"), "projects and models");
    const row = document.querySelector('.project-stages[data-project="7"]').parentNode;
    [...row.querySelectorAll("button")].find(b => b.textContent === "Chi tiết").click();
    $("project-credential").value = "custom";
    $("project-credential").dispatchEvent(new Event("change"));
    $("project-token").value = "draft-token";
    $("project-password").value = "draft-password";
    $("stage-7-gd3").click();
    $("stages-password").value = "stage-password";
    await change("models");
    expect(!$("project-token").value && !$("project-password").value, "project credentials left behind");
    expect(!$("stages-confirm").open && !$("stages-password").value, "stage dialog left behind");
    pick("mb-analysis", "gemini-4-neon"); shut("mb-analysis");
    $("models-save").click();
    $("models-password").value = "model-password";
    await change("projects");
    expect(!$("models-confirm").open && !$("models-password").value, "model dialog left behind");
    await change("models");
    expect(shown("mb-analysis").includes("gemini") && !stagePosts.length, "draft or stage state changed");
""", "secrets/projects", widths=(1440,))

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_monitor_waits_for_the_named_project_and_offers_retry(self):
        mock = CODEX_HTTP + STAGES_HTTP + r"""
const earlier = window.fetch;
let requests = 0, release, ready = false;
const main = { project_id: "legacy", project_name: "Nexora", stages: ["gd1", "gd2"], repo: "o/nexora" };
const added = { project_id: "8", project_name: "Dự án mới", stages: ["gd1"], repo: "o/moi" };
window.fetch = async (path, options) => {
  if (path !== "/api/projects") return earlier(path, options);
  if (++requests > 1 && !ready) {
    await new Promise(resolve => { release = resolve; });
    return new Response("{}", { status: 503 });
  }
  return new Response(JSON.stringify({ complete: true, projects: ready ? [main, added] : [main] }));
};
"""
        self.assert_settings_flow(mock, r"""
    const row = () => document.querySelector('.project-stages[data-project="8"]')?.parentNode;
    await until(() => row() && release, "projects while catalogue pending");
    [...row().querySelectorAll("button")].find(b => b.textContent === "Theo dõi").click();
    await new Promise(resolve => setTimeout(resolve, 60));
    expect(location.hash === "#secrets/projects", "opened all projects during read");
    release();
    await until(() => $("project-status").querySelector("button"), "retry");
    expect(location.hash === "#secrets/projects", "opened all projects on failure");
    ready = true;
    $("project-status").querySelector("button").click();
    await until(() => location.hash.startsWith("#messages?project="), "monitor");
    expect($("project-switcher-btn").textContent.includes("Dự án mới"), "wrong project");
""", "secrets/projects", widths=(1440,))

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_refresh_keeps_draft_and_distinguishes_stale_sources(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;"
                + WORKFLOW_HTTP + LIMITS_HTTP + AI_PAGE_HTTP + r"""
lmModels.shared = true;
lmModels.previous = { ...lmModels.selected };
lmModels.selected.execution_fallback = null;
lmModels.selected.analysis_fallback = { model: "claude:claude-opus-5-6", effort: "low" };
let reads = 0, vendors = 0, resources = 0, postedModels = 0;
const beforeRefresh = window.fetch;
window.fetch = async (path, options = {}) => {
  if (path === "/api/projects") return new Response(JSON.stringify({ complete: true, projects: [
    { project_id: "legacy", project_name: "Nexora", repo: "vlink/nexora", stages: ["gd1", "gd2"], owner_decisions: false }
  ] }));
  if (path === "/api/secrets") resources++;
  if (path === "/api/agent-reports/vendors") vendors++;
  if (path === "/api/agent-reports/models") {
    if (options.method === "POST") postedModels++;
    else if (++reads === 2) return new Response("{}", { status: 503 });
  }
  return beforeRefresh(path, options);
};
""")
        self.assert_settings_flow(mock, r"""
    const source = name => $("secrets-updated").querySelector('[data-source="' + name + '"]');
    const savedAt = () => source("models").querySelector("time")?.dateTime;
    await until(() => shown("mb-analysis").includes("gpt") && source("vendors")?.querySelector("time"), "models and vendors");
    await until(() => source("keys")?.querySelector("time"), "first accounts read");
    const at = savedAt(), firstKey = source("keys").querySelector("time").dateTime;
    pick("mb-analysis", "gemini-4-neon"); shut("mb-analysis");
    $("secrets-refresh-btn").click();
    await until(() => source("models").dataset.tone === "danger", "failed read");
    expect(savedAt() === at && $("models-save").disabled && bar().includes("chưa lưu"), "stale draft");
    await until(() => source("keys").querySelector("time")?.dateTime !== firstKey, "second accounts read");
    expect(source("vendors").dataset.tone !== "danger", "independent sources");
    $("secrets-refresh-btn").click();
    await until(() => reads >= 3 && vendors >= 3 && resources >= 3, "all sources");
    await until(() => source("models").dataset.tone !== "danger", "recovery");
    expect(!$("models-save").disabled, "save still disabled " + bar());
    expect(source("models").dataset.tone !== "danger" && shown("mb-analysis").includes("gemini"), "draft was lost");
    $("models-discard").click();
    $("mb-rollback").click();
    if (innerWidth < 768) expect([...$("models-confirm").querySelectorAll("button")].every(b => b.offsetHeight >= 44), "model target");
    const note = $("models-confirm-note").textContent;
    expect(note.includes("thôi dùng chung") && note.includes("GĐ2 của Nexora") && note.includes("claude-opus"), note);
    lmModels.revision = "z".repeat(64);
    $("secrets-refresh-btn").click();
    await until(() => reads === 4, "new revision");
    await new Promise(r => setTimeout(r, 60));
    confirm("example");
    await until(() => !$("models-confirm").open, "close stale dialog");
    expect(!postedModels && $("mb-result").textContent.includes("thay đổi"), "restored an unreviewed revision");
""")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_projects_use_capabilities_and_only_confirmed_switches(self):
        mock = CODEX_HTTP + STAGES_HTTP + r"""
const catalogue = [
  { project_id: "legacy", project_name: "Nexora", repo: "vlink/nexora", stages: ["gd1", "gd2"], owner_decisions: false },
  { project_id: "7", project_name: "Cửa hàng", repo: "o/microbig", stages: ["gd1", "gd2", "gd3"], owner_decisions: true },
  { project_id: "8", project_name: "Dự án mới", repo: "o/moi", stages: ["gd1"], owner_decisions: false }
];
const listed = window.fetch;
let stageMode = "ok", reads = 0, botState = "running";
window.fetch = async (path, options = {}) => {
  if (path === "/api/secrets") {
    const reply = await (await listed(path, options)).json();
    await new Promise(r => setTimeout(r, 300)); // the list of projects is drawn first
    reply.bot = { ...reply.bot, state: botState };
    return new Response(JSON.stringify(reply));
  }
  if (path === "/api/projects") return new Response(JSON.stringify({ complete: true, projects: catalogue }));
  if (path === "/api/agent-reports/stages") {
    reads++;
    if (stageMode === "error") return new Response("{}", { status: 503 });
    if (stageMode === "off") return new Response(JSON.stringify({ configured: false }));
  }
  return listed(path, options);
};
"""
        self.assert_settings_flow(mock, r"""
    const row = id => document.querySelector('.project-stages[data-project="' + id + '"]')?.parentNode;
    await until(() => $("stage-7-gd3"), "projects");
    expect(row("legacy").querySelector("strong").textContent === "Nexora", row("legacy").innerText);
    expect(row("legacy").textContent.includes("GĐ3 · Chưa có cho dự án này") && !$("stage-legacy-gd3"), "no third stage");
    await until(() => row("legacy").textContent.includes("Đang chạy"), "state of the bot arrives after the list");
    expect(!row("legacy").textContent.includes("Chỉ xem cấu hình nhóm và kho mã") && row("legacy").textContent.includes("Đang chạy"), "state of the bot it runs in");
    expect(row("7").textContent.includes("Đang chạy"), "a process of its own");
    expect(row("7").querySelector("strong").textContent === "Cửa hàng", "use catalogue name");
    $("stage-legacy-gd2").click();
    if (innerWidth < 768) expect([...$("stages-confirm").querySelectorAll("button")].every(b => b.offsetHeight >= 44), "stage target");
    expect($("stages-confirm-title").textContent.endsWith("Nexora") && $("stages-password-note").innerText.includes("mật khẩu"), "which project");
    $("stages-confirm-cancel").click();
    stageMode = "off"; $("secrets-refresh-btn").click();
    await until(() => row("7")?.textContent.includes("Dịch vụ chưa cấu hình"), "unconfigured service");
    expect(!$("stage-7-gd3") && !$("stage-legacy-gd3"), "no imaginary switches");
    stageMode = "error"; $("secrets-refresh-btn").click();
    await until(() => $("secrets-updated").querySelector('[data-source="stages"][data-tone="danger"]'), "read failed");
    expect($("secrets-updated").querySelectorAll("button").length === 1 && row("7").querySelector(".project-stages.read-stale"), "shared error");
    stageMode = "ok"; $("secrets-updated").querySelector("button").click();
    await until(() => $("stage-7-gd3") && reads >= 4, "retry");
    expect(!stagePosts.length && $("stages-status").hidden, "retry only reads");
    for (const [state, text] of [["stopped", "Cần kiểm tra"], ["unknown", "Chưa rõ trạng thái chạy"]]) {
      botState = state; $("secrets-refresh-btn").click();
      await until(() => row("legacy")?.textContent.includes(text), "bot " + state);
      expect(row("7").textContent.includes("Đang chạy"), "the other project keeps its own state");
    }
""", "secrets/projects")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_older_list_keeps_group_confirmation_and_separates_drafts(self):
        mock = CODEX_HTTP + STAGES_HTTP + r"""
Object.assign(stageList, { wildcard: true, live_allowed: false, legacy_repo: "" });
const noCatalogue = window.fetch;
window.fetch = async (path, options) => path === "/api/projects" ? new Response("{}", { status: 503 }) : noCatalogue(path, options);
"""
        self.assert_settings_flow(mock, r"""
    await until(() => $("stage-legacy-gd2"), "fallback");
    const row = $("stage-legacy-gd2").closest(".project-stages").parentNode;
    expect(row.querySelector("strong").textContent === "Dự án chính" && row.textContent.includes("Thử nghiệm"), row.innerText);
    expect(!row.textContent.includes("Xem bản nháp") && !row.textContent.includes("Chỉ xem"), "no extra rights");
    row.querySelector(".project-toggle").click();
    const freeze = [...row.querySelectorAll("button")].find(node => node.textContent === "Xác nhận phạm vi nhóm");
    expect(freeze?.checkVisibility() && !row.querySelector("form"), "wildcard confirmation");
    freeze.click();
    expect(row.contains($("project-form")) && $("project-repo-fields").hidden, "only confirm the scope");
""", "secrets/projects")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_stopped_group_save_names_unattempted_groups(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;"
                + WORKFLOW_HTTP + LIMITS_HTTP + r"""
const grouped = window.fetch;
window.fetch = async (path, options) => path === "/api/secrets/assistant-models"
  ? new Response(JSON.stringify({ error: "helper_unavailable" }), { status: 503 }) : grouped(path, options);
""")
        self.assert_settings_flow(mock, r"""
    const main = "assistant-models-primary", repro = "codex-model-primary";
    await until(() => shown(main).includes("gpt-fixture") && shown(repro).includes(defaultModel), "groups");
    pick(main, "gpt-catalog"); shut(main);
    pick(repro, otherModel); shut(repro);
    expect(bar().includes("trong 2 nhóm"), bar());
    save("example");
    await until(() => bar().includes("1 nhóm chưa gửi"), "stopped groups");
    expect(!modelExperiment.posts.length && $("codex-model-result").textContent.includes("Chưa gửi"), "mistaken attempt");
    expect($("assistant-models-result").getAttribute("role") === "alert" && shown(repro).includes(otherModel), "keep refused draft");
""")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_trial_cooldown_counts_down_without_replaying_previous_success(self):
        mock = MODELS_HTTP + r"""
Object.assign(state.selected, { execution: state.selected.analysis, analysis_fallback: null, execution_fallback: null });
state.shared = true;
state.check = { state: "ok", selected: state.selected, at: 100, retry_after: 1 };
let tries = 0;
const beforeTrial = window.fetch;
window.fetch = async (path, options = {}) => {
  if (path === "/api/agent-reports/models" && options.method === "POST") {
    tries++;
    delete state.check.retry_after;
    return new Response(JSON.stringify({ error: "check_cooldown", retry_after: 2 }), { status: 429 });
  }
  return beforeTrial(path, options);
};
"""
        self.assert_settings_flow(mock, r"""
    const check = $("mb-check"), result = $("mb-result");
    await until(() => result.textContent.includes("thành công") && check.textContent.includes("1 giây"), "server wait");
    expect(check.disabled && !tries, "no automatic retry");
    await until(() => !check.disabled, "cooldown ended");
    check.click();
    const choices = $("models-confirm-list").innerText;
    expect(choices.includes("GĐ2") && choices.includes("GĐ3") && !$("models-password").disabled, "both slots, one password");
    confirm("example");
    await until(() => check.disabled && check.textContent.includes("2 giây"), "server refused");
    expect(result.textContent.includes("30 giây") && result.dataset.tone === "danger" && !result.textContent.includes("thành công"), result.textContent);
    check.click(); expect(!$("models-confirm").open, "cannot try early");
    await until(() => !check.disabled && check.textContent === "Chạy thử", "ready");
    expect(tries === 1, "no replay");
""")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_history_has_readable_actions_and_missing_dates(self):
        mock = CODEX_HTTP + r"""
const historyEntries = [
  { ts: "2026-12-07T19:00:00", action: "set", name: "codex-auth", actor: "owner", result: "saved_next_start" },
  { ts: null, action: "set", name: "codex-model", actor: "owner", result: "verify_failed" },
  { ts: "invalid", action: "rollback", name: "assistant-models", actor: "owner", result: "rollback_failed" }
];
const historyFetch = window.fetch;
window.fetch = async (path, options) => path === "/api/secrets/history"
  ? new Response(JSON.stringify({ entries: historyEntries })) : historyFetch(path, options);
"""
        self.assert_settings_flow(mock, r"""
    const rows = $("secret-history-rows").children;
    await until(() => rows.length === 3, "read history");
    expect(rows[0].cells[0].textContent === "07/12/2026 19:00" && rows[0].textContent.includes("Đổi tài khoản Codex"), rows[0].textContent);
    expect(rows[1].cells[0].textContent === "—" && rows[1].textContent.includes("Lưu model") && rows[1].textContent.includes("Xác minh thất bại"), rows[1].textContent);
    expect(rows[2].cells[0].textContent === "—" && rows[2].textContent.includes("Khôi phục thất bại"), rows[2].textContent);
    historyEntries.length = 0; $("secrets-refresh-btn").click();
    await until(() => !rows.length && $("secret-history-status").textContent.includes("trong phạm vi này"), "honest empty history");
""", "secrets/history")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_failed_gd1_read_keeps_choices_without_blocking_the_shared_trial(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;"
                + WORKFLOW_HTTP + LIMITS_HTTP + AI_PAGE_HTTP + r"""
const previousFetch = window.fetch;
let secretReads = 0;
pvAccounts.managed = false;
lmModels.shared = true;
window.fetch = async (path, options) => {
  if (path === "/api/secrets" && ++secretReads === 2) return new Response("{}", { status: 503 });
  return previousFetch(path, options);
};
""")
        self.assert_settings_flow(mock, r"""
    const main = "assistant-models-primary";
    await until(() => shown(main).includes("gpt-fixture") && !$("mb-check").disabled, "both groups");
    const link = $("secret-card-codex-auth")?.querySelector('a[href="#secrets/accounts"]');
    expect(link && link.textContent.includes("AI & Provider"), "single account link");
    pick(main, "gpt-catalog"); shut(main); $("secrets-refresh-btn").click();
    await until(() => $("secrets-updated").querySelector('[data-source="keys"][data-tone="danger"]'), "failed key read");
    expect($("models-save").disabled && $(main).disabled && !$("mb-check").disabled, "independent service");
    expect(shown(main).includes("gpt-catalog") && bar().includes("chưa lưu"), "preserve choice");
    $("secrets-refresh-btn").click();
    await until(() => !$("models-save").disabled && !$(main).disabled, "recovered");
    expect(shown(main).includes("gpt-catalog") && secretReads === 3, "draft lost");
""")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires a preinstalled Chromium for offline UI")
    def test_settings_shared_formatters_keep_missing_money_and_tokens_distinct_from_zero(self):
        mock = ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP + r"""
const costsFetch = window.fetch;
window.fetch = async (path, options) => {
  const response = await costsFetch(path, options);
  if (!path.startsWith("/api/costs")) return response;
  const data = await response.json();
  Object.assign(data.by_stage[0], { tokens_in: null, cache_hit_tokens: null, tokens_out: 0, reasoning_tokens: null,
    api_cost_usd: null, oauth_equivalent_usd: 0, cost_usd: 0.00001 });
  return new Response(JSON.stringify(data));
};
"""
        self.assert_settings_flow(mock, r"""
    await until(() => $("costs-stage-rows").querySelector("strong"), "amounts");
    const cells = [...$("costs-stage-rows").rows[0].cells].slice(2).map(cell => cell.textContent);
    expect(cells.join("|") === "—|0|—|$0|<$0.0001", cells.join("|"));
""", "costs")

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
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, "\n".join(parts) + RESULT_FLOW, "secrets/keys"), "RESULT_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_x3_secret_panel_real_dom_events_and_breakpoints(self):
        for viewport in (390, 900):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, UI_FLOW, "secrets/keys"), "SECRET_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_s4_codex_auth_panel_real_dom_events_and_breakpoints(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODEX_HTTP + CODEX_MODEL_HTTP,
                                                     CODEX_FLOW + CODEX_MODEL_FLOW.replace("PICKER", PICKER), "secrets/keys"), "CODEX_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_workflow_model_pair_check_and_save_in_browser(self):
        for viewport in (390, 1200):
            for legacy_job_found in (True, False):
                with self.subTest(viewport=viewport, legacy_job_found=legacy_job_found):
                    fixture = "const wfLegacyFound = " + str(legacy_job_found).lower() + ";"
                    mock = CODEX_HTTP + CODEX_MODEL_HTTP + fixture + WORKFLOW_HTTP
                    self.assertEqual(self.headless_title(viewport, mock, WORKFLOW_FLOW.replace("PICKER", PICKER)), "WORKFLOW_UI_PASS")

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
            "res-models-link": "a",
            "res-keys-link": "a",
            "res-history-link": "a",
            "costs-view-link": "a",
            "costs-dashboard": "main",
            "secrets-refresh-btn": "button",
        }.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], tag)
        # Icon-only buttons: the name is in the label, and a failed sign-out has its own line.
        self.assertEqual(ids["logout"][1].get("aria-label"), "Đăng xuất")
        self.assertTrue(ids["theme-toggle"][1].get("aria-label"))
        self.assertIn("logout-error", ids)
        self.assertEqual(ids["res-projects-link"][1].get("href"), "#secrets/projects")
        self.assertNotIn("res-accounts-link", ids)  # the Codex accounts are on the page of the models
        self.assertEqual(ids["res-models-link"][1].get("href"), "#secrets/models")
        self.assertEqual(ids["res-keys-link"][1].get("href"), "#secrets/keys")
        self.assertEqual(ids["res-history-link"][1].get("href"), "#secrets/history")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_closed_ticket_and_trace_layout_and_refresh_icon_in_browser(self):
        mock = TICKET_HTTP + r"""
const tClosed = 1766664949, tMerged = 1766664538, tGd2Late = 1766686440;
const closed99 = {
  ...gd1(99, "Lỗi nút xem ảnh trong trình xem kính", "closed", 5),
  progress: ["gd2"],
  closure: {
    at: tClosed,
    reason: "completed",
    prs: [{ number: 100, title: "hotfix/99_glass-viewer-buttons", merged_at: tMerged,
      url: "https://github.com/PersonalProjectJob/microbig/pull/100" }],
  },
};
const notPlanned98 = {
  ...gd1(98, "Đổi màu nền không thực hiện", "closed", 15),
  closure: { at: tClosed, reason: "not_planned", prs: [] },
};
reports.push(closed99, notPlanned98);
const prog99 = {
  number: 99, state: "closed",
  gd2: {
    status: "published", stage: "done", provider: "antigravity", model: "gemini-helium",
    started_at: tGd2Late, updated_at: tGd2Late + 126, finished_at: tGd2Late + 126,
    turn: 2, tool_calls_count: 2, thinking_count: 0, evidence_count: 4,
    verdict: "Không tái hiện được",
    result_summary: "- **Kết luận:** Không tái hiện được lỗi nút xem ảnh trên bản hiện tại.",
    usage: { tokens_in: 933900, tokens_out: 13200 },
    cost_estimate: { usd: 0.3222, pricing_mode: "subscription_equivalent" },
    trace_steps: [
      { kind: "tool", seq: 1, round: 1, ts: tGd2Late + 5, tool: "read_file", status: "done",
        summary: '{"Path":"/data/agentfleet/gd2/projects/1498903305/[ĐÃ CHE]/task/ticket-99/context/telegram/01.jp...',
        args: '{"Path":"/data/agentfleet/gd2/projects/1498903305/[ĐÃ CHE]/task/ticket-99/context/telegram/01.jpg"}',
        result: "A".repeat(300) + "/very/long/path/without/spaces/" + "segment_".repeat(40) },
      { kind: "tool", seq: 2, round: 1, ts: tGd2Late + 10, tool: "run_command", status: "done",
        summary: '{"CommandLine":"npm run test:unit -- --grep glass-viewer-buttons"}',
        args: '{"CommandLine":"npm run test:unit -- --grep glass-viewer-buttons"}', result: "ok" },
      { kind: "message", seq: 3, round: 2, ts: tGd2Late + 120,
        summary: "Đã hoàn tất kiểm chứng ticket `#99` và ghi kết quả vào: - [RESULT.md](file:///data/agentfleet/gd2/projects/1498903305/task/ticket-99/RESULT.md)",
        text: "Đã hoàn tất kiểm chứng ticket #99." },
    ],
  },
};
const oneKindProgress = {
  number: 98, state: "closed",
  gd2: {
    status: "done", stage: "done", provider: "codex", model: "gpt-6.3-astra",
    started_at: tClosed - 300, updated_at: tClosed - 200, finished_at: tClosed - 200,
    turn: 1, tool_calls_count: 1, thinking_count: 0,
    trace_steps: [{ kind: "tool", seq: 1, round: 1, tool: "read_file", status: "done",
      args: '{"Path":"/repo/src/index.tsx"}', summary: '{"Path":"/repo/src/index.tsx"}' }],
  },
};
const prevFetch = window.fetch;
let holdRefresh = null;
window.fetch = async (path, options = {}) => {
  const json = (data, status = 200) => new Response(JSON.stringify(data), { status });
  if (holdRefresh && path.startsWith("/api/agent-reports")) await holdRefresh;
  if (path === "/api/agent-reports/99") return json({ ...shop, ...closed99, issue_url: "https://github.com/PersonalProjectJob/microbig/issues/99" });
  if (path === "/api/agent-reports/99/progress") return json({ ...shop, ...prog99 });
  if (path === "/api/agent-reports/98") return json({ ...shop, ...notPlanned98, progress: ["gd2"], issue_url: "https://github.com/PersonalProjectJob/microbig/issues/98" });
  if (path === "/api/agent-reports/98/progress") return json({ ...shop, ...oneKindProgress });
  return prevFetch(path, options);
};
"""
        flow = TICKET_FLOW.replace("CHECK_TICKET", r"""
    await until(() => card("1498903305-99"), "closed 99 on board");
    const c99 = card("1498903305-99"), c98 = card("1498903305-98"), c66 = card("1498903305-66");
    expect(c99.closest(".board-column").dataset.place === "done", "99 in Xong");
    expect(c99.textContent.includes("Đã xử lý · PR #100"), "99 label: " + c99.textContent);
    expect(c98.closest(".board-column").dataset.place === "done" && c98.textContent.includes("Đã đóng, không làm"), "98 label");
    expect(c66.closest(".board-column").dataset.place === "done" && c66.textContent.includes("Ticket đã đóng"), "66 label");
    expect(!$("agent-project"), "#agent-project must be removed");
    const btn = $("agent-refresh");
    expect(btn.classList.contains("icon-btn") && btn.getAttribute("aria-label") === "Làm mới" && btn.title === "Làm mới", "refresh icon-btn attrs");
    c99.click();
    await until(() => $("ticket-closure"), "closure banner");
    expect($("ticket-state").textContent === "Đã xử lý · PR #100", "detail state: " + $("ticket-state").textContent);
    const banner = $("ticket-closure");
    expect(banner.textContent.includes("Đã xử lý ngoài Agent") && banner.textContent.includes("PR #100 đã merge")
      && banner.textContent.includes("Issue đóng"), "banner text: " + banner.textContent);
    expect(banner.querySelector('a[href="https://github.com/PersonalProjectJob/microbig/pull/100"]')
      && banner.querySelector('a[href="https://github.com/PersonalProjectJob/microbig/issues/99"]'), "banner links");
    const steps = [...find("#ticket-steps .gd2-stepper").children];
    expect(steps[4].dataset.state === "done" && steps[5].textContent.includes("Không theo dõi")
      && steps[6].textContent.includes("Không theo dõi"), "stepper states");
    await until(() => $("ticket-analysis"), "gd2 result");
    expect($("ticket-analysis").textContent.includes("Không tái hiện được")
      && $("ticket-analysis").textContent.includes("GĐ2 chạy sau khi ticket đã đóng, nên không còn thấy lỗi."), "gd2 late note");
    expect(!find("#delivery-card h2").textContent.includes("GĐ2 chạy sau"), "not headline");
    const tech = find('details[data-key="technical"]');
    tech.open = true;
    await until(() => tech.querySelector(".gd2-round"), "trace rounds");
    expect(!tech.querySelector('[data-mode="thinking"]'), "0-count filter omitted");
    expect(tech.querySelector('[data-mode="tool"]') && tech.querySelector('[data-mode="message"]'), "non-zero filters kept");
    const previews = [...tech.querySelectorAll(".gd2-round-preview")].map(n => n.textContent);
    expect(previews[0] === "read_file · 01.jpg", "clean tool preview: " + previews[0]);
    expect(!previews[1].includes("`") && !previews[1].includes("file://") && previews[1].includes("RESULT.md"),
      "clean markdown preview: " + previews[1]);
    const r1 = tech.querySelector('details[data-key="gd2-round-1"]');
    r1.open = true;
    for (const d of r1.querySelectorAll("details")) d.open = true;
    const cardRect = tech.getBoundingClientRect();
    for (const el of tech.querySelectorAll(".gd2-trace, .gd2-round, .gd2-round > summary, .gd2-round-preview, .step, pre")) {
      const r = el.getBoundingClientRect();
      expect(r.right <= cardRect.right + 1, "overflow " + el.className + " " + r.right + " > " + cardRect.right);
    }
    go("1498903305/98");
    await until(() => $("ticket-state")?.textContent === "Đã đóng, không làm", "98 detail");
    const tech98 = find('details[data-key="technical"]');
    tech98.open = true;
    await until(() => tech98.querySelector(".gd2-round"), "98 trace");
    expect(!tech98.querySelector(".gd2-trace-filters"), "single kind omits filter row");
    if (innerWidth >= 768) {
      const h = $("agent-title").getBoundingClientRect(), b = btn.getBoundingClientRect();
      expect(Math.abs(h.top + h.height / 2 - (b.top + b.height / 2)) <= 6 && b.left >= h.right - 1, "head alignment");
      let release;
      holdRefresh = new Promise(r => { release = r; });
      const beforeTop = h.top;
      btn.focus(); btn.click();
      expect(btn.getAttribute("aria-busy") === "true" && btn.dataset.loading === "true"
        && document.activeElement === btn && Math.abs($("agent-title").getBoundingClientRect().top - beforeTop) < 1, "refresh busy");
      release(); holdRefresh = null;
      await until(() => !btn.dataset.loading, "refresh done");
    }
""")
        for viewport in (390, 1366):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, flow, "agent-reports"), "TICKET_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_v2_theme_resource_tabs_and_responsive_shell_in_browser(self):
        for viewport in (390, 780, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, V2_SHELL_FLOW, "secrets/keys"), "V2_SHELL_PASS")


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
  // Measure the target in the open card, after its entrance transform.
  panel.parentElement.getAnimations().forEach(animation => animation.finish());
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
  must(account().slice(0, 5).join("|") === "Tài khoản|a***@example.com|Gói|Plus|Xác minh"
    && /\d\d\/\d\d\/2026 \d\d:\d\d/.test(account()[5]) && account().slice(6).join("|") === "Bản trước|Có",
    "account metadata rows");
  await until(() => !byId("secret-history-table").hidden, "history not refreshed");
  must(byId("secret-history-rows").innerText.includes("Đã lưu, áp dụng ở kết nối kế tiếp"), "history label");
  must(byId("secret-history-rows").innerText.includes("Đổi tài khoản Codex") && !byId("secret-history-rows").innerText.includes("codex-auth"), "history account");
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
const wfConnections = { app_server: { models: ["gpt-fixture", "gpt-catalog"], efforts: ["low", "medium", "high"] },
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
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 30)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  const main = "assistant-models-primary", repro = "codex-model-primary";
  const result = name => $(name + "-result").textContent.replace("Model chính: ", ""), told = at => JSON.parse(wfPosts.at(at).body.value);
  const typeIn = (id, text, label) => {
    all(id); const search = $(id + "-pop").querySelector("input");
    search.value = text; search.dispatchEvent(new Event("input", { bubbles: true }));
    const row = rows(id).find(item => read(item) === label); expect(row, "typed id " + rows(id).map(read).join(" / ")); row.click();
  };
  try {
    await until(() => $(main) && !$(main).disabled && shown(repro).startsWith(defaultModel), "board");
    expect(document.querySelectorAll("#models-units .model-unit").length === 3 && !document.getElementById("code-repro-models-title"),
      "one row per job, and none for the staged Code Repro");
    const kept = wfLegacyFound ? "Đã chạy thử và lưu cấu hình dự kiến" : "Xem các thao tác đã lưu trong Lịch sử";
    await until(() => $("secret-resume").textContent.includes(kept), "legacy Code Repro job result");
    expect(!sessionStorage.getItem("listener-admin.secret-job") && !$(repro).disabled && wfPosts.length === 0, "legacy job blocked the board or was sent again");
    expect(shown(main) === "gpt-fixture | Codex · Mặc định", shown(main));
    expect(offered(main) === "gpt-fixture | Codex / gpt-catalog | Codex", offered(main));

    // An id typed by hand goes to the connection that can take it.
    const alias = "gpt-Exact.Custom";
    typeIn(main, alias, "Dùng ID “" + alias + "” | Codex"); shut(main);
    expect(bar() === "1 thay đổi chưa lưu trong 1 nhóm", bar());
    tryGroup("assistant-models-check");
    await until(() => wfPosts.length === 1, "pending check");
    const stored = sessionStorage.getItem("listener-admin.codex-choice-job"), retry = JSON.parse(stored);
    expect(retry.id === wfPosts[0].id && retry.name === wfAssistant && retry.action === "check"
      && (crypto.subtle ? /^[a-f0-9]{64}$/.test(retry.digest) : retry.digest === null), "check retry metadata");
    expect(!stored.includes(alias) && !Object.hasOwn(retry, "target"), "a draft was persisted");
    expect($("models-save").hidden && bar() === "Đang chạy thử Đọc tin và viết ticket…", bar());
    wfHoldCheck = false;
    await until(() => result(wfAssistant) === "Chạy thử thành công. Chưa lưu.", "check result");
    expect(told(0).primary.connection === "app_server" && told(0).primary.model === alias && told(0).primary.effort === null
      && told(0).fallback === null && Object.keys(wfPosts[0].body).length === 2 && !Object.hasOwn(wfPosts[0].body, "confirm_password"), "check payload");
    expect(wfStates[wfAssistant].pair.primary.model === wfInitial.model, "check persisted");

    // Two jobs, one password. The first is refused by its test: it keeps its choice, the second is saved.
    pick(repro, otherModel); shut(repro);
    wfFailure = "auth";
    $("models-save").click();
    expect($("models-confirm").open && $("models-confirm-list").children.length === 2
      && $("models-confirm-list").innerText.includes("Codex · " + defaultModel + " · Mặc định (low) → Codex · " + otherModel + " · Mặc định (low)"), $("models-confirm-list").innerText);
    modelExperiment.complete = true;
    confirm(sentinelPassword);
    await until(() => bar() === "Đã lưu 1 nhóm. 1 nhóm chưa lưu được. Xem lý do ở từng nhóm.", bar());
    expect(!$("models-confirm").open && !$("models-password").value, "the password is gone with the dialog");
    expect(result(wfAssistant).includes("Model dự phòng · DeepSeek") && result(wfAssistant).includes("từ chối xác thực"), result(wfAssistant));
    expect(shown(main).startsWith(alias) && !$("models-save").hidden && !$("models-save").disabled, "the refused choice is still there to save");
    expect(modelExperiment.posts.length === 1 && modelExperiment.status.effective === otherModel, "the other job was saved");
    wfFailure = null;

    // Unsaved choices survive a refresh and a visit to another page. The key form names itself when it is in the way.
    $("secrets-refresh-btn").click(); location.hash = "#costs";
    await until(() => $("secrets-dashboard").hidden, "left"); location.hash = "#secrets/models";
    await until(() => !$("secrets-dashboard").hidden && bar() === "1 thay đổi chưa lưu trong 1 nhóm", "back " + bar());
    expect(shown(main).startsWith(alias), "the draft stays");
    location.hash = "#secrets/keys";
    const key = await until(() => document.querySelector('[data-secret-name="gh-token"][data-secret-action="set"]:enabled'), "key button");
    key.click(); await until(() => bar().includes("Form thay key đang mở ở Key & Secrets"), bar());
    expect($("models-save").disabled && !$(main).disabled, "choosing goes on, saving waits");
    $("secret-close").click(); await until(() => bar() === "1 thay đổi chưa lưu trong 1 nhóm", bar());

    save(sentinelPassword);
    await until(() => result(wfAssistant).includes("Assistant vẫn dùng model như trước"), "saved, but not in use yet: " + result(wfAssistant));
    expect(wfStates[wfAssistant].pair.primary.model === alias, "saved pair");

    // Going back asks first, and sends the version that was on the screen.
    pick(main, "gpt-catalog"); shut(main);
    $("assistant-models-rollback").click();
    expect($("models-confirm").open && $("models-confirm-title").textContent.startsWith("Quay về lần lưu trước"), "asks");
    $("models-confirm-cancel").click(); const before = wfPosts.length;
    expect(!$("models-confirm").open && shown(main).startsWith("gpt-catalog") && wfPosts.length === before, "cancel keeps the draft");
    $("assistant-models-rollback").click(); confirm(sentinelPassword);
    await until(() => result(wfAssistant) === "Đã quay về lựa chọn trước.", "rollback " + result(wfAssistant));
    expect(wfPosts.at(-1).action === "rollback" && wfPosts.at(-1).body.prev_ref === wfPreviousRef && !Object.hasOwn(wfPosts.at(-1).body, "value"), "rollback payload");
    expect(shown(main) === "gpt-fixture | Codex · Mặc định", shown(main));
    pick(main, "gpt-catalog"); shut(main); $("models-discard").click();
    expect(!bar() && shown(main).startsWith("gpt-fixture"), "discard");
    expect(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "horizontal overflow");
    document.title = "WORKFLOW_UI_PASS";
  } catch (error) { document.title = "FAIL: " + error.message; }
})();
"""


CODEX_MODEL_FLOW = r"""
async function testCodexModel() {
  const expect = must;
PICKER
  const main = "codex-model-primary", spare = "codex-model-fallback", model = modelExperiment, status = model.status;
  const result = () => $("codex-model-result").textContent, warning = () => $("codex-model-warning").textContent;
  const sent = () => model.posts.at(-1);
  async function refresh() {
    byId("batch-view-link").click();
    await until(() => byId("secrets-dashboard").hidden, "left Secrets view");
    byId("res-models-link").click();
    await until(() => !byId("secrets-dashboard").hidden, "returned to Secrets view");
    await wait(60);
  }
  const type = (id, text) => { all(id); const input = $(id + "-pop").querySelector("input"); input.value = text; input.dispatchEvent(new Event("input", { bubbles: true })); return rows(id).map(read); };
  const saved = async what => { await until(() => bar() === "Đã lưu xong Tìm bước tái hiện lỗi.", what + ": " + bar() + " / " + result()); };
  model.enabled = experiment.configured = experiment.helper = true;
  await refresh();
  must(shown(main) === defaultModel + " | Codex · Mặc định (low)" && !bar() && $("codex-model-rollback").hidden, "unchanged default " + shown(main));
  must($(spare).disabled && $(spare).closest(".model-slot").innerText.includes("chưa hỗ trợ dự phòng"), "the old helper does not support a fallback");

  // The level alone is a change. Refusals keep the dialog or the choice.
  $(main).click(); slide(main, 3); shut(main);
  must(shown(main) === defaultModel + " | Codex · high" && bar() === "1 thay đổi chưa lưu trong 1 nhóm", bar());
  $("models-save").click(); $("models-confirm-ok").click();
  must(!model.posts.length, "sent without a password");
  confirm("wrong");
  await until(() => $("models-confirm-error").textContent === "Sai mật khẩu Admin.", "reauth response");
  model.locked = true; confirm(sentinelPassword);
  await until(() => $("models-confirm-error").textContent.startsWith("Xác thực tạm khóa. Thử lại sau"), "lockout response");
  must($("models-confirm").open && document.activeElement === $("models-password") && !$("models-password").value, "stays open for another try");
  model.locked = false; model.appServerBusy = true; confirm(sentinelPassword);
  await until(() => result().includes("Bot đang xử lý ca Code Repro"), "active app server refusal");
  must(!$("models-confirm").open && !model.polls && shown(main).endsWith("high"), "busy refusal started a job or lost the choice");
  model.appServerBusy = false; model.lost = true; save(sentinelPassword);
  await until(() => result().includes("Chưa tìm thấy thao tác"), "lost ack");
  const lost = sent();
  model.lost = false; save(sentinelPassword);
  must(sent().id === lost.id && sent().body.value === lost.body.value, "the same change goes out under the same id");
  await until(() => model.polls > 0 && $(main).disabled && !$("models-confirm").open, "busy");
  model.check = "model_refused"; model.complete = true;
  await until(() => result().includes("Tài khoản không dùng được model hoặc mức suy luận"), "model refusal");
  must(status.effective_effort === "low" && shown(main).endsWith("high") && !$("models-save").hidden, "failure changed the pair or lost the choice");
  model.check = null; pick(main, otherModel); shut(main); save(sentinelPassword);
  must(sent().id !== lost.id && sent().body.value === otherModel + " high" && sent().csrf === "a".repeat(64), "another change has its own id");
  await saved("saved pair");
  must(result().includes("Đã lưu " + otherModel + " · high") && shown(main) === otherModel + " | Codex · high", result());

  status.previous_effort = "medium"; await refresh();
  $("codex-model-rollback").click();
  must($("models-confirm-list").innerText.includes(defaultModel + " · medium"), "rollback names what comes back");
  confirm(sentinelPassword);
  must(sent().action === "rollback" && sent().body.prev_ref === previousModelRef && !Object.hasOwn(sent().body, "value"), "rollback payload");
  await until(() => shown(main) === defaultModel + " | Codex · medium", "rollback pair");

  // A saved choice the server no longer takes is named, and any choice repairs it.
  Object.assign(status, { selected_state: "not_allowed", selected: "retired-model", selected_effort: null, previous: "retired-model", previous_effort: null, effective_effort: "low" });
  await refresh();
  must(warning().includes("đang dùng mặc định " + defaultModel) && $("codex-model-rollback").hidden && !bar(), "model removed from allowlist " + warning());
  pick(main, defaultModel); shut(main); save(sentinelPassword); await saved("repaired");
  must(!warning() && sent().body.value === defaultModel, "repair " + sent().body.value);

  // Ids typed by hand.
  must(!type(main, "model.preview").length, "an old helper takes no typed id"); shut(main);
  Object.assign(status, { custom_supported: true, previous_custom: false }); await refresh();
  must(!type(main, "invalid/id").length, "invalid id"); shut(main);
  must(type(main, "model.preview ").join() === "Dùng ID “model.preview” | Codex", rows(main).map(read).join());
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "open model menu overflow");
  const input = $(main + "-pop").querySelector("input");
  input.setSelectionRange(3, 6, "backward"); await refreshModelStatus();
  must(input.selectionStart === 3 && input.selectionEnd === 6 && !$(main + "-pop").hidden, "a status refresh moved the caret or closed the menu");
  rows(main)[0].click(); slide(main, 2); shut(main);
  must(shown(main) === "model.preview | Codex · medium", shown(main));
  await refreshModelStatus(); must(shown(main) === "model.preview | Codex · medium" && bar() === "1 thay đổi chưa lưu trong 1 nhóm", "refresh lost a typed id");
  tryGroup("codex-model-check");
  await until(() => result().includes("model.preview · medium") && result().includes("Chưa lưu"), "custom success");
  must(sent().action === "check" && sent().body.value === "custom/model.preview medium" && !Object.hasOwn(sent().body, "confirm_password"), "check payload");
  await until(() => !$("models-save").hidden, "check over"); save(sentinelPassword); await saved("save custom");
  await refresh(); must(shown(main) === "model.preview | Codex · medium" && !bar(), "a saved typed id is not missing: " + shown(main));
  type(main, "x".repeat(128)); must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "long id overflow"); shut(main);

  // The fallback.
  Object.assign(status, { allowed: [defaultModel, otherModel], fallback_model: null, previous_fallback_model: null }); await refresh();
  must(!$(spare).disabled && shown(spare) === "Không có dự phòng", "fallback");
  type(spare, "model.preview"); rows(spare)[0].click(); shut(spare);
  must($("models-save").disabled && bar().includes("dự phòng phải khác model chính"), "a duplicate fallback may not be saved");
  pick(spare, otherModel); slide(spare, 3); shut(spare); save(sentinelPassword); await saved("fallback save");
  must(sent().body.value === "custom/model.preview medium | " + otherModel + " high" && shown(spare) === otherModel + " | Codex · high", sent().body.value);
  pick(spare, "Không có dự phòng"); save(sentinelPassword);
  await until(() => status.fallback_model === null, "clear fallback");
  must(sent().body.value === "custom/model.preview medium | ~", "clear fallback explicitly");
  await saved("cleared");

  status.transport = "router"; await refresh();
  must($(main).disabled && $("codex-model-check").disabled && warning().includes("Bot đang dùng router"), "router");
  model.enabled = false; experiment.helper = false; await refresh();
  must($(main).disabled && warning(), "helper unavailable");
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
  if (path.startsWith("/api/messages?")) return reply(200, { items: [summary(8, "assistant_decide", "READY"),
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
  document.querySelector("#message-tech > summary").click();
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

  must(text(document.querySelector("#run-decision .badge")) === "Tái hiện trên mã nguồn"
    && document.querySelector("#run-decision .badge").dataset.tone === "idle", "badge");
  must(text(document.querySelector("#run-decision")).includes("chỉ đọc"), "missing read-only qualification");
  const heading = document.querySelector("#run-decision").closest("article").querySelector("h3");
  must(text(heading) === "4Kết luận Code Repro", "decision heading: " + text(heading));
  const proposal = text(document.querySelector("#run-proposal"));
  must(proposal.includes("Lần gọi cuối 2") && !proposal.includes("Lần gọi cuối 0"), "proposal context: " + proposal);
  must(proposal.includes("Đầu ra thô của lần gọi 2"), "final output not offered: " + proposal);
  must(document.documentElement.scrollWidth <= viewport, "horizontal overflow at " + viewport);

  location.hash = "#run-8";
  await until(() => text(document.querySelector("#batch-trace-title")).includes("8") && steps().length === 1, "legacy run not shown");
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
  if (path.startsWith("/api/messages?")) return reply(200, { items: [summary], next_before: null });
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
  const toggle = byId("theme-toggle"), icons = () => ["theme-sun", "theme-moon"]
    .filter(id => getComputedStyle(byId(id)).display !== "none").join();
  must(toggle.closest(".app-topbar") && toggle.getClientRects().length, "theme button not visible in the top bar");
  must(innerWidth - toggle.getBoundingClientRect().right < 40, "theme button not at the right edge");
  must(icons() === "theme-sun" && toggle.title === "Chuyển sang giao diện tối", "light icon: " + icons());
  toggle.click();
  must(document.documentElement.dataset.theme === "dark", "theme toggle did not switch to dark");
  must(icons() === "theme-moon" && toggle.getAttribute("aria-label") === "Chuyển sang giao diện sáng", "dark icon: " + icons());
  toggle.click();
  must(document.documentElement.dataset.theme === "light", "theme toggle did not switch back to light");
  // The bot's state is short in the sidebar; the process number is in the hint and on the page of the keys.
  must(byId("sidebar-bot-state").dataset.state === byId("secret-bot-state").dataset.state
    && byId("sidebar-bot-state").textContent.trim() && !byId("sidebar-bot-state").textContent.includes("PID"),
    "sidebar bot state: " + byId("sidebar-bot-state").textContent);

  // Resource sub-view routing (#secrets/keys, #secrets/history, #secrets/models, #secrets)
  for (const [linkId, expectedTab] of [
    ["res-keys-link", "keys"],
    ["res-history-link", "history"],
    ["res-models-link", "models"],
    ["res-projects-link", "projects"]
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
