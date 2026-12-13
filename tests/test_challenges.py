import tempfile
import unittest
from pathlib import Path

from loop.challenges import CASES, candidate, prompt, verify
from loop.contracts import ROOT, ImportProblem, records
from loop.lessons import Key
from loop.release import tips
from loop.store import _database_path, transaction


class Challenges(unittest.TestCase):
    def test_checkout_refuses_both_aliases_before_creation(self):
        for suffix in ('-shm', '-wal'):
            with tempfile.TemporaryDirectory(dir=ROOT) as folder:
                db = Path(folder) / 'ledger.v2.db'
                marker = db.with_name('document')
                marker.write_bytes(b'keep')
                db.with_name(db.name + suffix).symlink_to(marker)
                with self.assertRaises(ImportProblem):
                    _database_path(db)
                self.assertFalse(db.exists())
                self.assertEqual(marker.read_bytes(), b'keep')

    def test_independent_patch_oracles(self):
        prior = {r['task_id'] for name in ('discovery', 'comparison')
                 for r in records(ROOT / 'evidence' / (name + '.jsonl'))}
        self.assertFalse(prior.intersection(CASES))
        self.assertEqual(verify(), {'shm-name': 'C', 'wal-alias': 'A', 'preflight': 'B'})

    def test_scoped_candidate_only(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder, transaction(Path(folder) / 'db') as db:
            text = candidate(db)
            self.assertIn('Reject linked database', text)
            self.assertLessEqual(len(text.encode()), 128)
            self.assertNotIn('db_redirect', text)
            for project, trigger in [('elsewhere', 'sqlite-write'), ('agentloop', 'other')]:
                with self.assertRaises(ImportProblem):
                    candidate(db, Key(project, 'guard-local-db', 1), trigger)
            self.assertEqual(tips(db, 'agentloop', 'sqlite-write', 'claude', 128)['text'], '')
            for task in CASES:
                base = prompt(task, '')
                self.assertEqual(prompt(task, text), base + '\n' + text)
                self.assertNotIn(text, base)
                self.assertIn('A:', base)
                self.assertIn('B:', base)
                self.assertIn('C:', base)
                self.assertNotIn(str(ROOT), base)
