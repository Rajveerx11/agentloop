from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys

from tests.test_batch import CLI, ROOT
from tests.test_evaluation import SCOPE, pairs

SIM = ('--reviewer', 'simulation', '--confirm', 'SIMULATE')
BACK = ('--reviewer', 'simulation', '--confirm', 'ROLLBACK')
TIPS = ('tips', '--project', 'shop', '--source', 'other-agent', '--trigger', 'order-form')
OBS = ('--task', 'post-one', '--source', 'other-agent', '--outcome', 'failed', '--retries', 1)


class Release(CLI):
    def test_runnable_demo(self):
        result = subprocess.check_output([sys.executable, '-B', '-S', 'examples/demo.py'],
                                         cwd=ROOT, timeout=30)
        summary = json.loads(result)
        self.assertTrue(summary['simulation'])
        self.assertIn('regression', summary['bad']['reasons'])
        self.assertFalse(summary['rolled_back']['versions'])
        self.assertEqual(summary['retrieved']['versions'],
                         [{'rule': 'test-double-submit', 'version': 1}])

    def demo(self, *args, **kwargs):
        return self.cli(*args, demo=True, **kwargs)

    def setup_version(self, fmt='runner'):
        self.demo('ingest', f'examples/{fmt}.jsonl', '--format', fmt)
        self.demo('mine', '--project', 'shop')

    def tips(self, n=500):
        return self.demo(*TIPS, '--budget', n)['text']

    def test_cold_cross_agent_and_rollback(self):
        self.setup_version()
        self.assertFalse(self.tips())
        self.demo('approve', *SCOPE, *SIM, error=True)
        self.demo('replay', *SCOPE)
        self.assertFalse(self.tips())
        self.demo('approve', *SCOPE, error=True)
        self.demo('approve', *SCOPE, '--reviewer', 'simulation', '--confirm', 'APPROVE', error=True)
        self.demo('approve', *SCOPE, *SIM)
        text = self.tips()
        self.assertIn('request ID', text)
        for forbidden in ('checkout', 'runner', 'signup', 'simulation'):
            self.assertNotIn(forbidden, text)
        size = len(text.encode())
        self.assertEqual(text, self.tips(size))
        self.assertFalse(self.tips(size - 1))
        self.assertFalse(self.tips(0))
        self.demo(*TIPS, '--budget', -1, error=True)
        for project, trigger in [('elsewhere', 'order-form'), ('shop', 'other')]:
            self.assertFalse(self.demo('tips', '--project', project, '--trigger', trigger,
                                       '--source', 'third', '--budget', 500)['text'])
        self.setup_version('review')
        second = (*SCOPE[:-1], 2)
        self.demo('replay', *second)
        self.demo('approve', *second, *SIM)
        self.assertEqual(self.demo(*TIPS, '--budget', size)['versions'][0]['version'], 2)
        self.demo('rollback', *SCOPE, *BACK, error=True)
        self.demo('observe', *SCOPE, *OBS, error=True)
        result = self.demo('observe', *second, *OBS)
        self.assertIn('quality-drop', result['alerts'])
        self.assertIn('missing-cost', result['alerts'])
        self.assertEqual(result, self.demo('observe', *second, *OBS))
        self.demo('observe', *second, *OBS, '--words', 4, error=True)
        self.assertEqual(result, self.demo('status', *second))
        self.assertEqual(self.demo('rollback', *second, *BACK)['active'], 1)
        self.assertEqual(self.tips(), text)
        self.demo('approve', *second, *SIM, error=True)
        self.assertIsNone(self.demo('rollback', *SCOPE, *BACK)['active'])
        self.assertFalse(self.tips())
        history = self.demo('audit', '--project', 'shop')['history']
        self.assertEqual([x['kind'] for x in history],
                         ['proposed', 'eligible', 'approved'] * 2 + ['observed', 'rollback', 'rollback'])
        self.assertEqual(self.query('PRAGMA integrity_check'), [('ok',)])
        self.assertFalse(self.query('PRAGMA foreign_key_check'))

    def test_prevent_simulation_in_personal_database(self):
        self.cli('ingest', 'examples/runner.jsonl', '--format', 'runner')
        self.cli('mine', '--project', 'shop')
        self.cli('evaluate', self.batch(pairs()), *SCOPE)
        self.cli('approve', *SCOPE, *SIM, error=True)
        self.cli('approve', *SCOPE, '--reviewer', 'test', '--confirm', 'APPROVE', error=True)
        self.assertFalse(self.cli(*TIPS, '--budget', 500)['text'])

    def test_blocked_never_overwrites_live_and_monitor_cost(self):
        self.setup_version()
        self.demo('replay', *SCOPE)
        self.demo('approve', *SCOPE, *SIM)
        self.demo('ingest', 'examples/bad.jsonl')
        self.demo('mine', '--project', 'shop')
        bad = ('--project', 'shop', '--rule', 'dedupe-customer', '--version', 1)
        self.demo('replay', *bad)
        self.demo('approve', *bad, *SIM, error=True)
        self.assertIn('request ID', self.tips())
        self.demo('observe', *SCOPE, *OBS, '--words', 10)
        result = self.demo('observe', *SCOPE, '--task', 'two', '--source', 'second',
                           '--outcome', 'passed', '--retries', 0, '--words', 900)
        self.assertIn('cost-increase', result['alerts'])
        self.assertEqual(result['observed']['cost_per_success'], 910)
        self.assertIn('retry-increase', result['alerts'])
        for task in ('signup', 'sim-ab'):
            self.demo('observe', *SCOPE, '--task', task, *OBS[2:], error=True)

    def test_concurrent_activation_once(self):
        self.setup_version()
        self.demo('replay', *SCOPE)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.demo('approve', *SCOPE, *SIM), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.query("SELECT COUNT(*) FROM audit WHERE kind='approved'"), [(1,)])
