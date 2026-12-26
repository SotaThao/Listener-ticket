"""Nexora-specific evidence for the existing Telegram claim and journal protocol."""
from . import delivery_files as files, delivery_gate as gate
from .delivery_flow import SHA1, SHA256
from .delivery_send import Sender, Refusal, _PERMIT_KEYS
from .nexora_cli import read_gates
from .nexora_flow import positive
from .nexora_intake import P, PROFILE, ROUTE_KEYS, ENTRY_KEYS, read_profile, source_rows


class NexoraSender(Sender):
    permit_keys = (*[k for k in _PERMIT_KEYS if k != "final_sha"], "issue_id", "release_id", "versions")

    def __init__(self, *args, source_db, profile_path=PROFILE, **kwargs):
        super().__init__(*args, **kwargs)
        self.source_db, self.profile_path = source_db, profile_path

    def identity(self, permit):
        # The same issue after reactivation still has only one reply.
        return str(P.repository("be").id), permit["issue_id"]

    async def _version(self, permit):
        await self._disk(self._release, permit)

    def _release(self, p):
        value = files.read_json(self.paths.view / "releases" / f"{p['ticket']}.json",
                                keys="schema issue_id release_id versions verdict vector at".split())
        if (not 0 <= self.clock()-value["at"] <= 60 or value["verdict"] != "fixed"
                or any(value[k] != p[k] for k in ("issue_id", "release_id", "versions", "vector"))
                or not SHA256.fullmatch(p["release_id"]) or not p["versions"]
                or not set(p["versions"]) <= {"be", "fe"}
                or not all(SHA1.fullmatch(v) for v in p["versions"].values())):
            raise Refusal("version_changed")

    def _check_route(self, p):
        n = p["ticket"]
        if (not positive(n) or not positive(p["issue_id"]) or p["kind"] not in ("verify", "send")
                or not 0 <= self.clock()-p["created_at"] <= 60 or p["expires_at"] != p["created_at"] + 60
                or not 0 <= self.clock()-p["inbox_at"] <= 180 or gate.check(self.paths, p["vector"])
                or set(p["vector"]["tickets"]) != {str(n)}):
            raise Refusal("revoked")
        if n not in read_gates(self.profile_path.with_name("gates.toml"))["allowed_issues"]:
            raise Refusal("revoked")
        site = read_profile(self.profile_path)
        route = files.read_json(self.paths.inbox / "route.json", 4096, keys=ROUTE_KEYS)
        item = files.read_json(self.paths.inbox / f"issue-{n}.json", keys=ENTRY_KEYS)
        source = item["source"]
        if (route["project_id"] != P.project or route["live"] is not True or route["groups"] != site["groups"]
                or route["ops_group"] != site["ops_group"] or p["chat_id"] not in site["groups"]
                or not 0 <= self.clock()-route["at"] <= 180 or item["at"] != route["at"]
                or item["project_id"] != P.project or item["number"] != n or item["issue_id"] != p["issue_id"]
                or item["generation"] != route["generation"] or p["generation"] != route["generation"]
                or source["chat_id"] != p["chat_id"] or source["message_id"] != p["message_id"]
                or item["followups_open"]):
            raise Refusal("route_changed")
        row = source_rows(site, self.source_db, n-1).get(n)
        if not row or any(row[k] != source[k] for k in ("message_id", "chat_id", "text", "received_at")):
            raise Refusal("source_changed")
        self._release(p)
        if p["kind"] == "send":
            view = files.read_json(self.paths.tickets / f"{n}.json")
            live = view["live"]["master"]
            deployed = {r["repo"]:r for r in view["prs"] if r["target"] == "master"}
            if (set(deployed) != set(p["versions"]) or live["release_id"] != p["release_id"]
                    or live["verdict"] != "fixed" or any(
                        r["state"] != "verified" or r["proofs"]["image"] != "master-" + p["versions"][key]
                        or r["proofs"]["served"] != ("rollout" if key == "be" else "page_time")
                        for key, r in deployed.items())):
                raise Refusal("version_changed")
            reply = view["reply"]
            if (view["store_id"] != p["store_id"] or view["state"] != "reply_queued"
                    or reply["revision"] != p["draft_revision"] or reply["draft_sha"] != p["draft_sha"]
                    or reply["text"] != p["text"]):
                raise Refusal("revoked")

    def _blocked(self, p):
        try:
            self._check_route(p)
            return False
        except Exception:
            return True
