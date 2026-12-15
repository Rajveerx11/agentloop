import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from loop import daily
from loop.receipts import status
from loop.store import transaction


class Daily(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=daily.ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.projects = self.root / 'Projects'
        self.a = self.projects / 'app'
        self.b = self.projects / 'other'
        for p in [self.a, self.b, self.a / 'src']:
            p.mkdir(parents=True)
        self.data = self.root / 'private'
        self.data.mkdir()

    def event(self, path, msg, source='claude', session='private-session'):
        return daily.handle({'cwd':str(path), 'hook_event_name':'UserPromptSubmit',
                             'session_id':session, 'prompt':msg}, source, self.projects, self.data)

    def test_scope(self):
        (self.projects / 'escape').symlink_to(self.root)
        for p in (self.root, self.projects, self.projects / 'escape'):
            self.assertIsNone(self.event(p, 'queue'))
        self.assertEqual(list(self.data.iterdir()), [])
        self.event(self.a, 'private-message')
        self.event(self.a / 'src', 'private-message')
        self.assertEqual(len(list(self.data.glob('*.db'))), 1)
        self.event(self.b, 'private-message')
        self.assertEqual(len(list(self.data.glob('*.db'))), 2)
        for p in self.data.glob('*.db'):
            self.assertNotIn(b'private-message', p.read_bytes())
            self.assertNotIn(b'private-session', p.read_bytes())

    def test_repeated_correction_not_activated(self):
        msg = 'Correction: on queue overflow reject the item.'
        for session in ('a','a','b'):
            self.assertIsNone(self.event(self.a,msg,session=session))
        with transaction(next(self.data.glob('*.db'))) as db:
            self.assertEqual(db.execute('select count(*) from corrections').fetchone()[0],2)
            self.assertEqual(db.execute('select count(*) from lessons').fetchone()[0],1)
        self.assertIsNone(self.event(self.a,'Fix queue overflow','codex'))
        with patch.object(daily, 'tips', return_value={'text':'Approved note'}):
            self.assertIn('Approved note', json.dumps(self.event(self.a,'Fix queue overflow','codex')))
            for cwd, text in [(self.root, f'Fix queue overflow in {self.a}'),
                              (self.a, f'Fix queue overflow in {self.b}'),
                              (self.a, 'Fix queue overflow in ../other'),
                              (self.a, 'agentloop doctor queue overflow')]:
                self.assertIsNone(self.event(cwd, text, 'codex'))
        path = next(self.data.glob('*.db'))
        receipt = status(path, path.stem, False)['harnesses']['codex']
        self.assertEqual((receipt['tips'], receipt['tip_bytes']), (1, len('Approved note')))
        self.assertIsNone(self.event(self.b,'Fix queue overflow'))

    def test_no_inferred_correction(self):
        self.event(self.a,'Maybe reject on overflow?')
        with transaction(next(self.data.glob('*.db'))) as db:
            self.assertEqual(db.execute('select count(*) from corrections').fetchone()[0],0)

    def test_partial_failure_records_only_error_then_retry_succeeds(self):
        with patch.object(daily, 'mine', side_effect=RuntimeError('PRIVATE')):
            self.event(self.a, 'The PRD lacks success metrics.')
        path = next(self.data.glob('*.db'))
        row = status(path, path.stem, True)
        self.assertFalse(any(row['counts'].values()))
        self.assertEqual(row['harnesses']['claude']['last_errors'], {'UserPromptSubmit': 'processing'})
        self.event(self.a, 'The PRD lacks success metrics.')
        self.assertEqual(status(path, path.stem, False)['counts']['corrections'], 1)
        self.assertNotIn(b'PRIVATE', path.read_bytes())
