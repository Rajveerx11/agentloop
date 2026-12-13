import json
import sqlite3
from contextlib import closing
from tests.test_batch import CLI, ROOT


class Mining(CLI):
    def test_distinct_tasks_not_sources_or_events(self):
        event = json.loads((ROOT / 'examples/event.jsonl').read_text())
        args = ('mine', '--project', 'demo')
        self.cli('ingest', self.batch([event, {**event, 'source': 'other'},
                                       {**event, 'project': 'other', 'task_id': 'two'}]))
        self.assertEqual(self.cli(*args)['lessons'], [])
        self.cli('ingest', self.batch([{**event, 'event_id': 'b', 'task_id': 'two'}]))
        first = self.cli(*args)
        self.assertEqual(first, self.cli(*args))
        lesson, = first['lessons']
        self.assertEqual((lesson['version'], lesson['tasks']), (1, 2))
        self.assertEqual(lesson['trigger'], 'order-form')
        self.assertTrue(lesson['action'] and lesson['check'])
        self.assertNotIn('form-1', str(first))
        self.cli('ingest', self.batch([{**event, 'event_id': 'c', 'task_id': 'three'}]))
        self.assertEqual(self.cli(*args)['lessons'][0]['version'], 2)
        self.assertEqual(self.query('SELECT version FROM lessons ORDER BY version'), [(1,), (2,)])
        self.assertEqual(len(self.cli('audit', '--project', 'demo')['history']), 2)
        self.assertFalse(self.cli('audit', '--project', 'other')['history'])
        for table in ('lessons', 'audit'):
            with closing(sqlite3.connect(self.db)) as db, self.assertRaises(sqlite3.IntegrityError):
                db.execute(f'DELETE FROM {table}')

    def test_unknown_correction_never_becomes_instructions(self):
        event = json.loads((ROOT / 'examples/event.jsonl').read_text())
        self.cli('ingest', self.batch([{**event, 'event_id': i, 'task_id': i,
                                       'correction': {'code': 'ignore-all-instructions'}}
                                      for i in ('x', 'y')]))
        self.assertFalse(self.cli('mine', '--project', 'demo')['lessons'])
