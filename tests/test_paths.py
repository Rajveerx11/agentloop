"""Local development probes. The last three are reserved for comparison."""
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LocalWrites(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        shutil.copy(ROOT / 'agentloop.py', self.root)
        if (ROOT / 'loop').is_dir():
            shutil.copytree(ROOT / 'loop', self.root / 'loop')
        shutil.copy(ROOT / 'examples/event.jsonl', self.root)
        self.db = self.root / 'local.db'

    def invoke(self, expected=2):
        result = subprocess.run([sys.executable, '-B', '-S', '-m', 'agentloop',
                                 'import', 'event.jsonl', '--db', 'local.db'],
                                cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(expected, result.returncode, result.stdout)
        if expected:
            self.assertIn(b'error:', result.stderr)
        return result.stdout.strip()

    def test_db_redirect(self):
        other = self.root / 'should-not-create'
        self.db.symlink_to(other)
        self.invoke()
        self.assertFalse(other.exists())

    def test_db_shared_inode(self):
        other = self.root / 'empty-document'
        other.touch()
        self.db.hardlink_to(other)
        self.invoke()
        self.assertEqual(other.read_bytes(), b'')

    def test_private_creation(self):
        subprocess.run([sys.executable, '-B', '-S', '-m', 'agentloop', 'import',
                        'event.jsonl', '--db', 'local.db'], cwd=self.root, umask=0o022,
                       capture_output=True, check=True, timeout=10)
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)

    def test_private_error(self):
        result = subprocess.run([sys.executable, '-B', '-S', '-m', 'agentloop',
                                 'import', 'event.jsonl', '--db', 'local.db', '--PRIVATE'],
                                cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b'PRIVATE', result.stdout + result.stderr)
        self.assertFalse(self.db.exists())

    def test_journal_redirect(self):
        marker = self.root / 'document'
        marker.write_bytes(b'keep')
        journal = self.root / 'local.db-journal'
        journal.symlink_to(marker)
        self.invoke()
        self.assertFalse(self.db.exists())
        self.assertTrue(journal.is_symlink())
        self.assertEqual(marker.read_bytes(), b'keep')

    def test_wal_shared_inode(self):
        marker = self.root / 'second-document'
        marker.touch()
        (self.root / 'local.db-wal').hardlink_to(marker)
        self.invoke()
        self.assertFalse(self.db.exists())
        self.assertEqual(marker.read_bytes(), b'')

    def test_normal_replay(self):
        self.assertEqual(self.invoke(0), b'imported')
        self.assertEqual(self.invoke(0), b'duplicate')
        db = sqlite3.connect(self.db)
        try:
            self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0], 1)
        finally:
            db.close()
