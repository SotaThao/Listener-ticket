"""GĐ3 end to end over fake GitHub and Telegram."""
import unittest

from tests.delivery_support import FILE_A, Install
from tg_triage import delivery_flow as flow


class Journey(unittest.TestCase):
    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)

    def test_full_path_sends_one_reply_to_the_source_message(self):
        env = self.env
        env.enable()
        number = env.new_ticket(101)
        self.assertEqual(env.state(number), "patch_pending")
        env.approve_patch(number)
        self.assertEqual(env.state(number), "pr_pending", env.view(number)["last_command"])
        env.create_pr(number)
        self.assertEqual(env.state(number), "ci_wait", env.view(number)["last_command"])
        pr = env.view(number)["pr"][0]
        self.assertEqual(pr["files"], [FILE_A])
        self.assertIn(f"Refs #{number}", env.github.pulls[pr["number"]]["body"])
        env.github.ci(pr["number"])
        env.cycle()
        self.assertEqual(env.state(number), "merge_wait", env.view(number))
        env.command("merge", number, env.merge_payload(number))
        self.assertEqual(env.state(number), "deploy_wait", env.view(number))
        env.github.deploy(env.view(number)["pr"][0]["merge_sha"])
        env.cycle()
        view = env.view(number)
        self.assertEqual(view["state"], "reply_wait", view)
        self.assertEqual(set(view["proofs"].values()), {"pass"})
        env.send()
        env.cycle()
        self.assertNotIn("approve_send", env.view(number)["actions"])
        text = env.describe(number)
        self.assertIn("approve_send", env.view(number)["actions"], env.view(number))
        env.approve_send(number)
        self.assertEqual(env.state(number), "reply_queued", env.view(number))
        env.send()
        env.cycle()
        self.assertEqual(env.state(number), "replied", env.view(number))
        env.cycle(3)
        env.clock.advance(40)
        env.send()
        self.assertEqual(env.telegram.sent, [dict(chat=flow.GROUP, text=text, reply_to=1010, parse_mode=None,
                                                  link_preview=False)])
        self.assertEqual(len(env.github.writes("/merge")), 1)
        self.assertEqual(len(env.github.writes("^/pulls$")), 1)
        self.assertEqual(len(env.github.writes("/git/refs")), 1)


if __name__ == "__main__":
    unittest.main()
