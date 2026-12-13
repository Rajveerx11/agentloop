from dataclasses import replace
import unittest

from tests.test_batch import CLI

SCOPE = ('--project', 'shop', '--rule', 'test-double-submit', '--version', '1')


def pairs():
    return [dict(version=1, project='shop', rule='test-double-submit', revision=1,
                 kind='instruction-pair', task_id=task, arm=arm, retries=0, tokens=100,
                 test_outcome='passed' if task == 'one' or arm == 'candidate' else 'failed')
            for task in ('one', 'two', 'three') for arm in ('baseline', 'candidate')]


class Evaluation(CLI):
    def seed(self, demo=False):
        self.cli('ingest', 'examples/runner.jsonl', '--format', 'runner', demo=demo)
        self.cli('mine', '--project', 'shop', demo=demo)

    def test_real_contract_and_replay_lock(self):
        self.seed()
        rows = pairs()
        result = self.cli('evaluate', self.batch(rows), *SCOPE)
        self.assertTrue(result['eligible'])
        self.assertEqual(result['baseline']['cost_per_success'], 300)
        self.assertEqual(result, self.cli('evaluate', self.batch(rows[::-1]), *SCOPE))
        self.assertEqual(self.query('SELECT count(*) FROM evaluations'), [(1,)])
        rows[0]['tokens'] = 4
        self.cli('evaluate', self.batch(rows), *SCOPE, error=True)
        self.cli('ingest', self.batch([dict(v=1, repo='shop', run='b', issue='one',
                                           ok=True, fix='x', attempts=1)]), '--format', 'runner', error=True)

    def test_bad_pairs_and_wrong_scope(self):
        self.seed()
        rows = pairs()
        for invalid in [rows + rows[:1], []]:
            self.cli('evaluate', self.batch(invalid), *SCOPE, error=True)
        for change in [dict(project='other'), dict(revision=True), dict(version=2),
                       dict(test_outcome='not_run'), dict(arm='unknown'), dict(tokens=False),
                       dict(kind='simulation'), dict(retries=-1), dict(unknown=2)]:
            self.cli('evaluate', self.batch([{**rows[0], **change}, *rows[1:]]), *SCOPE, error=True)
        self.assertFalse(self.query('SELECT 1 FROM evaluations'))
        self.cli('replay', *SCOPE, error=True)
        result = self.cli('evaluate', self.batch(rows[:-1]), *SCOPE)
        self.assertIn('unpaired', result['reasons'])
        self.assertFalse(result['eligible'])

    def test_overlap_rejected(self):
        self.seed()
        rows = pairs()
        for row in rows[:2]:
            row['task_id'] = 'signup'
        result = self.cli('evaluate', self.batch(rows), *SCOPE)
        self.assertIn('overlap', result['reasons'])
        self.assertFalse(result['eligible'])

    def test_simulation_is_deterministic_and_bad_rule_regresses(self):
        self.seed(True)
        args = ('replay', *SCOPE)
        result = self.cli(*args, demo=True)
        self.assertEqual(result, self.cli(*args, demo=True))
        self.assertEqual(result['unit'], 'simulated-words')
        evidence = self.query('SELECT evidence FROM evaluations')[0][0]
        self.assertNotIn('"tokens"', evidence)
        self.assertTrue(result['eligible'], result)
        self.cli('ingest', 'examples/bad.jsonl', demo=True)
        self.cli('mine', '--project', 'shop', demo=True)
        report = self.cli('replay', '--project', 'shop', '--rule', 'dedupe-customer',
                          '--version', 1, demo=True)
        self.assertIn('regression', report['reasons'])
        self.assertFalse(report['eligible'])


class Gate(unittest.TestCase):
    def test_gates(self):
        from loop.evaluation import parse, score
        from loop.lessons import Key
        key = Key('shop', 'test-double-submit', 1)
        rows = parse(pairs(), key)
        def check(reason, sample):
            report = score(sample)
            self.assertFalse(report['eligible'])
            self.assertIn(reason, report['reasons'])
        check('insufficient', rows[:4])
        check('missing-cost', [replace(rows[0], cost=None), *rows[1:]])
        check('undefined-cost', [replace(rows[0], passed=False), *rows[1:]])
        check('cost-increase', [*rows[:-1], replace(rows[-1], cost=701)])
        check('retry-increase', [*rows[:-1], replace(rows[-1], retries=1)])
        check('regression', [rows[0], replace(rows[1], passed=False), *rows[2:]])
        check('no-gain', [replace(r, passed=True) for r in rows])
        check('code-only', [replace(r, kind='code-comparison') for r in rows])
        huge = [replace(r, cost=2**60, passed=(r.arm == 'candidate' or r.task_id != 'three'))
                for r in rows]
        check('cost-increase', [replace(r, cost=3*2**59 + 1) if r.arm == 'candidate' else r
                                for r in huge])
