"""Offline Chromium exercises the shipped controls at desktop and phone widths."""
import json
import os
import unittest

from tests import test_admin_static as ui
from tests.test_model_prices import NOW, apply, feed_data, plan, prices, rate, turn


def mock():
    settings = prices.Settings()
    apply(settings, rate(model="gpt-6.1-sol", prices=[2.5, .125, 12], source="https://example.org/prices"), NOW - 200)
    apply(settings, plan())
    usage = [turn(model="gpt-6.1-sol", tokens_in=73600000), turn(model="gemini-3.8-flash")]
    usage.extend([turn(model="gemini-4-neon", provider="antigravity")] * 12)
    usage.extend([turn(model="gemini-xenon", provider="antigravity")] * 12)
    data = prices.summarize(settings, usage, set(), "2026-12", NOW, feed_data())
    data.update(writable=True, now=NOW, csrf_token="a" * 64)
    return (ui.CODEX_HTTP + ui.CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;"
            + ui.WORKFLOW_HTTP + ui.LIMITS_HTTP + ui.AI_PAGE_HTTP
            + "const priceData = " + json.dumps(data) + ";" + PRICE_HTTP)


def cost_mock(proposals=()):
    """Use the same project overview as the costs page, with a missing price in this period."""
    reports = ui.OVERVIEW_HTTP.replace("return { missing, summary: { ...total, stage,",
        'return { missing, missing_prices: {"gemini-4-neon":12}, can_manage_prices:true, summary: { ...total, stage,')
    reports = reports.replace("unknown_model_turns: 0, avg_cost_per_model_turn", "unknown_model_turns: 12, avg_cost_per_model_turn")
    return (ui.ANSWER_HTTP + ui.BOARD_HTTP + reports + "const priceData = " +
            json.dumps({"writable": True, "csrf_token": "a" * 64, "table": [], "plans": [], "totals": [], "proposals": list(proposals), "failed": [],
                        "month": "2026-12", "missing": {"gemini-4-neon": 12}}) + ";" + PRICE_HTTP)


PRICE_HTTP = r"""
const priorPriceFetch = window.fetch, sentPrices = [], priceErrors = [];
window.addEventListener("error", event => priceErrors.push(event.message));
window.fetch = async (path, options = {}) => {
  if (!path.startsWith("/api/prices")) return priorPriceFetch(path, options);
  if (options.method !== "POST") return new Response(JSON.stringify(priceData));
  if (options.headers["X-CSRF-Token"] !== priceData.csrf_token) throw new Error("CSRF");
  const body = JSON.parse(options.body);
  if (path.endsWith("/preview")) return new Response(JSON.stringify({ preview:"ok", flags:["Kiểm tra lại giá."], count:12, delta:3.5 }));
  if (body.confirm_password !== "ok") return new Response(JSON.stringify({error:"reauth_failed"}), {status:401});
  sentPrices.push(body);
  return new Response("{}");
};
"""

FLOW = r"""
(async () => {
  const el = id => document.getElementById(id);
  const wait = async test => {
    for (let i = 0; i < 80; i++) { if (test()) return; await new Promise(r => setTimeout(r, 40)); }
    throw new Error("timeout " + el("prices-status").textContent + " " + el("price-error").textContent);
  };
  const check = (ok, message) => { if (!ok) throw new Error(message); };
  const click = name => document.querySelector('[aria-label="' + name + '"]').click();
  const fit = () => {
    // Virtual time advances timers but not compositor animations. Measure the settled controls.
    for (const animation of document.getAnimations()) if (animation.effect.getTiming().iterations === 1) animation.finish();
    for (const node of document.querySelectorAll(".price-area, .price-area .price-row, .price-area .price-offer, .price-area button, .price-area .field")) {
      if (!node.getClientRects().length) continue;
      check(node.scrollWidth <= node.clientWidth + 2, "overflow " + (node.id || node.className) + " " + node.scrollWidth + "/" + node.clientWidth);
      if (node.matches("button,.field")) check(node.getBoundingClientRect().height >= 43.5, "height " + node.id + " " + node.getBoundingClientRect().height + " " + node.textContent);
    }
  };
  try {
    await wait(() => el("prices-proposals").children.length);
    el("prices-jump").click();
    check(document.querySelectorAll(".price-offer").length === 2, "offers");
    check(el("prices-missing").textContent.includes("gemini-xenon12 lượt") && !el("prices-missing").textContent.includes("gemini-4-neon"), "missing");
    check([...document.querySelectorAll(".price-offer")].some(row => row.textContent.includes("gemini-4-neon") && row.textContent.includes("12 lượt")), "one place");
    check(el("plans-summary").textContent.includes("$124"), "plans");
    fit();
    const sources = document.querySelector(".price-sources");
    sources.querySelector("summary").click();
    check(sources.open && sources.querySelectorAll("a[href^=https]").length === 2, "sources");
    sources.querySelector("summary").click();
    const pick = document.querySelector('[aria-label="Duyệt · gemini-3.8-flash"]');
    check(pick.disabled, "choice required");
    click("models.dev · gemini-3.8-flash");
    check(!pick.disabled, "choose");
    click("Sửa rồi duyệt · gemini-3.8-flash");
    check(el("price-rate-0").value === "1.5" && el("price-fill").parentNode.hidden, "selection");
    el("price-close").click();
    await new Promise(r => setTimeout(r, 50));
    click("Lịch sử · gpt-6.1-sol");
    const history = document.querySelector(".price-history:not([hidden])");
    check(history.innerText.includes("Nhập tay"), "history");
    const grid = history.closest('[role="table"]');
    check(grid.getAttribute("aria-label") && grid.querySelectorAll('[role="columnheader"]').length === 6, "columns");
    check(history.querySelector('[role="cell"]').getAttribute("aria-label").includes("gpt-6.1-sol"), "history label");
    if (innerWidth > 900) {
      history.scrollIntoView({block:"center", behavior:"instant"});
      const head = grid.querySelector(".price-head").getBoundingClientRect();
      check(grid.getBoundingClientRect().top < 0 && head.top >= 0
        && head.top - grid.closest("#secrets-dashboard").getBoundingClientRect().top < 2 && head.bottom <= history.getBoundingClientRect().top
        && document.elementFromPoint(head.left + 30, head.top + 10)?.closest(".price-head"), "visible sticky headings " + head.top);
    }
    click("Nhập giá · gemini-xenon");
    check(el("price-model").value === "gemini-xenon" && el("price-fill").checked, "manual form");
    [3,.15,15].forEach((v, i) => el("price-rate-" + i).value = v);
    await new Promise(r => setTimeout(r, 500));
    fit();
    el("price-submit").click();
    await wait(() => !el("price-review").hidden);
    check(el("price-impact").textContent.includes("12 lượt") && el("price-confirm").required, "impact");
    el("price-confirm").click();
    el("price-password").value = "bad";
    el("price-submit").click();
    await wait(() => el("price-error").textContent.includes("Sai mật khẩu"));
    check(!sentPrices.length && !el("price-password").value, "wrong password");
    el("price-password").value = "ok";
    el("price-submit").click();
    await wait(() => sentPrices.length === 1 && !el("price-dialog").open);
    check(sentPrices[0].change.confirmed && sentPrices[0].preview === "ok", "confirmed");
    await new Promise(r => setTimeout(r, 50));
    el("plans-add").click();
    await new Promise(r => setTimeout(r, 500));
    fit();
    check(el("price-start").value === "2026-12" && el("price-connection").value === "codex", "plan");
    el("price-close").click();
    click("Duyệt · gemini-4-neon");
    await wait(() => !el("price-review").hidden);
    check(el("price-summary").textContent.includes("3 / 0.15 / 15"), "agree approval");
    el("price-close").click();
    click("Bỏ qua · gemini-3.8-flash");
    await wait(() => !el("price-review").hidden);
    check(el("price-summary").textContent.includes("hiện lại"), "ignore");
    el("price-close").click();
    el("prices-new").click();
    el("price-model").value = "gemini-helium";
    el("price-model").dispatchEvent(new Event("input"));
    check(el("price-platform").value === "google" && el("price-fill").checked, "manual add");
    el("price-fill").click();
    el("price-platform").dispatchEvent(new Event("input"));
    check(!el("price-fill").checked, "respect fill choice");
    check(!priceErrors.length, priceErrors.join());
    document.title = "PRICE_PASS";
  } catch (error) { document.title = "PRICE_FAIL " + error.message + " " + error.stack + " " + priceErrors.join(); }
})();
"""


@unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires installed Chromium")
class PriceUiTests(unittest.TestCase):
    def test_cost_notice_opens_the_model(self):
        flow = r"""
(async () => {
  const el = id => document.getElementById(id);
  const wait = async fn => {
    for (let i = 0; i < 100; i++) { if (fn()) return; await new Promise(r => setTimeout(r, 40)); }
    throw new Error(el("costs-status").textContent);
  };
  try {
    await wait(() => el("costs-prices").querySelector("button"));
    if (!el("costs-status").textContent.includes("Tạm tính") || !el("costs-prices").innerText.includes("12 lượt")) throw new Error("missing");
    if (priceData.proposals.length) {
      await wait(() => el("costs-offers").querySelector(".price-offer"));
      if (!el("costs-offers").textContent.includes("12 lượt") || !el("costs-missing").hidden) throw new Error("one place");
      if (document.documentElement.scrollWidth > innerWidth) throw new Error("overflow");
      el("costs-offers").querySelector('[aria-label="Duyệt · gemini-4-neon"]').click();
      await wait(() => !el("price-review").hidden);
      if (!el("price-summary").textContent.includes("3 / 0.15 / 15")) throw new Error("summary");
      el("price-confirm").click();
      el("price-password").value = "ok";
      el("price-submit").click();
      await wait(() => sentPrices.length === 1 && !el("price-dialog").open);
      if (sentPrices[0].change.prices.join() !== "3,0.15,15" || !sentPrices[0].change.fill) throw new Error("approval");
      document.title = "COST_PRICE_PASS";
      return;
    }
    el("costs-missing").querySelector("button").click();
    await wait(() => el("price-dialog").open);
    if (el("price-model").value !== "gemini-4-neon" || !el("price-fill").checked) throw new Error("form");
    document.title = "COST_PRICE_PASS";
  } catch (e) { document.title = "COST_FAIL " + e.message + " " + priceErrors.join(); }
})();
"""
        offer = prices.proposal(prices.Settings(), prices.Settings().catalog(), "gemini-4-neon", feed_data(), NOW)
        for width, offers in ((360, [offer]), (390, []), (1366, [offer]), (1920, [])):
            with self.subTest(width=width):
                self.assertEqual(ui.AdminStaticTests().headless_title(width, cost_mock(offers), flow, "costs"), "COST_PRICE_PASS")

    def test_price_page(self):
        for width in (360, 390, 1366, 1920):
            with self.subTest(width=width):
                result = ui.AdminStaticTests().headless_title(width, mock(), FLOW, "secrets/models")
                self.assertEqual(result, "PRICE_PASS")

    def test_agent_price_setting_and_auto_sync(self):
        base = prices.summarize(prices.Settings(), [turn(model="claude-sonnet-5-5", provider="claude")], set(), "2026-12", NOW, {"checked": None, "sources": {}})
        base.update(
            writable=True, now=NOW, csrf_token="a" * 64,
            price_agent={"configured": True, "saved": True,
                         "selected": {"primary": {"model": "claude:claude-sonnet-5-5", "effort": "medium"},
                                      "fallback": {"model": "gpt-6.3-astra", "effort": "medium"}}},
        )
        agent_cfg = {
            "configured": True, "csrf_token": "a" * 64, "catalog": "c" * 64, "revision": "r" * 64,
            "options": {"claude:claude-sonnet-5-5": ["medium", "high"], "gpt-6.3-astra": ["medium", "high"]},
            "selected": base["price_agent"]["selected"], "previous": None, "saved": True, "check": None,
        }
        setup = (
            ui.CODEX_HTTP + ui.CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;"
            + ui.WORKFLOW_HTTP + ui.LIMITS_HTTP + ui.AI_PAGE_HTTP
            + "const basePrice = " + json.dumps(base) + "; const agentCfg = " + json.dumps(agent_cfg) + ";"
            + r"""
const priorAgentFetch = window.fetch, agentEvents = [], agentErrors = [];
let checkStep = 0;
window.addEventListener("error", e => agentErrors.push(e.message));
window.fetch = async (path, options = {}) => {
  if (path === "/api/prices/agent") {
    return new Response(JSON.stringify(agentCfg));
  }
  if (path.startsWith("/api/prices")) {
    if (options.method === "POST" && path.endsWith("/check")) {
      checkStep = 1;
      agentEvents.push("check");
      return new Response(JSON.stringify({ asked: true, id: "deadbeef0102", count: 1, agent: agentCfg.selected }), { status: 202 });
    }
    if (options.method === "POST" && path.endsWith("/sync-check")) {
      checkStep = 2;
      agentEvents.push("sync");
      return new Response(JSON.stringify({ id: "deadbeef0102", applied: ["claude-sonnet-5-5"], skipped: [] }));
    }
    const snap = JSON.parse(JSON.stringify(basePrice));
    if (checkStep >= 1) {
      snap.checked = basePrice.now;
      snap.agent_check = {
        id: "deadbeef0102", status: "done", started_at: basePrice.now - 2, checked: basePrice.now,
        agent: { model: "claude:claude-sonnet-5-5", effort: "medium", provider: "claude", label: "Claude · claude-sonnet-5-5 · medium" },
        requested: ["claude-sonnet-5-5"], found: ["claude-sonnet-5-5"], not_found: [], error: null,
      };
    }
    if (checkStep >= 2) {
      snap.missing = {};
      snap.table = [{ model: "claude-sonnet-5-5", platform: "anthropic", label: "Anthropic", prices: [3, 0.3, 15],
        current: { origin: "agent", start: basePrice.now, prices: [3, 0.3, 15], actor: "Agent · Claude", source: "https://www.anthropic.com/pricing" },
        history: [{ origin: "agent", start: basePrice.now, prices: [3, 0.3, 15], actor: "Agent · Claude", source: "https://www.anthropic.com/pricing" }] }, ...snap.table];
    }
    return new Response(JSON.stringify(snap));
  }
  return priorAgentFetch(path, options);
};
"""
        )
        flow = r"""
(async () => {
  const el = id => document.getElementById(id);
  const wait = async fn => {
    for (let i = 0; i < 120; i++) { if (fn()) return; await new Promise(r => setTimeout(r, 40)); }
    throw new Error("timeout events=" + agentEvents.join(",") + " banner=" + el("prices-run-banner")?.textContent);
  };
  try {
    await wait(() => !el("secret-card-price-agent").hidden && !el("prices-agent-line").hidden);
    if (!el("secret-card-price-agent").textContent.includes("Kiểm tra giá model")) throw new Error("setting row");
    if (!el("prices-agent-line").textContent.includes("claude-sonnet-5-5")) throw new Error("agent line");
    el("prices-check").click();
    await wait(() => agentEvents.includes("sync") && el("prices-table").textContent.includes("Agent tự cập nhật"));
    if (!el("prices-missing").hidden) throw new Error("missing not cleared");
    if (document.documentElement.scrollWidth > innerWidth) throw new Error("overflow " + document.documentElement.scrollWidth + "/" + innerWidth);
    if (agentErrors.length) throw new Error(agentErrors.join("; "));
    document.title = "AGENT_PRICE_UI_PASS";
  } catch (e) { document.title = "AGENT_PRICE_UI_FAIL " + e.message + " " + agentErrors.join(); }
})();
"""
        for width in (375, 1366):
            with self.subTest(width=width):
                self.assertEqual(ui.AdminStaticTests().headless_title(width, setup, flow, "secrets/models"), "AGENT_PRICE_UI_PASS")
