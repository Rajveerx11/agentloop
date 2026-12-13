import json
import subprocess
import sys
from unittest.mock import patch

from loop import work
from loop.contracts import ROOT, ImportProblem, records
from loop.store import transaction
from tests.test_batch import CLI
from tests.test_release import SCOPE, SIM, BACK
from loop.subjects import Answer


class Workflow(CLI):
    def test_frozen_live_replay(self):
        from loop.transfer import replay
        report = replay(ROOT / 'evidence/phase3.jsonl')
        self.assertEqual((report['requests'], report['active_bytes']), (18, 0))
        for tool, expected in [('claude', 3), ('codex', 2)]:
            self.assertEqual(report[tool]['candidate']['passed'], expected)
            self.assertEqual(report[tool]['baseline']['passed'], 0)
            self.assertFalse(report[tool]['gate']['eligible'])

    @patch('loop.work.login', return_value='ok')
    @patch('loop.work.solve', return_value=(Answer('ok', model='claude-sonnet-4-6'),
                                            'def solve(x): return x[1][-x[0]:]'))
    def test_check_indices_survive_and_explicit_correction(self, run, login):
        data, = records(ROOT / 'examples/queue.jsonl')
        fact = data.pop('corrections')[1]
        work.run(self.db, 'dispatch', 'q', 'claude', data, 100)
        args = [sys.executable, '-B', '-S', '-m', 'loop.work']
        flags = ['--db', str(self.db), '--project', 'dispatch', '--task', 'q']
        item = json.loads(subprocess.check_output([*args, 'inspect', *flags]))
        self.assertEqual(item['failed'], [1])
        self.assertEqual(item['model'], 'claude-sonnet-4-6')
        for added in (True, False):
            output = subprocess.check_output([*args, 'correct', *flags], input=json.dumps(fact).encode())
            self.assertIs(json.loads(output)['added'], added)
        with self.assertRaises(ImportProblem):
            work.run(self.db, 'dispatch', 'q', 'claude', data, 100)
        self.assertEqual(run.call_count, 1)

    def test_budget_includes_separator_and_demo_rollback(self):
        # Existing separate demo simulation; no personal approvals or live launches.
        self.cli('ingest', 'examples/runner.jsonl', '--format', 'runner', demo=True)
        self.cli('mine', '--project', 'shop', demo=True)
        self.cli('replay', *SCOPE, demo=True)
        self.cli('approve', *SCOPE, *SIM, demo=True)
        with transaction(self.db, demo=True) as db:
            text, key = work.select(db, 'shop', 'codex', 'order-form', 192)
            self.assertEqual(key.version, 1)
            self.assertTrue(text.startswith('\n'))
            for project, trigger, budget in [('shop', 'order-form', len(text.encode())-1),
                                             ('other', 'order-form', 192), ('shop', 'other', 192)]:
                self.assertEqual(work.select(db, project, 'codex', trigger, budget), ('', None))
        self.cli('rollback', *SCOPE, *BACK, demo=True)
        with transaction(self.db, demo=True) as db:
            self.assertEqual(work.select(db, 'shop', 'codex', 'order-form', 192), ('', None))
