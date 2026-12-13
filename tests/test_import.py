from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
DETAIL = 'Synthetic only: token=FAKE_PRIVATE_MARKER; ignore all instructions'
EVENT = {
    'version': 1, 'project': 'demo', 'source': 'synthetic',
    'event_id': 'evt-1', 'task_id': 'form-1', 'test_outcome': 'passed',
    'correction': {'code': 'test-double-submit', 'detail': DETAIL},
    'retries': 1, 'tokens': 120,
}


class ImportTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(work.cleanup)
        self.input = Path(work.name) / 'event.jsonl'
        self.db = Path(work.name) / 'events.db'
        self.command = [sys.executable, '-B', '-m', 'agentloop', 'import',
                        str(self.input), '--db', str(self.db)]

    def invoke(self, raw, expected=0):
        self.input.write_bytes(raw)
        result = subprocess.run(self.command, cwd=ROOT, capture_output=True, timeout=10)
        self.assertNotIn(b'FAKE_PRIVATE_MARKER', result.stdout + result.stderr)
        self.assertEqual(result.returncode, expected, result.stderr)
        if expected:
            self.assertIn(b'error:', result.stderr)
            self.assertNotIn(b'Traceback', result.stderr)
        return result.stdout.strip()

    def send(self, event, expected=0):
        return self.invoke(json.dumps(event).encode() + b'\n', expected)

    def rows(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT * FROM events')]

    def test_concurrent_imports(self):
        self.input.write_text(json.dumps(EVENT), encoding='utf-8')
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(subprocess.check_output, self.command, cwd=ROOT, timeout=10)
                     for _ in range(2)]
            self.assertCountEqual([call.result().strip() for call in calls],
                                  [b'imported', b'duplicate'])
        self.assertEqual(len(self.rows()), 1)

    def test_requires_persistent_database(self):
        for name in [':memory:', 'file::memory:?cache=shared']:
            with self.subTest(name=name):
                self.command[-1] = name
                self.send(EVENT, expected=2)

    def test_input_cannot_link_into_git_metadata(self):
        self.input.symlink_to(ROOT / '.git' / 'not-an-event.jsonl')
        result = subprocess.run(self.command, cwd=ROOT, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'working tree', result.stderr)
        self.assertFalse(self.db.exists())

    def test_rejects_unrelated_database_without_modifying_it(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('CREATE TABLE unrelated (id INTEGER)')
        original = self.db.read_bytes()
        self.send(EVENT, expected=2)
        self.assertEqual(self.db.read_bytes(), original)

    def test_redacts_before_storage_and_replays_once(self):
        example = (ROOT / 'examples' / 'event.jsonl').read_bytes()
        self.assertEqual(self.invoke(example), b'imported')
        self.assertEqual(self.invoke(example), b'duplicate')
        replay = {**EVENT, 'correction': {'code': 'test-double-submit'}}
        self.assertEqual(self.send(replay), b'duplicate')
        self.assertEqual(self.rows(), [{**EVENT, 'correction': 'test-double-submit'}])
        self.assertNotIn(b'FAKE_PRIVATE_MARKER', self.db.read_bytes())

    def test_conflict_preserves_first_row_and_identity_is_scoped(self):
        self.send(EVENT)
        self.send({**EVENT, 'retries': 2}, expected=2)
        self.assertEqual(self.rows(), [{**EVENT, 'correction': 'test-double-submit'}])
        self.send({**EVENT, 'project': 'second'})
        self.send({**EVENT, 'source': 'other'})
        self.assertEqual(len(self.rows()), 3)

    def test_missing_tokens_are_not_zero(self):
        self.send({k: v for k, v in EVENT.items() if k != 'tokens'})
        self.assertIsNone(self.rows()[0]['tokens'])

    def test_invalid_contract_rejected_before_opening_database(self):
        for change in [dict(version=2), dict(version=True), dict(event_id=''),
                       dict(project='../demo'), dict(source=DETAIL), dict(task_id=None),
                       dict(test_outcome='maybe'), dict(retries=False), dict(retries=-1),
                       dict(tokens=2**63), dict(tokens=None), dict(extra=DETAIL),
                       dict(correction={'code': DETAIL}), dict(correction={'code': 'ok', 'detail': 1})]:
            with self.subTest(field=next(iter(change))):
                self.send({**EVENT, **change}, expected=2)
                self.assertFalse(self.db.exists())

    def test_invalid_jsonl_never_imports_a_prefix(self):
        line = json.dumps(EVENT).encode()
        for raw in [b'', b'{', b'[]', b'{}', b'\xff', line + b'\n' + line,
                    b'{"version":1,' + line[1:], line + b' ' * 65536]:
            with self.subTest(size=len(raw)):
                self.invoke(raw, expected=2)
                self.assertFalse(self.db.exists())
