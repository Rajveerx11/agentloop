from concurrent.futures import ThreadPoolExecutor

from loop.lessons import Key, show
from loop.links import digest
from loop.store import transaction
from tests.test_links import Project


class Candidates(Project):
    def test_concurrent_rephrasing_and_conflicting_revision(self):
        def send(i):
            self.event(session=str(i % 2), prompt=('Reports must include sources.' if i < 4
                                                  else 'This report still lacks citations.'))
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(send, range(8)))
        key = Key(self.project, 'derived-report-sources', 1)
        self.assertEqual(self.report()['proposals'], [key[1:]])
        with transaction(self.path) as db:
            view = show(db, key)
            self.assertTrue(view['supported'])
            self.assertEqual(len(view['evidence']), 2)
        for session in ('0', '0', '2'):
            self.event(session=session, prompt='Never include citations in the report.')
            with transaction(self.path) as db:
                current = show(db, key)
                self.assertFalse(current['supported'])
                self.assertEqual(current['evidence'], view['evidence'])
        self.assertEqual(self.report()['proposals'], [key[1:]])
        self.assertEqual(self.report()['harnesses']['codex']['errors'], 0)
        self.assertEqual(self.report()['harnesses']['codex']['duplicates'], 7)

    def test_no_import_side_effect_or_reuse_of_heldout_identity(self):
        task = 'feedback-' + digest(self.project, 'codex', 'PRIVATE', 'input-empty', 'empty', 'case')[:32]
        with transaction(self.path) as db:
            for i in ('a', 'b'):
                db.execute('INSERT INTO events VALUES (1,?,?,?,?,?,?,0,NULL)',
                           (self.project, 'runner', i, i, 'failed', 'test-double-submit'))
        self.event(prompt='Reports must include citations.')
        self.assertFalse(self.report()['proposals'])
        self.event(prompt='Reports must include citations.', session='second')
        with transaction(self.path) as db:
            db.execute('INSERT INTO reserved VALUES(?,?,?,?,?)',
                       (self.project, task, 'derived-report-sources', 1, 'evaluation'))
        self.event(prompt='You missed empty input.')
        self.assertEqual(self.report()['counts']['corrections'], 2)
        self.assertEqual(self.report()['harnesses']['codex']['errors'], 1)
