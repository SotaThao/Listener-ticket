"""GĐ3 unit sources: separate identity, narrow writes, nothing enabled by installing files."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from tg_triage import delivery_cli
from tg_triage import delivery_files as files

SYSTEMD = Path(__file__).resolve().parents[2] / "systemd"


def settings(name):
    """Every `Key=value` of one unit file; repeated keys are joined."""
    found = {}
    for line in (SYSTEMD / name).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith(("#", "[")):
            key, value = line.split("=", 1)
            found[key] = (found.get(key, "") + " " + value).strip()
    return found


class DeliveryUnitTests(unittest.TestCase):
    def test_every_unit_and_drop_in_that_preflight_expects_has_a_source(self):
        dropins = [f"{n}.service.d/delivery.conf" for n in delivery_cli.DROPINS]
        dropins += [f"tg-gd2-{n}.service.d/delivery.conf" for n in delivery_cli.GD2_UNITS]
        for name in [*delivery_cli.UNITS, *dropins]:
            self.assertTrue((SYSTEMD / name).is_file(), name)

    def test_worker_is_the_only_unit_with_the_token_and_cannot_see_legacy_data(self):
        worker = settings("tg-triage-delivery.service")
        self.assertEqual((worker["User"], worker["ProtectSystem"]), ("tgdelivery", "strict"))
        self.assertIn("github-token:", worker["LoadCredential"])
        for hidden in ("/var/lib/agentfleet", "/etc/agentfleet", "/etc/tg-triage", "/var/lib/microbig-review"):
            self.assertIn("-" + hidden, worker["InaccessiblePaths"].split())
        self.assertNotIn("EnvironmentFile", worker)
        holders = [p.name for p in SYSTEMD.rglob("*") if p.is_file()
                   and "LoadCredential=github-token" in p.read_text(encoding="utf-8")]
        self.assertEqual(holders, ["tg-triage-delivery.service"])

    def test_intake_has_no_network_and_writes_only_the_inbox(self):
        intake = settings("tg-triage-delivery-intake.service")
        self.assertEqual(intake["PrivateNetwork"], "yes")
        self.assertEqual(intake["ReadWritePaths"], str(files.ROOT.as_posix()) + "/inbox")

    def test_each_side_can_write_only_its_own_folders(self):
        root = files.ROOT.as_posix()
        writes = lambda name: {p.lstrip("-") for p in settings(name)["ReadWritePaths"].split()}
        self.assertEqual(writes("tg-triage-admin.service.d/delivery.conf"),
                         {root + "/commands", root + "/revoke", "/var/lib/microbig-review/decisions"})
        self.assertEqual(delivery_cli.admin_write_paths(SYSTEMD), delivery_cli.ADMIN_WRITES)
        self.assertEqual(writes("tg-triage.service.d/delivery.conf"), {root + "/receipts"})
        self.assertEqual(writes("tg-triage-delivery.service"),
                         {root + "/" + n for n in ("db", "policy", "view", "outbox", "claims", "fixes")})

    def test_the_agent_loops_hold_no_way_out_and_replace_the_old_worker(self):
        gd2, gd3 = settings("microbig-gd2.service"), settings("microbig-gd3.service")
        for unit in (gd2, gd3):
            self.assertEqual((unit["User"], unit["ProtectSystem"], unit["NoNewPrivileges"]), ("tglistener", "strict", "yes"))
            self.assertNotIn("LoadCredential", unit)
            self.assertNotIn("EnvironmentFile", unit)
            self.assertIn("GD2_CODEX_BIN=/opt/agentfleet/gd2/microbig/microbig-sandbox.sh", unit["Environment"].split())
            for hidden in ("/var/lib/microbig-delivery", "/run/tg-triage-secretd", "/var/lib/tg-triage-codex"):
                self.assertIn("-" + hidden, unit["InaccessiblePaths"].split())
            self.assertLessEqual(set(unit["ReadWritePaths"].split()), {
                "/data/agentfleet/gd2/projects/1498903305", "/data/agentfleet/microbig", "/var/lib/microbig-review"})
            # Nexora's GĐ2 lives in its own folder and is never a target of these units.
            self.assertNotIn("/gd2/native/", str(unit))
        self.assertEqual(gd2["Conflicts"], "tg-gd2-project@1498903305.service")

    def test_the_review_sees_only_this_project_folder(self):
        text = (SYSTEMD / "microbig-review.service.d/native.conf").read_text(encoding="utf-8")
        unit = settings("microbig-review.service.d/native.conf")
        self.assertEqual((unit["TemporaryFileSystem"], unit["BindReadOnlyPaths"]),
                         ("/data/agentfleet:ro", "/data/agentfleet/gd2/projects/1498903305"))
        self.assertIn("\nInaccessiblePaths=\n", text)
        base = Path(__file__).resolve().parents[1] / "tools/microbig_review/microbig-review.service"
        hidden = [line.split("=", 1)[1].split() for line in base.read_text(encoding="utf-8").splitlines()
                  if line.startswith("InaccessiblePaths=")][0]
        delivery = settings("microbig-review.service.d/delivery.conf")["InaccessiblePaths"].split()
        self.assertEqual(set(unit["InaccessiblePaths"].split()), {*hidden, *delivery} - {"-/data/agentfleet"})

    def test_installing_the_loops_does_not_switch_them_on(self):
        script = (SYSTEMD.parent / "listener/gd2-native/install-microbig.sh").read_text(encoding="utf-8")
        install, enable = script.split("\ninstall)\n")[1].split("\nenable)\n")
        for word in ("systemctl enable", "systemctl start", "$state/jobs", "tg-gd2-native"):
            self.assertNotIn(word, install)
        self.assertIn('"$state/jobs"', enable)
        self.assertNotIn("tg-gd2-native", script)
        # The old worker left this repository, so what gw-01 runs is kept before anything is replaced.
        enable, rollback = enable.split("\nrollback)\n")
        self.assertLess(install.index("keep_old"), install.index("install_tools"))
        self.assertLess(enable.index("die \"Gói Listener chưa có GĐ3"), enable.index("microbig_review/review.py"))
        # Tickets the old worker answered are marked as seen before the loop starts.
        self.assertLess(enable.index("--seed-existing"), enable.index("systemctl enable --now microbig-gd2"))
        self.assertIn('"$before/review.py"', rollback)
        self.assertIn("microbig-before.conf", rollback)
        self.assertNotIn("/jobs 0", (SYSTEMD / "microbig-tmpfiles.conf").read_text(encoding="utf-8"))

    def test_preflight_layout_is_the_tmpfiles_layout(self):
        text = (SYSTEMD / "tg-delivery-tmpfiles.conf").read_text(encoding="utf-8")
        root, made = files.ROOT.as_posix(), {}
        for row in (line.split() for line in text.splitlines() if line and not line.startswith("#")):
            if row[1] == root or row[1].startswith(root + "/"):
                made[row[1][len(root) + 1:] or "."] = (row[3], row[4], int(row[2], 8))
        self.assertEqual(made, delivery_cli.LAYOUT)

    def test_preflight_refuses_a_wrong_owner_group_or_mode(self):
        ids = dict(tgdelivery=1, mbdelivery=2).__getitem__
        expected = ("tgdelivery", "mbdelivery", 0o2750)
        meta = lambda uid=1, gid=2, mode=0o2750: SimpleNamespace(st_uid=uid, st_gid=gid, st_mode=0o040000 | mode)
        self.assertIsNone(delivery_cli.ownership_problem(meta(), expected, ids, ids))
        for wrong in (meta(uid=0), meta(gid=1), meta(mode=0o750), meta(mode=0o2770), meta(mode=0o2755)):
            with self.subTest(wrong=wrong):
                self.assertIsNotNone(delivery_cli.ownership_problem(wrong, expected, ids, ids))
        self.assertIn("account_missing", delivery_cli.ownership_problem(meta(), ("nobody-here", "x", 0), ids, ids))

    def test_a_file_wider_than_its_contract_is_refused(self):
        meta = lambda mode, uid=7: SimpleNamespace(st_uid=uid, st_mode=0o100000 | mode)
        for mode in (0o640, 0o600, 0o440, 0o400):
            self.assertFalse(files.unsafe_file(meta(mode), 7, owner=True, mode=0o640), oct(mode))
        for mode in (0o644, 0o660, 0o666, 0o604, 0o750, 0o4640):
            self.assertTrue(files.unsafe_file(meta(mode), 7, owner=True, mode=0o640), oct(mode))
        self.assertTrue(files.unsafe_file(meta(0o640, uid=8), 7, owner=True, mode=0o640))
        self.assertFalse(files.unsafe_file(meta(0o644), 7, owner=True, mode=0o644))
        self.assertTrue(files.unsafe_file(meta(0o664), 7, owner=True, mode=0o644))
        self.assertFalse(files.unsafe_file(meta(0o644, uid=8), 7, owner=False, mode=None))

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_world_readable_exchange_file_is_refused_on_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.json"
            files.write_json(path, dict(schema=1))
            self.assertEqual(files.read_json(path), dict(schema=1))
            for mode in (0o644, 0o660):
                path.chmod(mode)
                self.assertRaises(files.DeliveryFileError, files.read_json, path)

    def test_tmpfiles_creates_every_folder_but_no_release_gate(self):
        text = (SYSTEMD / "tg-delivery-tmpfiles.conf").read_text(encoding="utf-8")
        rows = [line.split() for line in text.splitlines() if line and not line.startswith("#")]
        made = {row[1] for row in rows}
        for folder in files.Paths().directories():
            self.assertIn(folder.as_posix(), made)
        self.assertIn(files.Paths().gate_lock.as_posix(), made)
        self.assertFalse([path for path in made if path.endswith(("gates.toml", "github-token"))])

    def test_no_delivery_unit_is_pulled_in_by_an_existing_service(self):
        for path in SYSTEMD.rglob("*"):
            if path.is_file() and "delivery" not in path.name:
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("tg-triage-delivery", text, path.name)


if __name__ == "__main__":
    unittest.main()
