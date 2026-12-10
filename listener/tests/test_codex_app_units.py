"""Static contract of the Codex App Server units, tmpfiles and the helper mount.

The expected strings are written out here on purpose. They must equal the shared contract
(socket and workspace defaults of code_repro.app_server, owners and modes of the machine
resources), and a typo on either side should fail rather than follow the other.
"""

import ast
import configparser
import unittest
from pathlib import Path

from tg_triage.config import MAX_CASE_TIMEOUT_S as CONFIG_MAX_CASE_TIMEOUT_S
from tg_triage.config import MIN_CASE_TIMEOUT_S as CONFIG_MIN_CASE_TIMEOUT_S
from tg_triage.config import CodeReproAppServerConfig

SOCKET_PATH = "/run/tg-triage-codex-app/app.sock"  # == [code_repro.app_server] socket default
SOCKET_DIR = "/run/tg-triage-codex-app"
CLIENT_GROUP = "tgcodex"  # no members in /etc/group; only tg-triage.service receives it
VENV_PYTHON = "/opt/agentfleet/listener/.venv/bin/python"
RELAY_COMMAND = (f"{VENV_PYTHON} -I -B -m tg_triage.codex_app_relay --codex /opt/codex-app/node_modules/.bin/codex"
                 " --workspace /var/lib/tg-triage-codex-workspace")
WORKSPACE = "/var/lib/tg-triage-codex-workspace"  # == [code_repro.app_server] workspace default
CODEX_HOME = "/var/lib/tg-triage-codex"
CLI = "/opt/codex-app/node_modules/.bin/codex"
CLI_VERSION = "0.169.1"
MAX_CASE_TIMEOUT_S = 900  # upper bound of [code_repro.app_server] case_timeout_s
DROPIN = "tg-triage.service.d/codex-app.conf"
ROOT = Path(__file__).resolve().parents[2]


def parse(filename, *, optional=False):
    path = ROOT / "systemd" / filename
    if not path.is_file():
        if optional:
            raise unittest.SkipTest("Listener wheel stage omits this unit fixture; lint it in the full checkout")
        raise AssertionError(f"missing systemd/{filename}")
    unit = configparser.ConfigParser(interpolation=None)
    with path.open(encoding="utf-8") as stream:
        unit.read_file(stream)
    return unit


def words(value):
    return value.replace("\\", " ").split()


def tmpfiles():
    lines = (ROOT / "systemd/agentfleet-tmpfiles.conf").read_text(encoding="utf-8").splitlines()
    return {fields[1]: fields[:5] for fields in (line.split() for line in lines if line.strip()
                                                  and not line.lstrip().startswith("#"))}


class SocketUnit(unittest.TestCase):
    def setUp(self):
        self.unit = parse("tg-triage-codex-app.socket", optional=True)

    def test_socket_path_owner_and_mode_match_the_contract(self):
        socket = self.unit["Socket"]
        self.assertEqual(socket["ListenStream"], SOCKET_PATH)
        self.assertEqual(socket["SocketUser"], "codexapp")
        self.assertEqual(socket["SocketGroup"], CLIENT_GROUP)
        self.assertEqual(socket["SocketMode"], "0660")
        self.assertEqual(socket["DirectoryMode"], "0750")

    def test_one_instance_per_connection_with_a_small_concurrency_cap(self):
        socket = self.unit["Socket"]
        self.assertEqual(socket["Accept"], "yes")
        self.assertTrue(1 <= int(socket["MaxConnections"]) <= 4)
        self.assertTrue(1 <= int(socket["MaxConnectionsPerSource"]) <= int(socket["MaxConnections"]))
        # Accept=yes cannot name a Service=; systemd pairs it with the @ template.
        self.assertNotIn("Service", socket)

    def test_two_clients_share_the_account_so_both_limits_are_four_and_name_the_session_gate(self):
        # One Code Repro case and one classification turn at a time, with room for a retry. The comment must
        # tie the number to the A2 session gate: the limit may not be raised without it.
        socket = self.unit["Socket"]
        self.assertEqual((socket["MaxConnections"], socket["MaxConnectionsPerSource"]), ("4", "4"))
        text = (ROOT / "systemd" / "tg-triage-codex-app.socket").read_text(encoding="utf-8")
        self.assertIn("A2 session gate", text)
        self.assertIn("codex_app_relay.py", text)
        self.assertIn("session gate section of", text)
        # Nothing else of the unit changed: same account, path, owner, mode and one instance per connection.
        self.assertEqual((socket["Accept"], socket["SocketUser"], socket["SocketGroup"], socket["SocketMode"]),
                         ("yes", "codexapp", CLIENT_GROUP, "0660"))

    def test_socket_is_wanted_by_sockets_target_and_waits_for_tmpfiles(self):
        self.assertEqual(self.unit["Install"]["WantedBy"], "sockets.target")
        self.assertIn("systemd-tmpfiles-setup.service", self.unit["Unit"]["After"])


class ServiceTemplate(unittest.TestCase):
    def setUp(self):
        self.unit = parse("tg-triage-codex-app@.service", optional=True)
        self.service = self.unit["Service"]

    def test_connection_is_stdio_and_runs_as_its_own_user(self):
        service = self.service
        for key, value in {
            "User": "codexapp", "Group": "codexapp",
            "StandardInput": "socket", "StandardOutput": "socket", "StandardError": "journal",
            "Environment": f"CODEX_HOME={CODEX_HOME}", "WorkingDirectory": WORKSPACE,
        }.items():
            self.assertEqual(service[key], value, key)
        self.assertEqual(service["ExecStart"], RELAY_COMMAND)
        self.assertNotIn("Install", self.unit)
        self.assertNotIn("Restart", service)

    def test_the_relay_not_the_cli_is_what_the_socket_starts(self):
        command = self.service["ExecStart"].split()
        # The CLI is only an argument: nothing but the relay may start it, so no client can
        # reach a server whose configuration the relay did not fix.
        self.assertEqual(command[0], VENV_PYTHON)
        self.assertEqual(command[1:5], ["-I", "-B", "-m", "tg_triage.codex_app_relay"])
        self.assertEqual(command[command.index("--codex") + 1], CLI)
        self.assertEqual(command[command.index("--workspace") + 1], WORKSPACE)
        self.assertNotIn("app-server", command)

    def test_only_codex_home_is_writable_and_the_system_is_read_only(self):
        service = self.service
        self.assertEqual(service["ProtectSystem"], "strict")
        self.assertEqual(service["ProtectHome"], "yes")
        self.assertEqual(words(service["ReadWritePaths"]), [CODEX_HOME])
        for key in ("NoNewPrivileges", "PrivateTmp", "PrivateDevices", "ProtectControlGroups",
                    "ProtectKernelTunables", "ProtectKernelModules", "RestrictSUIDSGID", "LockPersonality",
                    "RestrictNamespaces"):
            self.assertEqual(service[key], "yes", key)
        self.assertEqual(service["CapabilityBoundingSet"], "")
        self.assertEqual(service["LimitCORE"], "0")

    def test_a_leaked_instance_is_removed_after_the_longest_case_plus_margin(self):
        limit = int(self.service["RuntimeMaxSec"])
        self.assertGreater(limit, MAX_CASE_TIMEOUT_S)
        self.assertLessEqual(limit, MAX_CASE_TIMEOUT_S + 300)

    def test_the_session_gate_horizon_matches_the_unit_limits(self):
        from tg_triage.codex_app_relay import MARGIN_S, SESSION_MAX_S
        self.assertEqual(int(self.service["RuntimeMaxSec"]), SESSION_MAX_S)
        self.assertLessEqual(int(self.service["TimeoutStopSec"].removesuffix("s")), MARGIN_S)

    def test_outbound_network_stays_open_for_openai(self):
        service = self.service
        for key in ("IPAddressDeny", "IPAddressAllow", "PrivateNetwork"):
            self.assertNotIn(key, service)
        self.assertTrue({"AF_INET", "AF_INET6"} <= set(service["RestrictAddressFamilies"].split()))

    def test_listener_secrets_state_and_source_trees_are_masked(self):
        masked = set(words(self.service["InaccessiblePaths"]))
        self.assertTrue({"-/etc/tg-triage", "-/etc/agentfleet", "-/var/lib/agentfleet",
                         "-/var/lib/tg-triage-audit", "-/var/lib/tg-triage-secretd",
                         "-/run/tg-triage-secretd", "-/data/repos"} <= masked)
        # The unit may not hide the one writable path or the workspace it starts in.
        for allowed in (CODEX_HOME, WORKSPACE):
            self.assertNotIn(allowed, {item.lstrip("-") for item in masked})


class MachineResources(unittest.TestCase):
    def test_tmpfiles_owners_and_modes_match_the_contract(self):
        lines = tmpfiles()
        self.assertEqual(lines[SOCKET_DIR], ["d", SOCKET_DIR, "0750", "root", CLIENT_GROUP])
        self.assertEqual(lines[CODEX_HOME], ["d", CODEX_HOME, "0700", "codexapp", "codexapp"])
        self.assertEqual(lines[WORKSPACE], ["d", WORKSPACE, "0555", "root", "root"])

    def test_socket_directory_is_the_parent_of_the_socket_and_not_inside_the_shared_runtime_dir(self):
        self.assertEqual(str(Path(SOCKET_PATH).parent).replace("\\", "/"), SOCKET_DIR)
        # /run/agentfleet is group-writable (2775 root:agentfleet), so a socket there could be replaced.
        self.assertFalse(SOCKET_PATH.startswith("/run/agentfleet/"))
        self.assertEqual(tmpfiles()["/run/agentfleet"][2], "2775")
        # The socket directory belongs to root: nobody else may create or replace entries in it.
        self.assertEqual(tmpfiles()[SOCKET_DIR][3], "root")

    def test_tmpfiles_agree_with_units(self):
        socket = parse("tg-triage-codex-app.socket", optional=True)["Socket"]
        service = parse("tg-triage-codex-app@.service", optional=True)["Service"]
        lines = tmpfiles()
        # The socket file belongs to codexapp and the directory group is the socket group.
        self.assertEqual((socket["SocketUser"], socket["SocketGroup"]), ("codexapp", lines[SOCKET_DIR][4]))
        self.assertEqual(service["Environment"], f"CODEX_HOME={CODEX_HOME}")
        self.assertEqual(service["User"], lines[CODEX_HOME][3])
        self.assertEqual(service["WorkingDirectory"], WORKSPACE)

    def test_config_defaults_for_socket_and_workspace_appear_in_the_units_and_tmpfiles(self):
        defaults = CodeReproAppServerConfig()
        socket = parse("tg-triage-codex-app.socket", optional=True)["Socket"]
        service = parse("tg-triage-codex-app@.service", optional=True)["Service"]
        self.assertEqual(defaults.socket, socket["ListenStream"])
        self.assertEqual(defaults.workspace, service["WorkingDirectory"])
        lines = tmpfiles()
        self.assertIn(defaults.workspace, lines)
        self.assertEqual(str(Path(defaults.socket).parent).replace("\\", "/"), SOCKET_DIR)
        self.assertIn(str(Path(defaults.socket).parent).replace("\\", "/"), lines)
        # The expected strings of this file are the same values, so none of them can drift alone.
        self.assertEqual((defaults.socket, defaults.workspace), (SOCKET_PATH, WORKSPACE))

    def test_helper_keeps_capabilities_to_drop_to_codexapp(self):
        helper = parse("tg-triage-secretd.service")["Service"]
        self.assertNotIn("User", helper)
        self.assertEqual(helper["NoNewPrivileges"], "yes")
        capabilities = words(helper["CapabilityBoundingSet"])
        self.assertIn("CAP_SETUID", capabilities)
        self.assertIn("CAP_SETGID", capabilities)

    def test_helper_may_write_codex_home_and_nothing_else_was_widened(self):
        helper = parse("tg-triage-secretd.service")["Service"]
        paths = words(helper["ReadWritePaths"])
        # The dash lets the helper start on a host where codexapp was never provisioned.
        self.assertIn(CODEX_HOME, {path.lstrip("-") for path in paths})
        self.assertEqual({path.lstrip("-") for path in paths} - {CODEX_HOME},
                         {"/etc/tg-triage/secrets", "/var/lib/tg-triage-audit", "/var/lib/tg-triage-secret-notices"})
        self.assertNotIn("/var/lib/agentfleet/tg", paths)

    def test_deploy_readme_says_to_enable_the_socket_before_switching_transport(self):
        readme = ROOT / "deploy/README.md"
        if not readme.is_file():
            self.skipTest("Listener wheel stage omits the deploy README; lint it in the full checkout")
        text = readme.read_text(encoding="utf-8")
        self.assertIn("Cảnh báo thứ tự", text)
        self.assertIn('Chỉ đổi `code_repro.transport = "app_server"` **sau khi** socket đã', text)
        self.assertIn("thoát mã 2", text)

    def test_the_bot_unit_never_names_the_socket_group_or_directory(self):
        # A unit that names a group that does not exist does not start (216/GROUP), so the shared
        # bot unit stays as it was on a host without the App Server; only the drop-in names tgcodex.
        text = (ROOT / "systemd/tg-triage.service").read_text(encoding="utf-8")
        self.assertNotIn(CLIENT_GROUP, text)
        self.assertNotIn("tg-triage-codex-app", text)
        bot = parse("tg-triage.service")["Service"]
        self.assertEqual(bot["SupplementaryGroups"], "agentfleet")
        self.assertEqual(words(bot["ReadWritePaths"]), ["/var/lib/agentfleet/tg", "/run/agentfleet"])

    def test_only_the_bot_dropin_receives_the_socket_group_and_the_socket_directory(self):
        bot = parse("tg-triage.service")["Service"]
        dropin = parse(DROPIN, optional=True)
        socket = parse("tg-triage-codex-app.socket", optional=True)["Socket"]
        self.assertEqual(socket["SocketGroup"], CLIENT_GROUP)
        # Exactly two settings, both in [Service]: the group, and a precaution. Connecting to a Unix
        # socket needs no write access to its path, so ReadWritePaths= is not what lets the bot connect
        # under ProtectSystem=strict; it only keeps the directory writable should a client ever need it,
        # and the dash keeps the bot startable while the directory is absent.
        self.assertEqual(dropin.sections(), ["Service"])
        self.assertEqual(dict(dropin["Service"]), {"supplementarygroups": CLIENT_GROUP,
                                                   "readwritepaths": f"-{SOCKET_DIR}"})
        self.assertEqual(len([line for line in (ROOT / "systemd" / DROPIN).read_text(encoding="utf-8").splitlines()
                              if line.strip() and not line.lstrip().startswith("#")
                              and not line.startswith("[")]), 2)
        # Merged result, as systemd builds it (the lists of a drop-in extend those of the unit).
        groups = bot["SupplementaryGroups"].split() + dropin["Service"]["SupplementaryGroups"].split()
        paths = words(bot["ReadWritePaths"]) + words(dropin["Service"]["ReadWritePaths"])
        self.assertEqual(groups, ["agentfleet", CLIENT_GROUP])
        self.assertIn(f"-{SOCKET_DIR}", paths)
        self.assertIn("/var/lib/agentfleet/tg", paths)
        self.assertNotEqual(bot["Group"], CLIENT_GROUP)
        if "RestrictAddressFamilies" in bot:
            self.assertIn("AF_UNIX", bot["RestrictAddressFamilies"].split())

    def test_the_bot_unit_is_unchanged_from_the_base_release(self):
        # `git diff 86944cb -- systemd/tg-triage.service` is empty; this pins the settings that diff guards.
        bot = parse("tg-triage.service")["Service"]
        self.assertEqual((bot["User"], bot["Group"], bot["SupplementaryGroups"]),
                         ("tglistener", "tglistener", "agentfleet"))
        self.assertEqual(words(bot["ReadWritePaths"]), ["/var/lib/agentfleet/tg", "/run/agentfleet"])
        self.assertEqual(words(bot["ReadOnlyPaths"]), ["-/var/lib/tg-triage-secret-notices"])

    def test_no_other_unit_can_reach_the_socket(self):
        # Admin web (Group tg-triage-admin-ipc + tglistener) and code sync (Group tglistener) share
        # the bot's user or group, so neither may be given the socket group by any route.
        for name in ("tg-triage-admin.service", "tg-triage-code-sync.service", "tg-triage-secretd.service"):
            with self.subTest(name):
                service = parse(name)["Service"]
                named = [service.get(key, "") for key in ("User", "Group", "SupplementaryGroups")]
                self.assertNotIn(CLIENT_GROUP, " ".join(named).split())
        relay = parse("tg-triage-codex-app@.service", optional=True)["Service"]
        named = " ".join(relay.get(key, "") for key in ("Group", "SupplementaryGroups"))
        self.assertNotIn(CLIENT_GROUP, named.split())

    def test_stale_socket_directory_is_gone_from_the_shipped_files(self):
        stale = "/run/agentfleet/codex-app"
        for relative in ("config/listener.example.toml", "listener/README.md", "deploy/README.md",
                         "deploy/agentfleet_deploy.py", "scripts/app-server-smoke.py",
                         "systemd/tg-triage.service", f"systemd/{DROPIN}"):
            path = ROOT / relative
            if path.is_file():
                with self.subTest(relative):
                    self.assertNotIn(stale, path.read_text(encoding="utf-8"))

    def test_the_smoke_script_accepts_the_same_timeout_range_as_the_config(self):
        script = ROOT / "scripts/app-server-smoke.py"
        if not script.is_file():
            self.skipTest("Listener wheel stage omits the smoke script; lint it in the full checkout")
        # Read with ast: the script imports the listener package late, and it must stay runnable without it.
        values = {}
        for node in ast.parse(script.read_text(encoding="utf-8")).body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id in ("MIN_TIMEOUT_S", "MAX_TIMEOUT_S")):
                values[node.targets[0].id] = ast.literal_eval(node.value)
        self.assertEqual(values, {"MIN_TIMEOUT_S": CONFIG_MIN_CASE_TIMEOUT_S, "MAX_TIMEOUT_S": CONFIG_MAX_CASE_TIMEOUT_S})
        self.assertEqual((CONFIG_MIN_CASE_TIMEOUT_S, CONFIG_MAX_CASE_TIMEOUT_S), (110, 900))
        # The default the script passes must itself be inside the range.
        self.assertIn("default=120", script.read_text(encoding="utf-8"))
        self.assertTrue(CONFIG_MIN_CASE_TIMEOUT_S < 120 <= CONFIG_MAX_CASE_TIMEOUT_S)

    def test_pinned_cli_matches_the_deploy_driver(self):
        driver = ROOT / "deploy/agentfleet_deploy.py"
        if not driver.is_file():
            self.skipTest("Listener wheel stage omits the deploy driver; lint it in the full checkout")
        text = driver.read_text(encoding="utf-8")
        self.assertIn(f"LISTENER_APP_VERSION = '{CLI_VERSION}'", text)
        self.assertIn("LISTENER_APP_ROOT = Path('/opt/codex-app')", text)
        self.assertIn("LISTENER_APP_CLI = LISTENER_APP_ROOT / 'node_modules/.bin/codex'", text)
        self.assertIn(f"LISTENER_APP_SOCKET_DIR = Path('{SOCKET_DIR}')", text)
        self.assertIn(f"LISTENER_APP_CLIENT_GROUP = '{CLIENT_GROUP}'", text)
        self.assertIn("LISTENER_APP_DROPIN = Path('/etc/systemd/system/tg-triage.service.d/codex-app.conf')", text)
        self.assertIn(f"LISTENER_APP_RELAY_PYTHON = Path('{VENV_PYTHON}')", text)
        self.assertIn(f"LISTENER_APP_HOME = Path('{CODEX_HOME}')", text)
        self.assertIn(f"LISTENER_APP_WORKSPACE = Path('{WORKSPACE}')", text)


if __name__ == "__main__":
    unittest.main()
