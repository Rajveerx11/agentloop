import json
import subprocess
import sys

from loop.contracts import ROOT
from loop.store import transaction
from tests.test_links import Project


class EndToEnd(Project):
    def test_demo_real_checks_and_disposable_install(self):
        result = subprocess.run([sys.executable, '-B', '-S', 'examples/phase4.py'], cwd=ROOT,
                                capture_output=True, timeout=45, check=True)
        self.assertEqual(result.stderr, b'')
        demo = json.loads(result.stdout)
        self.assertEqual(demo['exits'], [[1, 0]] * 4)
        self.assertEqual(demo['links'], 4)
        self.assertEqual(demo['proposal_count'], 2)
        self.assertEqual(demo['eligible'], 0)
        self.assertEqual(demo['activation'], 'manual')
        self.assertEqual(demo['tips'], 0)
        self.assertEqual(demo['other_corrections'], 0)
        self.assertEqual(demo['offline_states'], ['passed', 'passed'])
        self.assertNotIn(b'PRIVATE', result.stdout)

    def test_upgrade_optional_tables_on_first_write_only(self):
        with transaction(self.path) as db:
            db.execute('''CREATE TABLE hook_receipts (
                project TEXT, source TEXT, event TEXT, deliveries INTEGER NOT NULL, seen TEXT NOT NULL,
                errors INTEGER NOT NULL, last_error TEXT, duplicates INTEGER NOT NULL,
                tips INTEGER NOT NULL, tip_bytes INTEGER NOT NULL, stop_tokens INTEGER,
                PRIMARY KEY(project,source,event)) WITHOUT ROWID''')
            db.execute('''CREATE TABLE hook_checks (
                seq INTEGER PRIMARY KEY, project TEXT NOT NULL, source TEXT NOT NULL, call_id TEXT NOT NULL,
                session_key TEXT NOT NULL, retry_key TEXT NOT NULL, family TEXT NOT NULL,
                outcome TEXT NOT NULL, recovery INTEGER NOT NULL, UNIQUE(project,source,call_id))''')
            db.execute("INSERT INTO hook_receipts VALUES (?,'claude','Stop',7,CURRENT_TIMESTAMP,0,NULL,0,0,0,35)",
                       (self.project,))
            db.execute("INSERT INTO hook_checks VALUES (1,?,'claude','a','b','c','test','failed',0)", (self.project,))
        before = self.path.read_bytes()
        self.assertEqual(self.report()['offline'], [])
        self.assertEqual(self.path.read_bytes(), before)
        for session in ('x', 'y'):
            self.event(prompt='Always include references in the report.', session=session)
        report = self.report()
        self.assertEqual(report['harnesses']['claude']['last_stop_tokens'], 35)
        self.assertEqual(report['harnesses']['claude']['checks']['failed'], 1)
        self.assertEqual(report['offline'][0]['state'], 'passed')
        with transaction(self.path) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 5)
            self.assertIsNone(db.execute('PRAGMA foreign_key_check').fetchone())
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
