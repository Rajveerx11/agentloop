from unittest.mock import patch

from loop import work, subjects
from loop.contracts import ImportProblem
from loop.store import transaction
from tests.test_batch import CLI
from tests.test_learning import FACT
from tests.test_subjects import claude, codex, done, stream


JOB = dict(project='p', trigger='interval-bounds', brief='PRIVATE find membership',
           cases=[[[1, 3, 2], True], [[1, 3, 1], False]], corrections=[None, FACT])
CODE = 'def solve(x): return x[0] <= x[2] <= x[1]'


class Work(CLI):
    def test_fetch_code_not_letters(self):
        for tool, reply in [('claude', done(claude(CODE))), ('codex', stream(codex('```python\n'+CODE+'\n```')))]:
            with patch('loop.subjects._run', return_value=reply) as run:
                answer, source = subjects.solve(tool, 'brief')
                self.assertEqual(source, CODE)
                self.assertEqual(answer.status, 'ok')
                self.assertIsNone(answer.choice)
                self.assertNotIn('letter', str(run.call_args))
                self.assertNotIn('PRIVATE', str(answer))
        rows = codex(CODE)
        rows[1]['model'] = 'gpt-5.5'
        rows[-1]['model'] = 'gpt-5.6'
        with patch('loop.subjects._run', return_value=stream(rows)):
            self.assertNotEqual(subjects.solve('codex', 'brief')[0].status, 'ok')

    @patch('loop.work.login', return_value='ok')
    @patch('loop.work.solve', return_value=(subjects.decode('claude', done(claude())), CODE))
    def test_durable_one_shot_and_private_check_capture(self, run, login):
        for task in ('one', 'two'):
            result = work.run(self.db, 'p', task, 'claude', JOB, 160)
            self.assertEqual((result['failed'], result['bytes']), ([1], 0))
            self.assertNotIn('left-endpoint', str(run.call_args))
        self.assertEqual(result['proposals'][0]['tasks'], 2)
        with self.assertRaises(ImportProblem):
            work.run(self.db, 'p', 'one', 'claude', JOB, 160)
        self.assertEqual(run.call_count, 2)
        self.assertNotIn(b'PRIVATE', self.db.read_bytes())
        self.assertNotIn(b'def solve', self.db.read_bytes())
        self.assertEqual(self.query('SELECT outcome,tokens FROM work'), [('failed', 24)]*2)
        with transaction(self.db) as db:
            self.assertFalse(work.correct(db, 'p', 'one', FACT))
        self.assertEqual(self.query('PRAGMA integrity_check'), [('ok',)])

    @patch('loop.work.login', return_value='not-logged-in')
    def test_refuse_bad_request_before_login(self, login):
        for change in [dict(project='other'), dict(cases=[]), dict(notes='PRIVATE'),
                       dict(corrections=[FACT]), dict(corrections=[None, dict(FACT, effect='PRIVATE')])]:
            with self.assertRaises(ImportProblem):
                work.run(self.db, 'p', 't', 'codex', dict(JOB, **change), 160)
        login.assert_not_called()
        with self.assertRaises(ImportProblem):
            work.run(self.db, 'p', 't', 'codex', JOB, 160)
        login.assert_called_once()

    def test_cli_requires_opt_in(self):
        with self.assertRaises(SystemExit) as error:
            work.main(['run', 'claude', '--db', str(self.db), '--project', 'p', '--task', 't'])
        self.assertEqual(error.exception.code, 2)
        self.assertFalse(self.db.exists())
