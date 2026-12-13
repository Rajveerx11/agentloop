import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]


class CLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'loop.db'
        self.path = self.db.with_suffix('.jsonl')

    def cli(self, *args, error=False, demo=False):
        command = [sys.executable, '-B', '-S', '-m', 'agentloop', *map(str, args),
                   '--db', str(self.db)]
        if demo:
            command.append('--demo')
        response = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL,
                                  cwd=ROOT, timeout=10)
        self.assertNotIn(b'Traceback', response.stderr)
        self.assertNotIn(b'PRIVATE', response.stderr + response.stdout)
        self.assertEqual(response.returncode, 2 if error else 0, response.stderr)
        if error:
            return response.stderr.decode()
        return json.loads(response.stdout)

    def batch(self, rows):
        self.path.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        return self.path

    def query(self, statement):
        with closing(sqlite3.connect(self.db)) as con:
            return con.execute(statement).fetchall()


class Batch(CLI):
    def test_legacy_global_db_option(self):
        for option, expected in [(['--db', self.db], b'imported'),
                                 ([f'--db={self.db}'], b'duplicate')]:
            result = subprocess.run([sys.executable, '-B', '-S', '-m', 'agentloop', *option,
                                     'import', 'examples/event.jsonl'], cwd=ROOT,
                                    capture_output=True, timeout=10)
            self.assertEqual(result.stdout.strip(), expected, result.stderr)

    def test_future_schema_refused_without_changes(self):
        self.cli('ingest', 'examples/event.jsonl')
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('PRAGMA user_version=900')
        before = self.db.read_bytes()
        self.cli('mine', '--project', 'demo', error=True)
        self.assertEqual(self.db.read_bytes(), before)

    def test_adapters_and_atomic_replay(self):
        for fmt in ('runner', 'review'):
            args = ('ingest', f'examples/{fmt}.jsonl', '--format', fmt)
            self.assertEqual(self.cli(*args)['inserted'], 2)
            self.assertEqual(self.cli(*args)['duplicates'], 2)
        self.assertEqual(self.query('SELECT DISTINCT source FROM events ORDER BY source'),
                         [('review',), ('runner',)])
        self.assertNotIn(b'PRIVATE', self.db.read_bytes())
        self.assertIn('mode', self.cli(*args, demo=True, error=True))
        self.assertEqual(self.query('SELECT count(*) FROM events'), [(4,)])
        self.assertEqual(self.query('SELECT task_id,retries,tokens FROM events ORDER BY source,event_id'),
                         [('checkout', 0, None), ('refund', 1, None),
                          ('checkout', 1, None), ('signup', 0, None)])

    def test_no_prefix_and_no_unknown_fields(self):
        event = json.loads((ROOT / 'examples/event.jsonl').read_text())
        for change in [dict(tokens=-1), dict(unknown='PRIVATE')]:
            self.cli('ingest', self.batch([event, {**event, **change}]), error=True)
            self.assertFalse(self.db.exists())
        self.cli('ingest', self.batch([event]))
        self.cli('ingest', self.batch([{**event, 'event_id': 'two'},
                                       {**event, 'tokens': 999}]), error=True)
        self.assertEqual(self.query('SELECT count(*) FROM events'), [(1,)])

    def test_runner_strict(self):
        row = dict(v=1, repo='p', run='r', issue='i', ok=True, fix='x', attempts=1)
        for fields in [dict(attempts=0), dict(ok=1), dict(v=True), dict(text='PRIVATE'),
                       dict(attempts=True), dict(fix=['x']), dict(usage=None)]:
            self.cli('ingest', self.batch([{**row, **fields}]), '--format', 'runner', error=True)
            self.assertFalse(self.db.exists())

    def test_old_schema_upgrades_without_replacing_rows(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('PRAGMA application_id=0x414C4F50')
            db.execute('CREATE TABLE events(version,project,source,event_id,task_id,test_outcome,'
                       'correction,retries,tokens,PRIMARY KEY(project,source,event_id))')
            db.execute("INSERT INTO events VALUES(1,'old','s','e','t','passed','x',0,NULL)")
        self.cli('ingest', 'examples/event.jsonl', demo=True, error=True)
        self.cli('ingest', 'examples/event.jsonl')
        self.assertEqual(self.query('SELECT count(*) FROM events'), [(2,)])
        self.assertEqual(self.query('PRAGMA integrity_check'), [('ok',)])
