"""Exercise the offline draft against the matching three ordinary generator outputs."""
import argparse
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from tg_triage.code_catalog import CatalogError, load_document


def verify(directory):
    def read(name):
        return json.loads((directory / name).read_bytes())

    def require(condition, label):
        if not condition:
            raise ValueError(label)

    draft = read("draft.json")
    require(draft["kind"] == "nexora-webapp-review/v1" and draft["approved"] is False, "bad envelope")
    try:
        load_document(draft, source="test")
    except CatalogError:
        pass
    else:
        raise ValueError("draft accepted as a normal catalog")
    candidate = draft["catalog"]
    ordinary = read("review-only.json")
    catalog = load_document(candidate, source="offline-test")
    default = load_document(ordinary, source="offline-test")

    # The ordinary merge may permute ties. The Listener expands all links, in sorted order.
    old_app = copy.deepcopy(ordinary["fe"]["app"])
    new_app = copy.deepcopy(candidate["fe"]["app"])
    for side in (old_app, new_app):
        for module in side["modules"]:
            module["be_modules"].sort(key=lambda row: (-row["endpoints"], row["be"]))
    require(new_app == old_app, "App content changed")
    for module in new_app["modules"]:
        selection = {"fe_app": [module["id"]]}
        require(catalog.expand_links(selection) == default.expand_links(selection), "App scope changed")
    old_web = {m["id"] for m in ordinary["fe"]["webapp"]["modules"]}
    web = {m["id"]: m for m in candidate["fe"]["webapp"]["modules"]}
    added = web.keys() - old_web
    require(len(added) == 19 and len(web) == 95 and old_web <= web.keys(), "unexpected Webapp changes")
    require("community-spin" in added, "missing separate Community Spin")
    spin, pos = "community-spin", "pos-spin-wheel"
    roles = {"merchant": "dashboard", "staff": "staff", "customer": "rewards"}
    routes_by_role = {a: f"/{p}/community?tab=spin" for a, p in roles.items()}
    row = web[spin]
    require(sorted(row["actors"]) == sorted(roles), "wrong Community Spin audience")
    require(sorted(row["routes"]) == sorted(routes_by_role.values()), "unexpected Spin routes")
    endpoints = ["GET /api/v1/community/spin" + suffix for suffix in ("", "/history", "/prizes")]
    require(sorted(row["api_endpoints"]) == endpoints, "expected only the three Spin GET hints")
    require(row["be_modules"] == [{"be": spin, "endpoints": 3}], "wrong Spin backend")
    require(catalog.expand_links({"fe_webapp": [spin]})["be"] == (spin,), "Spin crossed domains")

    def resolve_spin(actor, route, actions=(), omit=None):
        return catalog.resolve_webapp(candidate_ids=[key for key in web if key != omit],
                                      actor=actor, route=route, action_ids=list(actions))

    for allowed, route in routes_by_role.items():
        hints = catalog.prefilter("Webapp " + route, platform="webapp")["fe_webapp"]
        require(hints and hints[0]["id"] == spin, ("missing route priority", route))
        for actor in (*roles, "public", "admin", None):
            for actions in ((), (spin,)):
                result = resolve_spin(actor, route, actions)
                # The customer link hold occurs later, when inspecting the GĐ1 result.
                require(result.module_id == (spin if actor == allowed else None), (actor, route, result))
        for actions, omit in (((pos,), None), ((spin, pos), None), ((spin,), spin), ((), spin)):
            require(resolve_spin(allowed, route, actions, omit).module_id is None, ("conflict", allowed))
        base = route.partition("?")[0]
        for bad in (base, base + "?tab=", base + "?tab=connect", base + "?tab=Spin",
                    base + "?tab=%73pin", route + "&tab=spin", route + "#fragment",
                    base + "?section=spin", route + "&x=1", "https://example.invalid" + route):
            for actions in ((), (spin,)):
                require(resolve_spin(allowed, bad, actions).module_id != spin, ("wrong screen", bad))
    for actor, route in (("merchant", "/dashboard/pos/lucky-rewards"), ("public", "/spin/demo")):
        for actions in ((), (pos,)):
            require(resolve_spin(actor, route, actions).module_id == pos, ("POS regression", route))
        require(resolve_spin(actor, route, (spin,)).module_id is None, ("Spin shadowed POS", actor))

    reviewed_roots = {
        "src/components/community/story": {"community-feed"},
        "src/data/hooks/useReelComposerFeeds.ts": {"community-feed"},
        "src/hooks/useInView.ts": {"community-live"},
        "src/calls/broadcasterScreenState.ts": {"community-live", "merchant-ai-assistant"},
    }
    for path, expected in reviewed_roots.items():
        owners = {key for key, module in web.items() if path in module["fe_paths"]}
        require(owners == expected and path not in candidate["fe"]["webapp"]["shared_paths"],
                ("reviewed source path", path, owners))
    be = {m["id"]: m for m in candidate["be"]["modules"]}
    additions = set(read("be-review.json")["review_ids"])
    require(len(additions) == 13 and additions == be.keys() - {m["id"] for m in ordinary["be"]["modules"]},
            "unexpected backend changes")
    require(spin in additions and be[spin]["fe_modules"]["webapp"] == [spin], "Spin backend crossed over")
    require(be[spin]["controllers"] == ["backend/src/Web/Controllers/PlatformSpinController.cs"],
            "wrong Spin controller")
    require(sorted(be[spin]["api_routes"]) == [ep[4:] for ep in endpoints], "broad Spin routes")
    require(not any("/Admin" in p for p in be[spin]["be_paths"]), "unexpected Spin admin source")
    print("Community Spin passed for 3 roles, selector conflicts, POS controls and 3 GET links.")
    require({k for k, r in be.items() if r.get("webapp_search_only")} == additions,
            "unexpected Webapp search restriction")
    for text in ("spin", "vòng quay"):
        for target, results in catalog.prefilter(text, platform="webapp").items():
            scores = {item["id"]: item["score"] for item in results}
            require(spin in scores and scores[spin] == scores.get(pos), ("ambiguous report", target, text))
    for text in ("vòng quay cộng đồng", "community spin", "platform spin"):
        require(catalog.prefilter(text, platform="webapp")["fe_webapp"][0]["id"] == spin,
                ("missing Community keyword", text))
    for key in additions:
        require("webapp_search_only" not in catalog._get_module("be", key), "search marker exposed")
        text = be[key]["name_en"]
        require(catalog.prefilter(text, platform="app") == default.prefilter(text, platform="app"),
                ("Webapp hint in App search", key))
        require(not be[key]["fe_modules"]["app"], "Webapp backend leaked into App")
        require(be[key]["fe_modules"]["webapp"], "orphan backend")
        require(all("/Admin" not in path for path in be[key]["controllers"]), "admin controller")
    for key in added:
        require(web[key]["platforms"] == ["webapp"] and "*" not in "".join(web[key]["routes"]), key)
        require(web[key]["be_modules"], "missing association")
    for key, expected in [
        ("homepage-public", "public-homepage"), ("public-website", "public-website"),
        ("public-deal-site", "public-deals"), ("restaurant-guest", "public-restaurant"),
        ("pos-gift-card", "pos-gift-card-sales"),
    ]:
        require(catalog.expand_links({"fe_webapp": [key]})["be"] == (expected,), "unexpected backend " + key)
    routes = [
        ("/dashboard/pos/kitchen", "merchant", "pos-kitchen"),
        ("/dashboard/restaurant/kitchen", "merchant", "restaurant-owner-stations"),
        ("/staff/salons/demo/restaurant/kitchen", "staff", "restaurant-staff-stations"),
        ("/r/demo/menu", "public", "restaurant-guest"),
        ("/apps", "staff", "member-apps"),
        ("/rewards/apps", "customer", "customer-apps"),
        ("/messages?section=contacts", "merchant", "member-messages"),
        ("/rewards/messages?section=privacy", "customer", "customer-messages"),
        ("/dashboard/pos/settings/website", "merchant", "pos-website"),
        ("/w/demo", "public", "public-website"),
        ("/deal-site/offers/item", "public", "public-deal-site"),
        ("/deal-site/offers/item/slug", "public", "public-deal-site"),
        ("/dashboard/pos/cameras", "merchant", "pos-cameras"),
        ("/staff/salons/demo/cameras", "staff", "staff-cameras"),
        ("/deal/item", "public", "public-deal-site"),
        ("/deal/item/slug", "public", "public-deal-site"),
    ]
    desk = "/staff/salons/demo/front-desk"
    for tab, key in (
        ("booking", "pos-booking"), ("report", "pos-reports"), ("customer", "pos-customers"),
        ("turnboard", "pos-turn-board"), ("staff", "pos-turn-board"),
        ("orderlist", "pos-tickets-checkout"), ("estimate", "pos-tickets-checkout"),
        ("completed", "pos-tickets-checkout"), ("checkoutcustomer", "pos-tickets-checkout"),
    ):
        routes.append((desk + "?tab=" + tab, "staff", key))
    roles = ("merchant", "staff", "public", "customer", "admin")
    for route, actor, expected in routes:
        candidates = [r["id"] for r in catalog.prefilter("Webapp " + route, platform="webapp")["fe_webapp"]]
        require(actor in web[expected]["actors"] and expected in candidates, ("missing actor or hint", route))
        if route.startswith((desk, "/deal/")):
            require(candidates[0] == expected, ("top hint", route))
        for role in roles:
            found = catalog.resolve_webapp(candidate_ids=candidates, actor=role, route=route)
            if route.startswith((desk, "/deal/")):
                want = expected if role == actor else None
            else:
                want = expected if role in web[expected]["actors"] else None
            if role == "staff" and route in {
                    desk + "?tab=" + name for name in ("estimate", "orderlist", "checkoutcustomer", "completed")}:
                require(found.module_id is None and found.reason == "ambiguous", ("embedded", route))
                found = catalog.resolve_webapp(candidate_ids=candidates, actor=role, route=route,
                                                action_ids=[expected])
            require(found.module_id == want, (route, role, found))
    expected_embedded = {
        "reviews": ("public", "oneqr-public-page", "/o/:businessSlug",
                    "src/components/public/reviews/BusinessReviewsPanel.tsx"),
        "pos-services-catalog": ("staff", "pos-tickets-checkout",
                                 "/staff/salons/:businessId/front-desk?tab=estimate",
                                 "src/components/dashboard/views/pos/PosServiceCatalogPanel.tsx"),
        "merchant-ai-assistant": ("merchant", "dashboard-shell", "/dashboard",
                                  "src/components/ai-assistant/AiAssistantLauncher.tsx"),
    }
    require({k for k, row in web.items() if "embedded" in row} == set(expected_embedded) | {
                "pos-gift-card", "pos-card-payments-refunds", "pos-loyalty"},
            "unexpected embedded modules")
    for child, (role, host, pattern, source) in expected_embedded.items():
        want = dict(actor=role, host=host, route=pattern, source=source)
        require(web[child]["embedded"] == [want], ("embedded scope changed", child))
        route = pattern.replace(":businessSlug", "demo").replace(":businessId", "demo")
        opts = dict(candidate_ids=[child], actor=role, route=route, action_ids=[child], cited_paths=[source])
        require(catalog.resolve_webapp(**opts).module_id == child, ("missing embedded", child))
        for invalid in (dict(cited_paths=[]), dict(action_ids=[]), dict(candidate_ids=[host]),
                        dict(action_ids=[host]), dict(action_ids=[host, child])):
            require(catalog.resolve_webapp(**(opts | invalid)).module_id is None, ("embedded leakage", child))
    print("3 embedded bindings and 15 negative controls passed.")
    base = "src/components/dashboard/views/pos/"
    ticket = "pos-tickets-checkout"
    for child, tabs, component, parent, phrase in (
        ("pos-gift-card", ("completed",), "PosGiftCardIssueStatus", "PosCompletedOrdersPanel", "thẻ quà"),
        ("pos-loyalty", ("orderlist", "checkoutcustomer"), "RewardRedemptionPanel", "PosOrderWorkspace",
         "đổi điểm"),
        ("pos-card-payments-refunds", ("orderlist", "checkoutcustomer"), "PosPaymentStationPanel",
         "PosOrderWorkspace", "máy thanh toán"),
    ):
        source, caller = (base + name + ".tsx" for name in (component, parent))
        expected = []
        for tab in tabs:
            route = desk + "?tab=" + tab
            pattern = route.replace("/demo/", "/:businessId/")
            expected.append(dict(actor="staff", host=ticket, route=pattern, source=source, host_source=caller))
            hints = catalog.prefilter("Webapp " + route + " " + phrase, platform="webapp")["fe_webapp"]
            keys = [r["id"] for r in hints]
            require(child in keys and ticket in keys, ("missing staff hints", child, route))
            opts = dict(candidate_ids=keys, actor="staff", route=route, action_ids=[child],
                        cited_paths=[source, caller])
            require(catalog.resolve_webapp(**opts).module_id == child, ("staff control", child, route))
            for invalid in (dict(action_ids=[]), dict(action_ids=[ticket, child]),
                            dict(candidate_ids=[child]), dict(candidate_ids=[ticket]),
                            dict(cited_paths=[source]), dict(cited_paths=[caller]), dict(cited_paths=[]),
                            dict(actor="merchant"), dict(actor="public"), dict(actor="customer"),
                            dict(route=route + "&orderId=fixture"), dict(route=desk + "?tab=gift-card-center")):
                require(catalog.resolve_webapp(**(opts | invalid)).module_id is None, ("unsafe control", child))
        require(web[child]["embedded"] == expected, ("staff scope changed", child))
    print("5 source pairs and 60 staff negative controls passed.")

    rejected_routes = ["/messages", "/rewards/messages", "/messages?section=invalid",
                  "/messages?peer=untrusted", "/dashboard/restaurant/unknown", "//outside.invalid",
                  desk, desk + "?tab=gift-card-center", desk + "?tab=Booking", desk + "?section=booking",
                  desk + "?tab=booking&tab=report", desk + "?tab=booking&other=value"]
    for route in rejected_routes:
        for role in ("merchant", "staff", "public", "customer"):
            require(catalog.resolve_webapp(candidate_ids=list(web), actor=role, route=route).module_id is None,
                    "ambiguous or foreign route selected")
    print(f"Webapp and App module checks passed. {len(routes) * len(roles)} role and route checks, "
          f"{len(rejected_routes) * 4} ambiguous or invalid checks.")

    merge = Path(__file__).with_name("merge_modules.py")
    paths = [directory / n for n in ("be-review.json", "fe-review.json", "fe_app.json")]
    vet = "--review-webapp"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        out = root / "merged.json"
        def run(parts, options):
            return subprocess.run([sys.executable, "-IB", str(merge), *parts, out, *options],
                                  capture_output=True, check=False, timeout=30)
        ok = run(paths, [vet])
        require(ok.returncode == 0 and out.read_bytes() == (directory / "draft.json").read_bytes(), "unstable merge")
        count = 0

        def rejected(parts, label, options=(vet,), exists=False):
            nonlocal count
            out.unlink(missing_ok=True)
            if exists:
                out.write_bytes(b"keep")
            probe = run(parts, options)
            require(probe.returncode != 0 and label in probe.stderr, ("wrong rejection", label))
            require(out.read_bytes() == b"keep" if exists else not out.exists(), "modified output")
            count += 1

        rejected(paths, b"FileExistsError", exists=True)
        rejected(paths, b"review inputs", ())
        rejected([directory / "be.json", *paths[1:]], b"expected BE")
        rejected([paths[0], directory / "fe_webapp.json", paths[2]], b"expected BE")
        rejected([directory / "be.json", directory / "fe_webapp.json", paths[2]], b"review inputs")
        for i, name, value, label in [
            (0, "commit", "f" * 40, b"pin mismatch"), (1, "commit", "a" * 40, b"pin mismatch"),
            (2, "commit", "c" * 40, b"pin mismatch"), (1, "repo", "other", b"pin mismatch"),
            (0, "branch", "main", b"pin mismatch"), (2, "branch", "master", b"pin mismatch"),
            (1, "review_webapp", False, b"expected BE"), (1, "platform", "app", b"expected BE"),
            (2, "review_webapp", True, b"expected BE"), (2, "platform", "webapp", b"expected BE"),
            (2, "modules", [], b"App snapshot changed"), (0, "review_ids", ["missing"], b"invalid review IDs"),
        ]:
            data = json.loads(paths[i].read_bytes())
            data[name] = value
            fake = root / "modified.json"
            fake.write_text(json.dumps(data), encoding="utf-8")
            parts = list(paths)
            parts[i] = fake
            rejected(parts, label)
        for i, field, bad in ((0, "api_routes", "/api/v1/community/spin/spins"),
                              (1, "api_endpoints", "POST /api/v1/community/spin"),
                              (1, "api_endpoints", "GET /api/v1/community/spin/prizes/:id"),
                              (1, "api_endpoints", "GET /api/v1/community/spin/history?x=1")):
            data = json.loads(paths[i].read_bytes())
            row = next(m for m in data["modules"] if m["id"] == spin)
            row[field][0] = bad
            fake.write_text(json.dumps(data), encoding="utf-8")
            parts = list(paths)
            parts[i] = fake
            rejected(parts, b"invalid Community Spin binding")
        data = json.loads(paths[0].read_bytes())
        data["review_ids"].remove(spin)
        fake.write_text(json.dumps(data), encoding="utf-8")
        rejected([fake, *paths[1:]], b"must remain Webapp-only")
        print(count, "merge rejections passed. Output protected.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    verify(parser.parse_args().directory)
