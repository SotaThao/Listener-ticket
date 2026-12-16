"""Test the W2-D local Knowledge transport without production data or credentials."""

import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tg_triage.code_catalog import load
from tg_triage.code_repro_knowledge import KnowledgeError, load_knowledge

SHA = "a" * 40
REFERENCE_SHA = "b" * 40
REPO = "sandbox/triage"
TASK_ID = "repro-synthetic-job"
PAGES = ["# Phạm vi\n", "Chỉ đọc code đã ghim.\n"]

FAKE_SERVER = """
import json
import os
import pathlib
import sys
import time

fixture = json.loads(pathlib.Path(sys.argv[-1]).read_text(encoding="utf-8"))
assert not os.environ.get("FAKE_KNOWLEDGE_DUMMY_SECRET")
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        if fixture.get("slow"):
            time.sleep(60)
        response = dict(protocolVersion="2025-11-25", serverInfo=dict(name="knowledge"), capabilities=dict(tools={}))
    else:
        name = request["params"]["name"]
        args = request["params"]["arguments"]
        if name == "route":
            assert args["routes"] == ["code-repro"] and args["role"] == "repro"
            response = dict(fixture["route"], task_id=args["task_id"])
        elif name == "get_rule":
            assert args["name"] == "evidence"
            response = fixture["documents"][0][args["page"] - 1]
        elif name == "list":
            assert args["kind"] == "module"
            index = int(args.get("cursor", "0"))
            rows = fixture["modules"]
            response = dict(items=[dict(id=rows[index]["id"], tier="reference")],
                            next_cursor=str(index + 1) if index + 1 < len(rows) else None)
        elif name == "get_module":
            response = next(item for item in fixture["modules"] if item["id"] == args["id"])
        else:
            raise RuntimeError("Unexpected tool")
        response = dict(isError=False, structuredContent=response)
    print(json.dumps(dict(jsonrpc="2.0", id=request["id"], result=response), ensure_ascii=True), flush=True)
"""


class ReproKnowledgeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        package = self.root / "knowledge_mcp"
        package.mkdir()
        (package / "__init__.py").touch()
        (package / "server.py").write_text(FAKE_SERVER, encoding="utf-8")
        self.config = self.root / "fixture.json"
        self.settings = SimpleNamespace(knowledge_code_dir=str(self.root), knowledge_config=str(self.config),
                                        knowledge_sha=SHA, knowledge_pack_path="", knowledge_pack_sha256="")
        be = dict(id="printer", name_vi="Máy in", keywords=["máy in"], be_paths=["src/print"],
                  api_routes=["GET /print"], fe_modules=dict(webapp=["printer"], app=["printer"]))
        fe = dict(id="printer", name_vi="Máy in", keywords=["máy in"], platforms=["webapp", "app"],
                  fe_paths=["src/ui/print"], routes=["/print"], api_endpoints=["GET /print"],
                  be_modules=[dict(be="printer", endpoints=1)])
        metadata = dict(version=2, be=dict(repo="vlink-group/vlink-nexora", branch="master", commit="c"*40),
                        fe={
                            "webapp": dict(repo="vlink-group/vlink-nexora-fe", branch="master", commit="d"*40,
                                           platform="webapp", router_files=["src/router.ts"]),
                            "app": dict(repo="vlink-group/vlink-nexora-fe", branch="app-master", commit="e"*40,
                                        platform="app", router_files=["src/native.ts"]),
                        })
        extra = dict(be, id="another", name_vi="Biên lai", be_paths=["src/another"],
                     fe_modules=dict(webapp=[], app=[]))
        modules = [dict(id=ident, tier="reference", untrusted=True, repo="listener-ticket",
                        repo_sha=REFERENCE_SHA, source="nexora-modules", catalog=metadata, platforms=platforms)
                   for ident, platforms in (("printer", dict(be=be, webapp=fe, app=fe)), ("another", dict(be=extra)))]
        route = dict(sha=SHA, task_id=TASK_ID, role="repro", matched_routes=["code-repro"],
                     role_card=dict(desc="Tái hiện an toàn."),
                     must_read=[dict(kind="rule", id="evidence", size=sum(len(page.encode("utf-8")) for page in PAGES))])
        pages = [dict(id="evidence", kind="rule", tier="authoritative", sha=SHA, section=None,
                      page=number, pages=2, content=text, next=dict(page=2) if number == 1 else None)
                 for number, text in enumerate(PAGES, 1)]
        self.fixture = dict(schema=1, route=route, documents=[pages], modules=modules)
        self.save()

    def save(self):
        self.config.write_text(json.dumps(self.fixture, ensure_ascii=False), encoding="utf-8")

    def knowledge(self, **kwargs):
        return load_knowledge(self.settings, task_id=TASK_ID, repo=REPO, **kwargs)

    def prepare_pack(self):
        pack = self.root / "approval-pack.json"
        raw = json.dumps(self.fixture, ensure_ascii=False).encode("utf-8")
        pack.write_bytes(raw)
        self.settings.knowledge_config = str(self.root / "missing-config.json")
        self.settings.knowledge_pack_path = str(pack)
        self.settings.knowledge_pack_sha256 = hashlib.sha256(raw).hexdigest()
        return pack

    def test_subprocess_route_pages_and_paginated_modules_are_pinned(self):
        with patch.dict(os.environ, FAKE_KNOWLEDGE_DUMMY_SECRET="fixture-private"):
            result = self.knowledge()
        self.assertEqual((result.sha, result.mode, result.catalog_repo_sha), (SHA, "mcp", REFERENCE_SHA))
        self.assertIn("".join(PAGES), result.guidance)
        self.assertEqual(result.catalog.commits["fe_app"], "e"*40)
        self.assertEqual(result.catalog.prefilter("Máy in", platform="both")["be"][0]["id"], "printer")
        self.assertIn("src/native.ts", result.catalog.scope_paths("fe_app", ["printer"]))
        self.assertEqual(result.catalog.source, "knowledge_mcp")

    def test_authoritative_page_and_reference_module_proofs_are_required(self):
        mutations = [
            ("documents", lambda: self.fixture["documents"][0][0].update(sha="f"*40)),
            ("documents", lambda: self.fixture["documents"][0][0].update(tier="reference")),
            ("modules", lambda: self.fixture["modules"][1].update(repo_sha="f"*40)),
            ("modules", lambda: self.fixture["modules"][1].update(repo="other")),
            ("module", lambda: self.fixture["modules"][1].update(tier="authoritative")),
        ]
        original = json.dumps(self.fixture)
        for label, mutate in mutations:
            with self.subTest(label=label):
                self.fixture = json.loads(original)
                mutate()
                self.save()
                with self.assertRaises(KnowledgeError) as caught:
                    self.knowledge()
                self.assertEqual(caught.exception.code, "knowledge_invalid")

    def test_no_bundled_fallback_without_an_explicit_approved_pack(self):
        self.settings.knowledge_config = str(self.root / "missing-config.json")
        with self.assertRaises(KnowledgeError) as caught:
            self.knowledge()
        self.assertEqual(caught.exception.code, "knowledge_config")

    def test_fallback_pack_must_match_both_exact_bytes_and_authority_sha(self):
        pack = self.prepare_pack()
        bundle = self.knowledge()
        self.assertEqual((bundle.mode, bundle.sha, bundle.catalog_repo_sha), ("pack", SHA, REFERENCE_SHA))
        self.settings.knowledge_sha = "f"*40
        with self.assertRaises(KnowledgeError) as wrong_sha:
            self.knowledge()
        self.assertEqual(wrong_sha.exception.code, "knowledge_invalid")
        self.settings.knowledge_sha = SHA
        pack.write_bytes(pack.read_bytes() + b"\n")
        with self.assertRaises(KnowledgeError) as changed:
            self.knowledge()
        self.assertEqual(changed.exception.code, "knowledge_pack_digest")

    def test_hung_stdio_is_bounded_and_can_be_cancelled(self):
        self.fixture["slow"] = True
        self.save()
        start = time.monotonic()
        with patch("tg_triage.code_repro_knowledge._CALL_TIMEOUT", 0.25):
            with self.assertRaises(KnowledgeError) as timed_out:
                self.knowledge()
        self.assertEqual(timed_out.exception.code, "knowledge_timeout")
        self.assertLess(time.monotonic() - start, 5)
        start = time.monotonic()
        with self.assertRaises(KnowledgeError) as cancelled:
            self.knowledge(cancel=lambda: time.monotonic() - start > 0.12)
        self.assertEqual(cancelled.exception.code, "cancelled")
        self.assertLess(time.monotonic() - start, 5)

    def test_existing_packaged_catalog_entry_point_keeps_original_shape(self):
        catalog = load(live=False)
        self.assertEqual(catalog.source, "packaged")
        self.assertEqual(set(catalog.commits), {"be", "fe_app", "fe_webapp"})


if __name__ == "__main__":
    unittest.main()
