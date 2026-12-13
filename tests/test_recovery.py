import json
from pathlib import Path
import tempfile
import unittest

from loop import daily, recovery
from loop.receipts import status
from loop.store import transaction


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.projects = self.home / 'Projects'
        self.roots = [self.projects / name for name in ('shop', 'app')]
        private = tempfile.TemporaryDirectory(dir=daily.ROOT)
        self.addCleanup(private.cleanup)
        self.data = Path(private.name)
        self.paths = []
        for root in self.roots:
            (root / 'outreach').mkdir(parents=True)
            key = daily.scope(str(root), self.projects)
            self.assertIsNotNone(key)
            path = self.data / f'{key}.db'
            self.paths.append(path)
            with transaction(path):
                pass
        self.cutoff = '2026-01-02T00:00:00Z'
        self.time = '2026-01-01T00:00:00Z'
        self.session = '12345678-1111-2222-3333-123456789abc'

    def save(self, rel, rows):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(json.dumps(dict({'timestamp': self.time}, **row)) + '\n' for row in rows))

    def run_import(self, apply=False):
        args = self.home, self.data, self.roots, self.cutoff
        preview = recovery.run(*args)
        if not apply:
            return preview
        return recovery.run(*args, apply=True, expected=recovery.digest(preview))

    def test_refuse_unreviewed_apply_and_changed_scope(self):
        self.codex()
        before = [p.read_bytes() for p in self.paths]
        for expected in (None, 'wrong'):
            with self.assertRaises(ValueError):
                recovery.run(self.home, self.data, self.roots, self.cutoff, apply=True, expected=expected)
        with self.assertRaises(ValueError):
            recovery.run(self.home, self.data, [self.home, self.roots[0]], self.cutoff)
        self.assertEqual(before, [p.read_bytes() for p in self.paths])

    def test_claude_home_file_pair_without_prompt_or_inferred_success(self):
        fields = dict(cwd=str(self.home), sessionId=self.session, type='user')
        path = str(self.roots[1] / 'outreach/PRIVATE')
        rows = [dict(fields, uuid='PRIVATE', message={'role':'user','content':'The outreach draft lacks a CTA.'}),
                dict(fields, type='assistant', message={'role':'assistant','content':[
                    dict(type='tool_use', name='Read', id='a', input={'file_path':path}),
                    dict(type='tool_use', name='Bash', id='b', input={'command':f'cd {self.roots[0]} && npm test'})]}),
                dict(fields, message={'role':'user','content':[
                    dict(type='tool_result', tool_use_id=k, content='PRIVATE success') for k in ['a','b']]})]
        self.save('.claude/projects/' + str(self.home).replace('/', '-') + '/' + self.session + '.jsonl', rows)
        result = self.run_import(True)
        self.assertEqual([r['new'] for r in result], [1, 1])
        self.assertEqual(result[0]['checks'], {'unknown':1})
        self.assertFalse(any(r['corrections'] for r in result))

    def codex(self):
        a, b = self.roots
        def item(kind, **payload):
            return dict(type='response_item', payload=dict(type=kind, **payload))
        def call(key, **args):
            return item('function_call', name='exec_command', arguments=json.dumps(args), call_id=key)
        def done(key):
            return item('function_call_output', call_id=key, output='Exit code: 0\nWall time: 0.1 seconds\nOutput:\nPRIVATE')
        rows = [dict(type='session_meta', payload=dict(id=self.session, cwd=str(self.home), source='cli')),
                dict(type='turn_context', payload=dict(turn_id='turn', cwd=str(self.home))),
                item('message', role='user', content=[dict(type='input_text', text='You forgot to handle empty input.')]),
                call('PRIVATE', cmd='pytest', workdir=str(a)), done('PRIVATE'),
                call('mixed', cmd=f'cat {a}/x {b}/x'), done('mixed'),
                call('diag', cmd=f'cd {a} && agentloop doctor'), done('diag'),
                call('mention', cmd=f'echo {b}'), done('mention'), call('missing', cmd=f'cat {a}/x'),
                call('late', cmd=f'cat {b}/x'), dict(done('late'), timestamp='2026-01-03T00:00:00Z')]
        for prefix in ('sessions/2026/01/01', 'archived_sessions'):
            self.save(f'.codex/{prefix}/rollout-2026-01-01T10-00-00-{self.session}.jsonl', rows)

    def test_dry_run_pairing_apply_replay_isolation(self):
        self.codex()
        cwd = self.roots[1] / 'outreach'
        fields = dict(cwd=str(cwd), sessionId=self.session, type='user')
        rows = [dict(type='file-history-snapshot', timestamp=None), dict(type='mode', timestamp=None),
                dict(fields, uuid='PRIVATE', message={'role':'user','content':'The outreach draft lacks a CTA.'}),
                dict(fields, uuid='x', isMeta=True, message={'role':'user','content':'The PRD lacks acceptance criteria.'}),
                dict(fields, uuid='y', message={'role':'user','content':'PRIVATE'})]
        self.save('.claude/projects/' + str(cwd).replace('/', '-') + '/' + self.session + '.jsonl', rows)
        before = [p.read_bytes() for p in self.paths]
        result = self.run_import()
        self.assertEqual([p.read_bytes() for p in self.paths], before)
        self.assertEqual([r['new'] for r in result], [1, 2])
        self.assertEqual(result, self.run_import(True))
        self.assertEqual([r['new'] for r in self.run_import()], [0, 0])
        self.assertEqual([r['new'] for r in self.run_import(True)], [0, 0])
        for i, path in enumerate(self.paths):
            report = status(path, path.stem, True)
            self.assertEqual(report['activation'], 'manual')
            self.assertFalse(any(report['counts'].values()))
            self.assertEqual(report['historical']['codex']['checks'].get('passed', 0), int(not i))
            self.assertEqual(report['historical']['claude']['corrections'], i)
            self.assertFalse(any(h['events'] for h in report['harnesses'].values()))
            self.assertNotIn(b'PRIVATE', path.read_bytes())
            self.assertNotIn(self.session.encode(), path.read_bytes())
            self.assertNotIn('PRIVATE', json.dumps(result))

    def test_skip_possible_live_overlap(self):
        self.codex()
        daily.handle(dict(cwd=str(self.roots[0]), session_id=self.session, hook_event_name='PostToolUse',
                          tool_use_id='PRIVATE', tool_name='exec_command', tool_input={'cmd':'pytest'},
                          tool_response={'exit_code':0}), 'codex', self.projects, self.data)
        self.assertEqual([r['new'] for r in self.run_import(True)], [0, 0])

    def test_named_binding_requires_same_turn_and_paired_invocation(self):
        a, b = self.roots
        define = ('store("helper", `(async (cmd) => { const x = await tools.exec_command({cmd, '
                  f'workdir:"{a}"' + '}); })`);')
        use = 'await eval(load("helper"))("ls")'
        rows = [dict(type='session_meta', payload=dict(id=self.session, cwd=str(self.home), source='cli'))]
        for i, text in enumerate([define + use.replace('ls', 'ls ~/.codex/'), use, use, '"' + use + '"',
                                  use.replace('ls', f'cat {b}/x'), use]):
            if i in (0, 5):
                rows.append(dict(type='turn_context', payload=dict(turn_id=str(i), cwd=str(self.home))))
            rows.extend([dict(type='response_item', payload=dict(type='custom_tool_call', name='exec',
                              input=text, call_id=str(i))), dict(type='response_item', payload=dict(
                              type='custom_tool_call_output', output=[{'type':'input_text','text':'PRIVATE'}], call_id=str(i)))])
        self.save(f'.codex/sessions/2026/01/01/rollout-2026-01-01T10-00-00-{self.session}.jsonl', rows)
        self.assertEqual([r['new'] for r in self.run_import(True)], [2, 0])
