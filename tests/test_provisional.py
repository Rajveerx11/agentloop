from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from loop.contracts import ImportProblem
from loop.holdouts import score, SUITES
from loop.lessons import Key
from loop.release import active, approve, set_activation_mode
from loop.store import transaction
from tests.test_links import Project


class Provisional(Project):
    def test_all_suites_have_independent_controls_and_reject_overmatching(self):
        for trigger, edge, obj in SUITES:
            effect = {'overflow': 'reject', 'duplicate': 'keep-first'}.get(edge, 'include')
            fact = trigger, edge, obj, effect
            with self.subTest(trigger=trigger):
                result = score(fact)
                assert result is not None
                positive, negative, misses, false_positives = result
                self.assertGreaterEqual(min(positive, negative), 2)
                self.assertEqual((misses, false_positives), (0, 0))
                with patch('loop.holdouts.matches', return_value=True):
                    overbroad = score(fact)
                    assert overbroad is not None
                    self.assertGreater(overbroad[3], 0)

    def pair(self, text):
        for session in ('first', 'second', 'second'):
            self.event(session=session, prompt=text)

    def results(self):
        return self.report()['offline']

    def test_positive_negative_and_unsupported_are_not_release_trials(self):
        with transaction(self.path) as db:
            set_activation_mode(db, self.project, 'auto')
        self.pair('You skipped empty input.')
        self.pair('The outreach draft lacks a CTA.')
        self.pair('Correction: queue overflow discard item.')
        self.pair('Correction: ranking ties top-tie keep-last winner.')
        rows = {r['rule']: r for r in self.results()}
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows['derived-ranking-ties']['state'], 'unsupported')
        self.assertEqual(rows['derived-ranking-ties']['positives'], 0)
        self.assertEqual(rows['derived-queue-overflow']['state'], 'failed')
        for name in ('derived-input-empty', 'derived-outreach-cta'):
            row = rows[name]
            self.assertEqual(row['state'], 'passed')
            self.assertGreaterEqual(row['positives'], 2)
            self.assertGreaterEqual(row['negatives'], 2)
            self.assertEqual(row['misses'] + row['false_positives'], 0)
        self.event(prompt='Handle empty input in parser')
        with transaction(self.path) as db:
            for row in rows.values():
                self.assertFalse(row['eligible'])
                self.assertEqual(row['kind'], 'provisional')
                self.assertIsNone(active(db, self.project, row['rule']))
                with self.assertRaisesRegex(ImportProblem, 'evaluation required'):
                    approve(db, Key(self.project, row['rule'], 1), 'reviewer', 'APPROVE')
            for table in ('evaluations', 'reserved'):
                self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)

    def test_bounded_retry_concurrency_and_no_raw_failure(self):
        self.event(session='a', prompt='The report needs citations.')
        with patch('loop.provisional.run', side_effect=RuntimeError('PRIVATE')):
            self.event(session='b', prompt='Reports must include citations.')
            self.assertEqual(self.results()[0]['state'], 'pending')
            self.assertEqual(self.results()[0]['attempts'], 1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: self.event('Stop'), range(8)))
        row, = self.results()
        self.assertEqual((row['attempts'], row['state']), (2, 'passed'))
        self.assertNotIn(b'PRIVATE', self.path.read_bytes())
        self.event(session='b', prompt='Never include citations in the report.')
        self.assertEqual(self.results()[0]['state'], 'contradicted')

    def test_poison_case_stops_and_other_job_completes(self):
        with patch('loop.provisional.run', side_effect=RuntimeError('PRIVATE')) as runner:
            self.pair('The report needs citations.')
            self.event('Stop')
            self.event('Stop')
            self.assertEqual(runner.call_count, 3)
        self.pair('The PRD needs acceptance criteria.')
        self.assertEqual([r['state'] for r in self.results()], ['error', 'passed'])
        self.assertEqual(self.report()['harnesses']['codex']['errors'], 0)

    def test_missing_fixture_and_multiple_operands_do_not_borrow(self):
        self.pair('Reports must include citations.')
        self.pair('Correction: report sources empty include case.')
        old, new = self.results()
        self.assertEqual(old['state'], 'superseded')
        self.assertEqual(new['state'], 'unsupported')
        self.assertEqual(new['version'], 2)
        self.assertFalse(new['eligible'])
