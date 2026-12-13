import json
from unittest.mock import patch

from loop import transfer
from loop.contracts import ImportProblem
from loop.subjects import Answer
from tests.test_batch import CLI


def fixture(tool, prompt, cases):
    # Synthetic protocol checks only. No consent, activation or model inference.
    failed = [1] if 'against a control.' not in prompt else []
    model = 'default' if tool == 'codex' else 'claude-sonnet-5-5'
    return Answer('ok', None, model, 2, 3, 0, 0), 'PRIVATE', 7, failed


@patch('loop.transfer.validate', lambda: None)
@patch('loop.transfer.login', return_value='ok')
class Transfer(CLI):
    @patch('loop.transfer.perform', side_effect=fixture)
    def test_directions_order_budget_replay_and_unknown(self, run, login):
        result = transfer.live(self.path)
        self.assertEqual(result, transfer.replay(self.path))
        self.assertLessEqual(run.call_count, 20)
        self.assertEqual(result['requests'], run.call_count)
        self.assertEqual(result['active_bytes'], 0)
        for tool, trigger in [('claude', 'ranking-ties'), ('codex', 'interval-bounds')]:
            gate = result[tool]['gate']
            self.assertEqual(gate['pairs'], 3)
            self.assertIn(trigger, result[tool]['tip'])
            self.assertLessEqual(result[tool]['bytes'], 192)
            self.assertFalse(gate['eligible'])
        self.assertIn('unverified-model', result['codex']['gate']['reasons'])
        self.assertNotIn('PRIVATE', self.path.read_text())
        with self.assertRaises(FileExistsError):
            transfer.live(self.path)
        rows = [json.loads(s) for s in self.path.read_text().splitlines()]
        self.assertFalse(transfer.replay(self.batch(rows[:-1]))['claude']['gate']['eligible'])
        self.assertFalse(transfer.replay(self.path)['codex']['gate']['eligible'])
        rows[-1]['sha256'] = 'PRIVATE'
        with self.assertRaises(ImportProblem):
            transfer.replay(self.batch(rows))

    @patch('loop.transfer.perform', return_value=(Answer('timeout'), None, 8, None))
    def test_stop_on_error_no_retries(self, run, login):
        result = transfer.live(self.path)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(result['ms'], 8)
        self.assertEqual(result['blocked'], ['claude:timeout'])
        self.assertFalse(result['claude']['gate']['eligible'])

    @patch('loop.transfer.perform')
    def test_login_failure_never_launches(self, run, login):
        login.return_value = 'subscription-unconfirmed'
        self.assertTrue(transfer.live(self.path)['blocked'])
        run.assert_not_called()

    @patch('loop.transfer.perform', side_effect=lambda *a: (*fixture(*a)[:3], []))
    def test_no_manufactured_evidence(self, run, login):
        result = transfer.live(self.path)
        self.assertEqual(run.call_count, 8)
        for tool in ('claude', 'codex'):
            self.assertFalse(result[tool]['tip'])
            self.assertFalse(result[tool]['gate']['eligible'])

    @patch('loop.transfer.perform', side_effect=fixture)
    def test_mixed_and_bad_grades(self, run, login):
        transfer.live(self.path)
        rows = [json.loads(s) for s in self.path.read_text().splitlines()]
        rows[-1]['answer']['model'] = 'claude-sonnet-4-6'
        gate = transfer.replay(self.batch(rows))['claude']['gate']
        self.assertIn('mixed-model', gate['reasons'])
        self.assertFalse(gate['eligible'])
        for invalid in [[3, 2], [False], [0, 0], [-1], [999], 'PRIVATE']:
            rows[-1]['failed'] = invalid
            with self.assertRaises(ImportProblem):
                transfer.replay(self.batch(rows))
