from pathlib import Path
import tempfile
import unittest

from loop import daily
from loop.lessons import Key, show
from loop.receipts import status
from loop.store import transaction


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=daily.ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.projects = self.root / 'Projects'
        self.app = self.projects / 'app'
        self.other = self.projects / 'other'
        self.sub = self.app / 'sub'
        for folder in self.sub, self.other:
            folder.mkdir(parents=True)
        self.project = daily.key(self.app)
        self.path = self.root / (self.project + '.db')

    def event(self, name='UserPromptSubmit', session='PRIVATE', source='codex', cwd=None, **data):
        event = dict(hook_event_name=name, session_id=session, cwd=str(cwd or self.app), **data)
        self.assertIsNone(daily.handle(event, source, self.projects, self.root))

    def report(self):
        return status(self.path, self.project, True)


class Links(Project):
    def check(self, call, code, cmd='pytest test_empty_input.py', **kw):
        self.event('PostToolUse', tool_name='Bash', tool_input=dict(command=cmd), tool_use_id=call,
                   tool_response=dict(exit_code=code, stdout='PRIVATE'), **kw)

    def edit(self, path='empty_input.py', success=True, **kw):
        self.event('PostToolUse', tool_name='Edit', tool_input=dict(file_path=path, new_string='PRIVATE'),
                   tool_use_id='PRIVATE-edit', tool_response=dict(success=success), **kw)

    def test_scoped_chain_is_provenance_not_extra_support(self):
        for session in ['one', 'two']:
            for _ in range(2):
                self.check('f', 1, session=session)
                self.event(prompt='Empty input must be handled.', session=session)
                self.edit(session=session)
                self.check('p', 0, session=session)
            if session == 'one':
                self.assertFalse(self.report()['proposals'])
        row = self.report()['harnesses']['codex']
        self.assertEqual(row['corroborated'], 2)
        self.assertEqual(row['checks']['recoveries'], 2)
        with transaction(self.path) as db:
            evidence = show(db, Key(self.project, 'derived-input-empty', 1))['evidence']
            self.assertEqual(len(evidence), 2)
            for item in evidence:
                self.assertEqual(item['outcome'], 'not_run')
                self.assertLess(item['recheck']['failed'], item['recheck']['passed'])
            self.assertEqual(db.execute('SELECT count(*) FROM evaluations').fetchone()[0], 0)
        self.assertNotIn(b'PRIVATE', self.path.read_bytes())

    def test_named_test_selector_must_match_module_and_full_operands(self):
        for session, command, filename, prompt, expected in (
                ('a', 'pytest -q tests/test_billing.py::test_empty_input', 'billing.py', 'You missed empty input.', 1),
                ('b', 'python -m unittest test_csv.Parser.test_empty_input', 'csv.py', 'You missed empty input.', 2),
                ('c', 'pytest test_billing.py::test_empty_input', 'other.py', 'You missed empty input.', 2),
                ('d', 'pytest test_empty_input.py', 'empty_input.py', 'Correction: input empty reject item.', 2)):
            self.check('f', 1, command, session=session)
            self.event(prompt=prompt, session=session)
            self.edit(filename, session=session)
            self.check('p', 0, command, session=session)
            self.assertEqual(self.report()['harnesses']['codex']['corroborated'], expected)
        self.assertNotIn(b'billing', self.path.read_bytes())
        self.assertNotIn(b'csv.py', self.path.read_bytes())

    def test_incomplete_unrelated_and_ambiguous_sequences(self):
        for case in ('retry', 'no-edit', 'no-correction', 'unrelated', 'failed-edit', 'wrong-file', 'other-source',
                     'other-project', 'other-dir', 'other-session', 'unknown', 'other-test', 'stop', 'expired',
                     'test-edit', 'replayed-edit', 'tool-error', 'intervening', 'generic'):
            cmd = 'pytest' if case == 'generic' else 'pytest test_empty_input.py'
            if case == 'replayed-edit':
                self.edit(session=case)
            self.check('fail', 127 if case == 'tool-error' else 1, cmd, session=case)
            if case not in ('retry', 'no-correction'):
                self.event(session=case, prompt='The report lacks citations.' if case == 'unrelated'
                           else 'You skipped empty input.')
            if case not in ('retry', 'no-edit'):
                self.edit({'wrong-file': 'other.py', 'test-edit': 'test_empty_input.py'}.get(case, 'empty_input.py'),
                          case != 'failed-edit', session='x' if case == 'other-session' else case,
                          source='claude' if case == 'other-source' else 'codex',
                          cwd={'other-project': self.other, 'other-dir': self.sub}.get(case))
            if case == 'stop':
                self.event('Stop', session=case)
            if case == 'expired':
                with transaction(self.path) as db:
                    db.execute('UPDATE hook_pending SET started=0')
            if case == 'intervening':
                self.event(session=case, prompt='Switch tasks')
            self.check('pass', None if case == 'unknown' else 0,
                       'pytest test_empty_input_more.py' if case == 'other-test' else cmd, session=case)
            self.assertEqual(self.report()['harnesses']['codex']['corroborated'], 0, case)
