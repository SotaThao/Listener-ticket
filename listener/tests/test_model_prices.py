"""Offline contracts for the price reader, Owner audit and the cost page."""
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tg_triage import admin, model_prices as feed, price_admin, price_settings as prices, pricing_catalog as rates
from tg_triage import secret_ipc, secretd
from tests import test_admin_service as service
from tests.test_secrets_store import SecretFixture

ACTOR = "admin-ui.abc123abc123"
NOW = datetime(2026, 12, 1, tzinfo=prices.VN).timestamp()


def rate(**kw):
    return {**dict(action="price", model="gpt-6.2-sol", prices=[2, .1, 10], platform="openai",
                   source="", start=None, fill=False, confirmed=False, proposal=None), **kw}


def turn(**kw):
    return {**dict(model="gpt-6.2-sol", provider="app_server", ts=NOW, tokens_in=1000000, tokens_out=0,
                   cache_hit_tokens=0, reasoning_tokens=0, model_calls=1), **kw}


def apply(settings, change, now=NOW):
    return settings.apply(dict(at=now, actor=ACTOR, change=change))


def cost(settings, **kw):
    return prices.estimate(turn(**kw), settings.catalog())["cost_usd"]


def plan(**kw):
    return {**{"action": "plan", "name": "Codex Team", "price": 30, "accounts": 2,
               "from": "2026-12", "to": None, "connection": "codex", "id": None}, **kw}


def feed_data():
    return {"checked": NOW, "sources": {
        "LiteLLM": {"gemini-3.8-flash": ["google", .75, .075, 3.75], "deepseek-flash": ["deepseek", .3, .006, 1.2],
                    "gemini-4-neon": ["google", 3, .15, 15], "unused": ["openai", 4, .5, 25]},
        "models.dev": {"gemini-3.8-flash": ["google", 1.5, .15, 7.5], "deepseek-flash": ["deepseek", .15, .003, .6],
                       "gemini-4-neon": ["google", 3, .15, 15]}}}


class PriceTests(unittest.TestCase):
    def test_midnight_vietnam_backdate_and_withdrawal(self):
        settings = prices.Settings()
        model = "gpt-6.1-sol"
        before = settings.catalog()
        apply(settings, rate(model=model, prices=[4, .1, 10], start="2026-12-01"), NOW + 100)
        rows = [turn(model=model, ts=NOW + dt) for dt in (-1, 0, 1)]
        self.assertEqual(prices.impact(rows, model, before, settings.catalog()), {"count": 2, "delta": 4})
        self.assertEqual([prices.estimate(row, settings.catalog())["cost_usd"] for row in rows], [2, 4, 4])
        version = settings.revision
        apply(settings, rate(model=model, prices=[7, .1, 10]), NOW + 10)
        apply(settings, dict(action="withdraw", model=model, id=version))
        self.assertEqual(cost(settings, model=model, ts=NOW), 2)
        self.assertEqual(cost(settings, model=model, ts=NOW + 10), 7)
        self.assertIn("withdrawn", settings.history[model][0])

    def test_first_price_only_fills_gaps_and_backfill_cannot_be_repeated(self):
        s = prices.Settings()
        self.assertIsNone(cost(s, ts=NOW - 1))
        apply(s, rate(fill=True))
        self.assertEqual(cost(s, ts=NOW - 1), 2)
        apply(s, rate(prices=[4, .2, 12]), NOW + 1)
        self.assertEqual(cost(s, ts=NOW - 100), 2)
        self.assertEqual(cost(s, ts=NOW + 1), 4)
        with self.assertRaises(ValueError):
            apply(s, rate(fill=True))
        with self.assertRaises(ValueError):
            apply(s, rate(model="gpt-6.1-sol", fill=True))
        no_fill = prices.Settings()
        apply(no_fill, rate())
        self.assertIsNone(cost(no_fill, ts=NOW - 1))

    def test_future_start_fills_only_previous_gaps_and_same_time_is_ordered(self):
        s = prices.Settings()
        apply(s, rate(fill=True, start="2026-12-02"))
        tomorrow = NOW + 86400
        self.assertEqual(cost(s, ts=NOW - 1), 2)
        self.assertIsNone(cost(s, ts=tomorrow - 1))
        self.assertEqual(cost(s, ts=tomorrow), 2)
        apply(s, rate(prices=[3, .1, 10], start="2026-12-02"))
        self.assertEqual(cost(s, ts=tomorrow), 3)
        apply(s, dict(action="withdraw", model="gpt-6.2-sol", id=s.revision))
        self.assertEqual(cost(s, ts=tomorrow), 2)
        self.assertEqual(cost(s, ts=NOW - 1), 2)

    def test_rules_survive_new_rates_and_local_stays_local(self):
        s = prices.Settings()
        apply(s, rate(model="deepseek-flash", platform="deepseek", prices=[.4, .01, 2]))
        self.assertEqual(cost(s, model="deepseek-flash", ts=NOW + 3600 * 9), .4)
        self.assertEqual(cost(s, model="deepseek-flash", ts=NOW), .2)
        apply(s, rate(model="gemini-4-neon", platform="google"))
        self.assertEqual(cost(s, model="antigravity:gemini-4-neon", tokens_in=0, reasoning_tokens=1000000), 10)
        self.assertEqual(cost(s, provider="ollama"), 0)
        self.assertIsNone(cost(s, model="openrouter:qwen/qwen3-coder", provider="openrouter"))

    def test_validation(self):
        for change in [rate(prices=[n, 0, 0]) for n in (True, -1, float("nan"), float("inf"), 100001, "2", None)] + [
            rate(model=n) for n in ("", "a" * 129, "../x", "a b", "<img>", "a\n", "/absolute")] + [
            rate(source=n) for n in ("http://example.org", "javascript:alert()", "https://", "https://a@b",
                                     "https://x\\ok", "https://a b", "https://a:99999")] + [
            rate(platform="a b"), rate(start="2026-11-31"), rate(prices=[1, 2, 3]), rate(prices=[1, 2]),
            rate(fill=1), rate(extra=True), plan(accounts=True), plan(accounts=0), plan(price=-1), plan(name=""),
            plan(to="2026-11"), plan(connection="<x>"), plan(to="2027-13")]:
            with self.subTest(change=change), self.assertRaises((ValueError, TypeError)):
                apply(prices.Settings(), change)
        s = prices.Settings()
        apply(s, rate(prices=[1, 2, 3], confirmed=True, source="https://example.org/path?q=1"))
        for value in (.19, 5.01):
            with self.assertRaises(ValueError):
                apply(s, rate(prices=[value, .19, 3]))
        apply(s, rate(prices=[6, .1, 3], confirmed=True))

    def test_exact_match(self):
        for suffix in ("-cyber", "-law", "-healthcare", "-pro", ":batch", "-2026-12-01", "-high-pro"):
            self.assertIsNone(cost(prices.Settings(), model="gpt-6.1-sol" + suffix))
        for prefix in ("cx/", "openai/", "openai:", ""):
            self.assertEqual(cost(prices.Settings(), model=prefix + "gpt-6.1-sol"), 2)
        for effort in ("low", "medium", "high", "xhigh"):  # names of the router, priced before this change too
            self.assertEqual(cost(prices.Settings(), model="cx/gpt-6.1-sol-" + effort), 2)
        self.assertIsNone(cost(prices.Settings(), model="azure/gpt-6.1-sol"))

    def test_disagreement_ignore_partial_and_renewal(self):
        data = feed_data()
        s = prices.Settings()
        name = "gemini-3.8-flash"

        def check(model):
            return prices.proposal(s, s.catalog(), model, data, NOW)

        self.assertIsNone(check("deepseek-flash"))
        self.assertIsNone(check("absent"))
        self.assertTrue(check("gemini-4-neon")["agree"])
        self.assertFalse(check(name)["agree"])
        apply(s, dict(action="ignore", model=name, proposal=check(name)["signature"]))
        self.assertIsNone(check(name))
        data["sources"]["models.dev"] = None
        self.assertIsNone(check(name))
        data["sources"]["LiteLLM"][name][1] = 4
        self.assertIsNotNone(check(name))

    def test_deepseek_change_compares_peak_to_peak(self):
        data, s = feed_data(), prices.Settings()
        name = "deepseek-flash"
        data["sources"]["LiteLLM"][name] = ["deepseek", .4, .02, 2]
        data["sources"]["models.dev"][name] = ["deepseek", .2, .01, 1]
        check = prices.proposal(s, s.catalog(), name, data, NOW)
        self.assertTrue(check["agree"])
        first, second = check["choices"]
        self.assertTrue(second["off_peak"])
        self.assertEqual(first["prices"], second["peak_prices"])
        self.assertEqual(second["prices"], [.2, .01, 1])
        data["sources"]["LiteLLM"] = None
        check = prices.proposal(s, s.catalog(), name, data, NOW)
        self.assertFalse(check["choices"][0]["off_peak"])  # no evidence this is a discounted price

    def test_selected_routes_preserve_variants(self):
        handler = Mock()
        handler._call_secret_helper.return_value = {"choices": [
            {"model": "gemini-helium:batch"}, {"model": "a:b:batch", "connection": "vendor"},
            {"model": "antigravity:gemini-4-neon", "connection": "vendor"}, {"model": "cx/gpt-6.2-sol"}]}
        with patch.object(admin, "_models_enabled", return_value=False):
            self.assertEqual(price_admin.selected_models(handler), {
                "gemini-helium:batch", "b:batch", "gemini-4-neon", "gpt-6.2-sol"})

    def test_only_active_or_selected_names(self):
        s = prices.Settings()
        result = prices.summarize(s, [turn(model="gemini-4-neon")], {"gemini-3.8-flash", "chosen"},
                                  "2026-12", NOW, feed_data())
        self.assertEqual(result["missing"], {"chosen": 0, "gemini-4-neon": 1})
        self.assertEqual([r["model"] for r in result["proposals"]], ["gemini-3.8-flash", "gemini-4-neon"])

    def test_plan_month_and_billing(self):
        s = prices.Settings()
        apply(s, rate(fill=True))
        apply(s, plan(to="2026-12"))
        with self.assertRaises(ValueError):
            apply(s, plan())
        jan = datetime(2027, 1, 1, tzinfo=prices.VN).timestamp()
        turns = [turn(ts=ts) for ts in (NOW - 1, NOW, jan - 1, jan)] + [turn(auth="key")]

        def totals(period):
            return prices.summarize(s, turns, set(), period, NOW, feed_data())["totals"]

        self.assertEqual(totals("2026-11"), [])
        self.assertEqual(totals("2027-01"), [])
        row, = totals("2026-12")
        self.assertEqual((row["equivalent"], row["total"], row["difference"], row["ratio"]), (4, 60, -56, 4/60))
        apply(s, plan(id=row["id"], price=0))
        self.assertIsNone(totals("2026-12")[0]["ratio"])
        apply(s, dict(action="remove_plan", id=row["id"]))
        self.assertEqual(totals("2026-12"), [])
        for provider, auth, expected in (("antigravity", None, "oauth_equivalent"), ("claude", "login", "oauth_equivalent"),
                                        ("claude", "key", "api"), ("claude", None, "unclassified"),
                                        ("antigravity", "key", "api"), ("custom", "login", "oauth_equivalent")):
            self.assertEqual(prices.estimate(turn(provider=provider, auth=auth), s.catalog())["billing_mode"], expected)


    def test_plan_never_counts_a_key_or_treats_unknown_as_free(self):
        s = prices.Settings()
        apply(s, plan(connection="claude"))
        turns = [turn(provider="claude", auth=method) for method in (None, "key", "login")]
        result = prices.summarize(s, turns, set(), "2026-12", NOW, feed_data())["totals"][0]
        self.assertEqual((result["missing"], result["unknown"], result["turns"]), (1, 1, 0))
        self.assertIsNone(result["equivalent"])
        self.assertIsNone(result["difference"])
        self.assertIsNone(result["ratio"])


class ReaderTests(unittest.TestCase):
    def test_direct_lists_only_and_conversion(self):
        item = dict(litellm_provider="gemini", input_cost_per_token=7.5e-7,
                    cache_read_input_token_cost=7.5e-8, output_cost_per_token=3.75e-6)
        a = {"gemini/gemini-3.8-flash": item, "azure/name": item, "other": dict(item, litellm_provider="vertex_ai")}
        b = {"google": {"models": {"gemini-3.8-flash": {"cost": {"input": 1.5, "cache_read": .15, "output": 7.5}}}}}
        get = Mock(side_effect=[prices.encode(a), prices.encode(b)])
        data = feed.collect(get)
        self.assertEqual([c.args[0] for c in get.call_args_list], list(feed.SOURCES.values()))
        self.assertEqual(feed.validate(prices.encode(data)), data)
        self.assertEqual(data["sources"]["LiteLLM"], {"gemini-3.8-flash": ["google", .75, .075, 3.75]})
        self.assertEqual(data["sources"]["models.dev"]["gemini-3.8-flash"], ["google", 1.5, .15, 7.5])

    def test_partial_result_and_cooldown(self):
        data = feed.collect(Mock(side_effect=[TimeoutError(), b'{"google":{"models":{"g":{"cost":{"input":1,"output":2}}}}}']))
        self.assertIsNone(data["sources"]["LiteLLM"])
        self.assertEqual(data["sources"]["models.dev"], {"g": ["google", 1, None, 2]})
        with tempfile.TemporaryDirectory() as folder, patch.object(feed, "ASKED", Path(folder) / "ask"):
            feed.ask()
            self.assertEqual(feed.ASKED.read_bytes(), b"1")
            stamp = feed.ASKED.stat().st_mtime_ns
            feed.ask()
            self.assertEqual(feed.ASKED.stat().st_mtime_ns, stamp)

    def test_damaged_file_network_failure_and_limits(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(feed, "FILE", Path(folder) / "prices"):
            self.assertIsNone(feed.read()["checked"])
            for raw in (b"{", b"[]", b"[" * 5000, b'{"a":1,"a":2}', b'{"a":NaN}', b" " * (feed.MAX_FILE + 1)):
                feed.FILE.write_bytes(raw)
                self.assertIsNone(feed.read()["checked"])
            for hostile in (["unknown", 1, 1, 1], ["google", True, 1, 1], ["google", 1, -1, 1], ["google", 1]):
                data = feed_data()
                data["sources"]["LiteLLM"]["bad"] = hostile
                feed.FILE.write_bytes(prices.encode(data))
                self.assertIsNone(feed.read()["checked"])
            feed.FILE.unlink()
            feed.FILE.symlink_to(Path(folder) / "missing")
            self.assertIsNone(feed.read()["checked"])
            data = feed.collect(Mock(side_effect=[OSError(), b" " * (feed.MAX_SOURCE + 1)]))
            self.assertEqual(data["sources"], dict.fromkeys(feed.SOURCES))
            with patch.object(feed, "collect", return_value=data):
                feed.main()
            self.assertEqual(feed.read(), data)
            self.assertFalse(feed.FILE.is_symlink())
            self.assertEqual(os.stat(feed.FILE).st_mode & 0o777, 0o644)


class UnitTests(unittest.TestCase):
    def test_sources_see_a_named_client(self):
        opener = Mock()
        opener.open.side_effect = OSError()
        with patch.object(feed, "build_opener", return_value=opener), self.assertRaises(OSError):
            feed.fetch(feed.SOURCES["models.dev"])
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, feed.SOURCES["models.dev"])
        self.assertEqual(request.header_items(), [("User-agent", "model-price-reader/1.0")])

    def test_daily_service_and_owner_trigger_are_isolated(self):
        units = Path(__file__).resolve().parents[2] / "systemd"
        service = (units / "tg-model-prices.service").read_text()
        for text in ("User=tglistener\nGroup=tglistener", "SupplementaryGroups=codexapp",
                     "RuntimeDirectoryMode=0755", "ProtectSystem=strict", "NoNewPrivileges=yes",
                     "ProtectHome=yes", "RuntimeDirectory=tg-model-prices",
                     "ExecStart=/opt/agentfleet/gd2/node /opt/agentfleet/gd2/microbig/price-check.mjs",
                     "InaccessiblePaths=-/var/lib/microbig-delivery -/run/tg-triage-secretd -/var/lib/tg-triage-secretd -/var/lib/tg-triage-codex -/var/lib/agentfleet/tg/gateway.session"):
            self.assertIn(text, service)
        for text in ("DynamicUser=yes", "EnvironmentFile=", "LoadCredential=", "-m tg_triage.model_prices"):
            self.assertNotIn(text, service)
        self.assertIn("PathChanged=" + str(feed.ASKED), (units / "tg-model-prices.path").read_text())
        self.assertIn("IPAddressDeny=any", (units / "tg-triage-admin.service").read_text())


class OwnerTests(SecretFixture):
    def setUp(self):
        super().setUp()
        self.now = NOW
        self.daemon = secretd.SecretDaemon(self.store, secretd.Jobs(self.root, clock=lambda: self.now), None, None)

    def test_audit_cas_damaged_journal_and_quota(self):
        args = dict(change=rate(), revision=prices.EMPTY, actor=ACTOR)
        for i in range(10):
            result = self.daemon.handle("price_change", args)
            with self.assertRaises(secret_ipc.RemoteError) as exc:
                self.daemon.handle("price_change", args)
            self.assertEqual(exc.exception.code, "settings_changed")
            args["revision"] = result["revision"]
        with self.assertRaises(secret_ipc.RemoteError) as exc:
            self.daemon.handle("price_change", args)
        self.assertEqual(exc.exception.code, "rate_limited")
        self.assertEqual(len(self.daemon.handle("prices", {})["events"]), 10)
        history = admin._public_history(self.daemon.handle("history", {})["entries"])
        self.assertEqual(len(history), 10)
        self.assertEqual((history[0]["name"], history[0]["action"], history[0]["actor"]), ("model-prices", "price", ACTOR))
        self.assertNotIn("change", history[0])
        with self.daemon.jobs.connect() as db:
            db.execute("UPDATE price_audit SET event=x'00' WHERE seq=1")
        with self.assertRaises(secret_ipc.RemoteError):
            self.daemon.handle("prices", {})

    def test_admin_owner_password_origin_revision_and_one_load(self):
        page = service.AdminServiceTests()
        page.setUp()
        self.addCleanup(page.doCleanups)
        self.enterContext(patch.object(admin, "GD2_USAGE_PATH", self.root / "empty"))
        self.enterContext(patch.object(feed, "FILE", self.root / "absent"))
        self.enterContext(patch.object(feed, "ASKED", self.root / "absent" / "asked"))
        page.now = NOW
        page.add_run(provider="codex", model="gpt-6.2-sol", tokens_in=1000000, created_at=NOW - 100)
        page.server.secret_client = Mock(side_effect=lambda op, args: {"choices": []} if op == "price_models" else self.daemon.handle(op, args))
        cookie = page.cookie()

        def get(path):
            status, _, raw = page.request(path, cookie=cookie)
            self.assertEqual(status, 200, raw)
            return json.loads(raw)

        data = get("/api/prices")
        self.assertEqual(data["missing"], {"gpt-6.2-sol": 1})
        self.assertIsNone(data["checked"])
        headers = {"Origin": "http://127.0.0.1:" + str(page.server.server_port), "X-CSRF-Token": data["csrf_token"]}
        body = dict(change=rate(fill=True), revision=data["revision"])

        def send(path="", payload=body, hdr=headers):
            status, _, raw = page.request("/api/prices" + path, method="POST", cookie=cookie, body=payload, headers=hdr)
            return status, json.loads(raw)

        with patch.object(page.server.sessions, "price_owner", return_value=False):
            self.assertEqual(page.request("/api/prices", cookie=cookie)[0], 403)
            self.assertFalse(get("/api/costs")["can_manage_prices"])
            for path in ("/check", "/preview", ""):
                self.assertEqual(send(path)[0], 403)
        self.assertEqual(send("/check", {})[0], 503)
        status, preview = send("/preview")
        self.assertEqual((status, preview["count"], preview["delta"]), (200, 1, 2))
        body["preview"] = preview["preview"]
        self.assertEqual(send()[0], 400)
        body["confirm_password"] = "wrong"
        self.assertEqual(send()[0], 401)
        body["confirm_password"] = service.PASSWORD
        for hdr in ({"Origin": headers["Origin"]}, {"X-CSRF-Token": data["csrf_token"]},
                    dict(headers, Origin="http://different.invalid")):
            self.assertEqual(send(hdr=hdr)[0], 403)
        changed = dict(body, change=rate(fill=True, prices=[3, .1, 10]))
        self.assertEqual(send(payload=changed)[0], 409)
        self.assertFalse(self.daemon.handle("prices", {})["events"])
        self.assertEqual(send()[0], 200)
        self.assertEqual(send()[0], 409)
        page.server.secret_client.reset_mock()
        self.assertEqual(get("/api/costs")["summary"]["total_cost_usd"], 2)
        self.assertEqual(sum(c.args[0] == "prices" for c in page.server.secret_client.call_args_list), 1)
        saved = get("/api/prices")
        self.assertFalse(saved["missing"])
        self.assertEqual(get("/api/secrets/history")["entries"][0]["action_label"], "Lưu giá model")
        with self.daemon.jobs.connect() as db:
            db.execute("UPDATE price_audit SET event=x'00'")
        self.assertFalse(get("/api/prices")["writable"])
        self.assertIsNone(get("/api/costs")["summary"]["total_cost_usd"])

    def test_agent_price_auto_fills_missing_and_proposes_existing_changes(self):
        from tg_triage import microbig_models
        page = service.AdminServiceTests()
        page.setUp()
        self.addCleanup(page.doCleanups)
        reports_dir = self.root / "reports"
        (reports_dir / "decisions").mkdir(parents=True)
        feed_file = self.root / "prices.json"
        asked_file = self.root / "prices-asked"
        self.enterContext(patch.object(admin, "_REPORTS", reports_dir))
        self.enterContext(patch.object(admin, "_models_enabled", return_value=True))
        self.enterContext(patch.object(admin, "GD2_USAGE_PATH", self.root / "empty"))
        self.enterContext(patch.object(feed, "FILE", feed_file))
        self.enterContext(patch.object(feed, "ASKED", asked_file))
        catalog_opts = {"gpt-6.3-astra": ["low", "medium", "high"], "claude:claude-sonnet-5-5": ["medium", "high"]}
        self.enterContext(patch.object(microbig_models, "catalog", return_value=(catalog_opts, "a" * 64)))
        self.enterContext(patch.object(microbig_models, "catalog_meta", return_value={}))
        page.now = NOW
        page.add_run(provider="claude", model="claude-sonnet-5-5", tokens_in=1000000, created_at=NOW - 100)
        page.add_run(provider="codex", model="gpt-6.1-sol", tokens_in=1000000, created_at=NOW - 90)
        page.server.secret_client = Mock(side_effect=lambda op, args: {"choices": []} if op == "price_models" else self.daemon.handle(op, args))
        cookie = page.cookie()

        def get(path):
            status, _, raw = page.request(path, cookie=cookie)
            self.assertEqual(status, 200, raw)
            return json.loads(raw)

        # 1. Configure dedicated Price-Check Agent via /api/prices/agent
        agent_view = get("/api/prices/agent")
        self.assertTrue(agent_view["configured"])
        headers = {"Origin": "http://127.0.0.1:" + str(page.server.server_port), "X-CSRF-Token": agent_view["csrf_token"]}
        status, _, raw = page.request("/api/prices/agent", method="POST", cookie=cookie, headers=headers, body={
            "action": "save", "revision": agent_view["revision"], "catalog": agent_view["catalog"],
            "selected": {"primary": {"model": "claude:claude-sonnet-5-5", "effort": "medium"},
                         "fallback": {"model": "gpt-6.3-astra", "effort": "medium"}},
            "confirm_password": service.PASSWORD,
        })
        self.assertEqual(status, 200, raw)
        saved_agent = get("/api/prices/agent")
        self.assertEqual(saved_agent["selected"]["primary"]["model"], "claude:claude-sonnet-5-5")

        # 2. Trigger on-demand Agent price check
        status, _, raw = page.request("/api/prices/check", method="POST", cookie=cookie, headers=headers, body={})
        self.assertEqual(status, 202, raw)
        check_resp = json.loads(raw)
        req_payload = json.loads(asked_file.read_text(encoding="utf-8"))
        self.assertEqual(req_payload["id"], check_resp["id"])
        requested_names = {item["model"] for item in req_payload["models"]}
        self.assertIn("claude-sonnet-5-5", requested_names)
        self.assertIn("gpt-6.1-sol", requested_names)

        # 3. Simulate completed v2 Agent output: one missing model + one existing model with changed price
        agent_output = {
            "version": 2, "id": check_resp["id"], "status": "done",
            "started_at": int(NOW), "checked": int(NOW),
            "agent": {"model": "claude:claude-sonnet-5-5", "effort": "medium", "provider": "claude",
                      "label": "Claude · claude-sonnet-5-5 · medium"},
            "requested": sorted(requested_names), "sources": {},
            "results": {
                "claude-sonnet-5-5": {"platform": "anthropic", "prices": [3.0, 0.3, 15.0], "source": "https://www.anthropic.com/pricing"},
                "gpt-6.1-sol": {"platform": "openai", "prices": [1.5, 0.15, 7.5], "source": "https://openai.com/api/pricing/"},
            },
            "not_found": [], "error": None,
        }
        feed_file.write_text(json.dumps(agent_output), encoding="utf-8")

        # 4. Sync check: missing model auto-updated, existing model stays as proposal
        status, _, raw = page.request("/api/prices/sync-check", method="POST", cookie=cookie, headers=headers, body={})
        self.assertEqual(status, 200, raw)
        sync_resp = json.loads(raw)
        self.assertEqual(sync_resp["applied"], ["claude-sonnet-5-5"])
        self.assertIn("gpt-6.1-sol", sync_resp["skipped"])

        after = get("/api/prices")
        self.assertNotIn("claude-sonnet-5-5", after["missing"])
        sonnet_row = next(r for r in after["table"] if r["model"] == "claude-sonnet-5-5")
        self.assertEqual(sonnet_row["prices"], [3.0, 0.3, 15.0])
        self.assertEqual(sonnet_row["current"]["origin"], "agent")
        self.assertEqual([p["model"] for p in after["proposals"]], ["gpt-6.1-sol"])
        self.assertEqual(after["proposals"][0]["choices"][0]["prices"], [1.5, 0.15, 7.5])

        # 5. Security invariant: agent_price MUST NEVER overwrite an already-priced model
        with self.assertRaises(ValueError):
            apply(prices.Settings(), {
                "action": "agent_price", "model": "gpt-6.1-sol", "platform": "openai",
                "prices": [1.5, 0.15, 7.5], "source": "https://openai.com/api/pricing/",
                "agent": "Claude", "check_id": check_resp["id"],
            })
