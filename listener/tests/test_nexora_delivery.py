import unittest

from tg_triage.delivery_profiles import NEXORA, profile
from tg_triage.nexora_flow import validate_command, next_step, cell_actions

PROFILE = profile(NEXORA)
RID = 'a' * 64
SHA = 'b' * 40


class Contract(unittest.TestCase):
    def test_exact_grants(self):
        cell = dict(repo='be', target='staging', pr=42, head_sha=SHA, base_sha=SHA,
                    tree_sha=SHA, staging_release_id=None)
        for action in ('merge', 'approve_external'):
            self.assertTrue(validate_command(PROFILE, action, 7, cell))
            self.assertTrue(validate_command(PROFILE, action, 7, dict(cell, target='master', staging_release_id=RID)))
            for bad in [dict(repo='xx'), dict(target='dev'), dict(target='master'), dict(pr=True),
                        dict(pr=0), dict(head_sha=RID), dict(tree_sha=None), dict(base_sha=''),
                        dict(staging_release_id=RID), dict(actor='admin')]:
                self.assertFalse(validate_command(PROFILE, action, 7, dict(cell, **bad)))
            self.assertFalse(validate_command(PROFILE, action, True, cell))
        self.assertTrue(validate_command(PROFILE, 'execute', 7, dict(report_revision=RID)))
        self.assertFalse(validate_command(PROFILE, 'execute', None, dict(report_revision=RID)))
        self.assertFalse(validate_command(PROFILE, 'set_policy', None, dict(key='auto_merge', value=True)))
        self.assertTrue(validate_command(PROFILE, 'set_policy', None, dict(key='enabled', value=True)))
        self.assertFalse(validate_command('unknown', 'resume', None, {}))

    def test_order(self):
        cells = {(r, t): 'draft' for r in ('be', 'fe') for t in ('staging', 'master')}
        live = {}
        for target in ('staging', 'master'):
            for repo in ('be', 'fe'):
                self.assertEqual(next_step(('be', 'fe'), cells, live), (repo, target))
                cells[repo, target] = 'verified'
            self.assertEqual(next_step(('be', 'fe'), cells, live), ('live', target))
            live[target] = 'fixed'
        self.assertEqual(next_step(('be', 'fe'), cells, live), ('reply', 'master'))
        self.assertIsNone(next_step(('be', 'fe'), {}, live))
        self.assertEqual(cell_actions('merge_wait', False), ['approve_external'])
        self.assertEqual(cell_actions('merge_wait', True), ['approve_external', 'merge'])
        self.assertEqual(cell_actions('external_wait', True), [])
