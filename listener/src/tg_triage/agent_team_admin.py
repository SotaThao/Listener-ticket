"""The five-bot system on the Admin page. Its rules and its data belong to agent-team/core; this only asks that program.

Without AGENT_TEAM_FILE there is no such system here, and Admin is exactly what it was.
"""
import json
import logging
import os
from pathlib import Path
import subprocess

LOG = logging.getLogger(__name__)
LIMIT = 4 << 20
# Giving a permission, starting again, opening a channel, letting a machine in or out, and adding or removing a GitHub key always ask for the password. The rest may use the 30 minutes.
ALWAYS_ASK = frozenset(("uy-quyen", "uy-quyen-nhanh", "chay-lai", "kenh", "may-them", "may-duyet", "may-go",
                        "gh-bat-dau", "gh-khoa", "gh-go"))


class Unavailable(Exception):
    pass


class AgentTeam:
    def __init__(self, file, program, node="node"):
        self.file, self.program, self.node = Path(file), Path(program), node

    @property
    def home(self):
        return self.file.parent

    def ask(self, **request):
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "NODE_NO_WARNINGS": "1"}
        env.update({key: os.environ[key] for key in ("HOME", "AGENT_TEAM_GH", "AGENT_TEAM_GITHUB_API", "AGENT_TEAM_GH_LOGIN_MS") if key in os.environ})
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
            # SQLite may need temporary files to sort a large queue.
            env.update({key: os.environ[key] for key in ("TEMP", "TMP") if key in os.environ})
        try:
            done = subprocess.run([self.node, os.fspath(self.program), os.fspath(self.file)], input=json.dumps(request).encode(),
                                  capture_output=True, timeout=20, env=env)
            if done.stderr:  # it holds no ticket text: only the stack of an unexpected error
                LOG.warning("agent team: %s", done.stderr[-2000:].decode("utf-8", "replace"))
            if len(done.stdout) > LIMIT:
                raise ValueError("too long")
            answer = json.loads(done.stdout)
            if type(answer["ok"]) is not bool:
                raise ValueError("answer")
            return answer
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            LOG.warning("agent team unavailable exception=%s", type(error).__name__)
            raise Unavailable() from None


def configured(env=os.environ):
    if not env.get("AGENT_TEAM_FILE"):
        return None
    return AgentTeam(env["AGENT_TEAM_FILE"], env.get("AGENT_TEAM_PROGRAM", "/opt/agent-team/core/owner.mjs"), env.get("AGENT_TEAM_NODE", "node"))
