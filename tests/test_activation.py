import tempfile
import unittest
from pathlib import Path
from loop.contracts import ROOT, ImportProblem
from loop.evaluation import evaluate, parse
from loop.lessons import Key, history, mine
from loop.release import activation_mode, set_activation_mode, active, rollback
from loop.store import transaction
from tests.test_evaluation import pairs


class Activation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.db'
        self.key = Key('shop', 'test-double-submit', 1)
        with transaction(self.path) as db:
            for i in ('a', 'b'):
                db.execute('INSERT INTO events VALUES (1,?,?,?,?,?,?,0,NULL)',
                           ('shop', 'runner', i, i, 'failed', self.key.rule))
            mine(db, 'shop')

    def test_default_manual_and_no_retroactive_activation(self):
        with transaction(self.path) as db:
            self.assertEqual(activation_mode(db,'shop'), 'manual')
            trials = parse(pairs(),self.key)
            self.assertTrue(evaluate(db,self.key,trials)['eligible'])
            set_activation_mode(db,'shop','auto')
            evaluate(db,self.key,trials)
            self.assertIsNone(active(db,'shop',self.key.rule))

    def test_opt_in_persisted_and_rollback_sticks(self):
        with transaction(self.path) as db:
            set_activation_mode(db,'shop','auto')
        with transaction(self.path) as db:
            self.assertEqual(activation_mode(db,'other'), 'manual')
            trials = parse(pairs(),self.key)
            evaluate(db,self.key,trials)
            self.assertEqual(active(db,'shop',self.key.rule),1)
            self.assertEqual(history(db,'shop')[-1]['detail']['method'],'auto')
            rollback(db,self.key,'owner','ROLLBACK')
            evaluate(db,self.key,trials)
            self.assertIsNone(active(db,'shop',self.key.rule))

    def test_blocked(self):
        with transaction(self.path) as db:
            set_activation_mode(db,'shop','auto')
            rows = pairs()
            rows[0].pop('tokens')
            self.assertFalse(evaluate(db,self.key,parse(rows,self.key))['eligible'])
            self.assertIsNone(active(db,'shop',self.key.rule))

    def test_disable_and_reject_demo(self):
        with transaction(self.path) as db:
            set_activation_mode(db,'shop','auto')
            set_activation_mode(db,'shop','manual')
            evaluate(db,self.key,parse(pairs(),self.key))
            self.assertIsNone(active(db,'shop',self.key.rule))
        with transaction(self.path.with_name('demo.db'),demo=True) as db:
            with self.assertRaises(ImportProblem):
                set_activation_mode(db,'shop','auto')
