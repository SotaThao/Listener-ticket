import unittest

from tg_triage import delivery_flow, delivery_files, delivery_intake
from tg_triage.delivery_profiles import MICROBIG, NEXORA, PROFILES, TARGETS, profile


class DeliveryProfiles(unittest.TestCase):
    def test_microbig_keeps_the_folders_it_runs_with_today(self):
        item = profile(MICROBIG)
        self.assertEqual(item.project, str(delivery_flow.RID))
        self.assertEqual(item.delivery, delivery_files.ROOT)
        self.assertEqual(item.reports, delivery_intake.REVIEW_STATE)

    def test_projects_share_no_folder(self):
        folders = [path for item in PROFILES.values() for path in (item.reports, item.delivery, item.work, item.config)]
        self.assertEqual(len(folders), len(set(folders)))
        for one in folders:
            self.assertFalse(any(one in other.parents for other in folders))

    def test_every_nexora_repository_has_a_site_for_each_target(self):
        item = profile(NEXORA)
        self.assertEqual([repo.key for repo in item.repositories], ["be", "fe"])
        for repo in item.repositories:
            self.assertEqual(tuple(name for name, _ in repo.sites), TARGETS)
            self.assertTrue(all(url.startswith("https://") for _, url in repo.sites))
        self.assertEqual(item.repository("fe").site("master"), "https://nexoratouch.com")

    def test_unknown_projects_are_refused(self):
        for value in ("", "all", "microbig", 1498903305, None, ["legacy"]):
            with self.assertRaises(ValueError):
                profile(value)
        with self.assertRaises(KeyError):
            profile(NEXORA).repository("app")


if __name__ == "__main__":
    unittest.main()
