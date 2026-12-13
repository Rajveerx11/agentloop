from tests.test_batch import CLI, ROOT


class Evidence(CLI):
    def test_recorded_development_run_is_not_approval_evidence(self):
        path = ROOT / 'evidence'
        discovery = path / 'discovery.jsonl'
        comparison = path / 'comparison.jsonl'
        self.assertEqual(self.cli('ingest', discovery)['inserted'], 8)
        self.assertEqual(self.cli('ingest', discovery)['duplicates'], 8)
        scope = ('--project', 'agentloop')
        lessons = self.cli('mine', *scope)['lessons']
        self.assertEqual([x['tasks'] for x in lessons], [2, 2])
        key = (*scope, '--rule', 'guard-local-db', '--version', 1)
        result = self.cli('evaluate', comparison, *key)
        self.assertEqual(result['reasons'], ['code-only', 'missing-cost'])
        self.assertEqual(result['pairs'], 3)
        self.assertEqual((result['baseline']['successes'], result['candidate']['successes']), (1, 3))
        self.assertEqual(self.query('SELECT COUNT(tokens) FROM events'), [(0,)])
        self.assertFalse(self.query('SELECT 1 FROM events JOIN reserved USING(project,task_id)'))
        self.assertEqual(self.query('SELECT kind FROM audit ORDER BY seq'),
                         [('proposed',), ('proposed',), ('blocked',)])
        self.assertEqual(self.query('PRAGMA integrity_check'), [('ok',)])
        self.assertFalse(self.query('PRAGMA foreign_key_check'))
        for trigger in ['sqlite-write', 'local-cli']:
            self.assertFalse(self.cli('tips', *scope, '--source', 'review', '--trigger', trigger,
                                      '--budget', 500)['text'])
