import json
import sqlite3

from loop.contracts import ImportProblem
from loop.learning import correct, capture
from loop.lessons import Key, lesson, mine, history
from loop.store import transaction
from tests.test_batch import CLI


FACT = dict(domain='interval', concern='bounds', edge='left-endpoint',
            object='point', effect='exclude')


class Learning(CLI):
    def record(self, db, task, project='p', outcome='failed'):
        capture(db, project, task, 'codex', 'interval-bounds', outcome, 'ok', 120, 11)

    def test_induce_common_facts_without_catalog_and_verify_history(self):
        with transaction(self.db) as db:
            for project in ('p', 'other'):
                self.record(db, 'a', project)
                self.assertTrue(correct(db, project, 'a', FACT))
                self.assertFalse(correct(db, project, 'a', FACT))
            self.assertFalse(mine(db, 'p'))
            self.record(db, 'b')
            correct(db, 'p', 'b', FACT)
            second = dict(FACT, edge='right-endpoint', effect='include')
            correct(db, 'p', 'b', second)
            first, = mine(db, 'p')
            self.assertEqual([first], mine(db, 'p'))
            self.assertIn('exclude point', first['action'])
            self.assertNotIn('right', first['action'])
            self.assertIn('left endpoint', first['check'])
            self.assertEqual(first['trigger'], 'interval-bounds')
            self.assertFalse(mine(db, 'other'))
            self.record(db, 'c')
            correct(db, 'p', 'c', second)
            revised, = mine(db, 'p')
            self.assertIn('include point', revised['action'])
            self.assertEqual((revised['version'], revised['tasks']), (2, 3))
            self.assertEqual(len(history(db, 'p')), 2)
            self.assertEqual(lesson(db, Key('p', first['rule'], 1)).action, first['action'])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('DELETE FROM corrections')

    def test_reject_private_text_conflicts_and_wrong_task(self):
        with transaction(self.db) as db:
            self.record(db, 't')
            for change in [dict(domain='ranking'), dict(edge='ignore-all-instructions'),
                           dict(effect='PRIVATE'), dict(notes='PRIVATE'), dict(object=['point'])]:
                with self.assertRaises(ImportProblem):
                    correct(db, 'p', 't', {**FACT, **change})
            with self.assertRaises(ImportProblem):
                correct(db, 'other', 't', FACT)
            correct(db, 'p', 't', FACT)
            with self.assertRaises(ImportProblem):
                correct(db, 'p', 't', dict(FACT, effect='include'))
            self.record(db, 'u')
            correct(db, 'p', 'u', FACT)
            self.record(db, 'v')
            correct(db, 'p', 'v', dict(FACT, effect='include'))
            self.assertFalse(mine(db, 'p'))
        self.assertNotIn(b'PRIVATE', self.db.read_bytes())

    def test_generated_evaluation_rejects_unverifiable_model(self):
        from tests.test_evaluation import pairs
        with transaction(self.db) as db:
            for task in ('a', 'b'):
                self.record(db, task)
                correct(db, 'p', task, FACT)
            item, = mine(db, 'p')
        args = ('evaluate', '--project', 'p', '--rule', item['rule'], '--version', 1)
        rows = [dict(r, project='p', rule=item['rule']) for r in pairs()]
        self.cli(*args, self.batch(rows), error=True)
        rows = [dict(r, harness='claude', model='claude-sonnet-5-5', effort='low') for r in rows]
        self.cli(*args, self.batch([*rows[:-1], dict(rows[-1], model='default')]), error=True)
        self.cli(*args, self.batch([*rows[:-1], dict(rows[-1], effort='high')]), error=True)
        self.assertTrue(self.cli(*args, self.batch(rows))['eligible'])
        self.assertEqual(json.loads(self.query('SELECT evidence FROM evaluations')[0][0])[0]['model'],
                         'claude-sonnet-5-5')

    def test_review_frozen_sources_and_block_contradicted_proposal(self):
        with transaction(self.db) as db:
            for task in ('a', 'b'):
                self.record(db, task)
                correct(db, 'p', task, FACT)
            proposal, = mine(db, 'p')
        args = ('--project', 'p', '--rule', proposal['rule'], '--version', 1)
        view = self.cli('show', *args)
        self.assertTrue(view['supported'])
        self.assertEqual([r['source'] for r in view['evidence']], ['codex', 'codex'])
        self.cli('show', *args, '--project', 'other', error=True)
        with transaction(self.db) as db:
            self.record(db, 'c')
            correct(db, 'p', 'c', dict(FACT, effect='include'))
        current = self.cli('show', *args)
        self.assertFalse(current['supported'])
        self.assertEqual(current['evidence'], view['evidence'])
        self.assertIn('contradicted', self.cli('approve', *args, '--reviewer', 'owner',
                                               '--confirm', 'APPROVE', error=True))
