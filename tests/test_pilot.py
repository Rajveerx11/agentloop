import io
import json
from contextlib import redirect_stderr
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from loop import pilot
from loop.contracts import ROOT, ImportProblem, records
from loop.subjects import Answer


class Pilot(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.jsonl'

    @patch('loop.pilot.ask')
    @patch('loop.pilot.login', return_value='ok')
    def test_alternating_matched_replay(self, login, ask):
        ask.side_effect = [Answer('ok', letter, 'default', 20, 5, 10) for letter in 'CCABBA']
        report = pilot.live('codex', self.path)
        self.assertEqual(report, pilot.replay(self.path))
        self.assertFalse(report['active_bytes'])
        self.assertEqual(report['gate']['pairs'], 3)
        self.assertEqual(report['gate']['regressions'], 1)
        self.assertEqual(report['gate']['candidate']['cost'], 75)
        self.assertEqual(report['baseline']['read'], 30)
        self.assertFalse(report['gate']['eligible'])
        self.assertEqual(ask.call_count, 6)
        calls = [c.args[1] for c in ask.call_args_list]
        for i, j in [(1, 0), (2, 3), (5, 4)]:
            self.assertTrue(calls[j].startswith(calls[i] + '\nsqlite-write:'))
        with self.assertRaises(FileExistsError):
            pilot.live('codex', self.path)
        login.assert_called_once()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        rows = records(self.path)
        for key, value in [('task', 'unknown'), ('arm', 'baseline'), ('choice', 'PRIVATE'),
                           ('sha256', '0'), ('inputs', False), ('unknown', True)]:
            with self.subTest(key=key), self.assertRaises(ImportProblem):
                self.path.write_text(''.join(json.dumps(r) + '\n' for r in
                                             [rows[0], {**rows[1], key: value}, *rows[2:]]))
                pilot.replay(self.path)

    @patch('loop.pilot.ask')
    @patch('loop.pilot.login', return_value='subscription-unconfirmed')
    def test_stop_without_subscription(self, login, ask):
        self.assertEqual(pilot.live('claude', self.path)['blocked'], 'subscription-unconfirmed')
        ask.assert_not_called()
        self.assertEqual(pilot.replay(self.path)['attempts'], 0)

    @patch('loop.pilot.ask')
    @patch('loop.pilot.login', return_value='ok')
    def test_no_retries_or_gate_on_infrastructure_failure(self, login, ask):
        ask.side_effect = [Answer('ok', 'C', 'claude-sonnet-4-6'), Answer('timeout')]
        report = pilot.live('claude', self.path)
        self.assertEqual(ask.call_count, 2)
        self.assertEqual(report['blocked'], 'timeout')
        self.assertIsNone(report['gate'])
        self.assertIsNone(report['baseline']['tokens'])

    @patch('loop.pilot.ask')
    @patch('loop.pilot.login', return_value='ok')
    def test_no_approval_even_for_synthetic_gain(self, login, ask):
        ask.side_effect = [Answer('ok', c, 'claude-sonnet-4-6', 1, 1, 2, 3) for c in 'CCACAB']
        report = pilot.live('claude', self.path)
        self.assertTrue(report['gate']['eligible'])
        self.assertEqual(report['active_bytes'], 0)
        self.assertEqual(report['candidate']['tokens'], 21)
        self.assertEqual(report['candidate']['retries'], 0)

    @patch('loop.pilot.ask')
    @patch('loop.pilot.login', return_value='ok')
    def test_short_fresh_suite_respects_remaining_budget(self, login, ask):
        ask.side_effect = [Answer('ok', c, 'default', 20, 5, 10) for c in 'AABB']
        report = pilot.live('codex', self.path, last_two=True)
        self.assertEqual(report, pilot.replay(self.path))
        self.assertIn('insufficient', report['gate']['reasons'])
        self.assertEqual(report['gate']['pairs'], 2)
        self.assertEqual(report['gate']['baseline']['successes'], 2)
        self.assertEqual(report['gate']['candidate']['successes'], 2)
        self.assertNotIn('shm-name', self.path.read_text())
        self.assertEqual(login.call_count + ask.call_count, 5)

    @patch('loop.pilot.login')
    def test_no_implicit_live_mode(self, login):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            pilot.main(['live', 'codex', 'new'])
        login.assert_not_called()

    @patch('loop.pilot.ask')
    @patch('loop.pilot.login', return_value='ok')
    def test_unidentified_model_cannot_qualify_or_echo_arbitrary_status(self, login, ask):
        ask.side_effect = [Answer('ok', c, 'default', 20, 5, 10) for c in 'CCCABA']
        report = pilot.live('codex', self.path)
        self.assertFalse(report['gate']['eligible'])
        self.assertIn('unverified-model', report['gate']['reasons'])
        rows = records(self.path)
        for key, index in [('login', 0), ('status', 1)]:
            row = {**rows[index], key: 'private'}
            if index:
                row.update({k: None for k in ('choice', 'model', 'inputs', 'outputs', 'read')})
            self.path.write_text(''.join(json.dumps(r) + '\n' for r in rows[:index] + [row]))
            with self.assertRaises(ImportProblem):
                pilot.replay(self.path)

    @patch('loop.pilot.ask', side_effect=AssertionError)
    @patch('loop.pilot.login', side_effect=AssertionError)
    def test_recorded_live_evidence_offline(self, login, ask):
        path = ROOT / 'evidence'
        for name, pairs, tokens in [('claude', 3, (2383, 2552)), ('codex-default', 2, (31244, 31279))]:
            report = pilot.replay(path / f'phase2-{name}.jsonl')
            self.assertEqual(report['active_bytes'], 0)
            self.assertEqual(report['gate']['pairs'], pairs)
            self.assertEqual(report['gate']['regressions'], 0)
            self.assertFalse(report['gate']['eligible'])
            for arm, total in zip(pilot.ARMS, tokens):
                self.assertEqual(report[arm]['passed'], 2)
                self.assertEqual(report[arm]['tokens'], total)
        failed = pilot.replay(path / 'phase2-codex.jsonl')
        self.assertEqual(failed['blocked'], 'unsupported')
        self.assertEqual(failed['attempt_ms'], 4946)
        self.assertIsNone(failed['gate'])
