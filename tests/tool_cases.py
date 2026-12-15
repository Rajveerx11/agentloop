"""Run through both disposable install and pinned, isolated launcher."""
from pathlib import Path
import json
import sqlite3
from typing import Any


class ToolCases:
    def test_wrapped_shell_and_conflicting_failure_flags(self: Any):
        for i, response in enumerate([{'exit_code': 1}, {'exit_code': 0, 'timedOut': True},
                                      {'exit_code': 0, 'is_error': True}, {'exit_code': 0}]):
            self.send('codex', 'PostToolUse', cwd=self.home, tool_name='Bash', tool_use_id=str(i),
                      tool_input=dict(command=f"/bin/zsh -lc 'cd {self.sub} && python -B -S -m unittest'"),
                      tool_response=response)
        self.check('claude', 'one', {'exit_code': 0}, name='PostToolUseFailure')
        self.check('claude', 'two', None, name='PostToolUseFailure', is_interrupt=True)
        report = self.status()['harnesses']
        self.assertEqual(report['codex']['checks'], dict(failed=1, unknown=2, passed=1, recoveries=1))
        self.assertEqual(report['claude']['checks']['unknown'], 2)

    def test_real_path_names_and_cold_start_without_git(self: Any):
        root = self.home / 'Projects/agentloop-tools'
        (root / 'lib').mkdir(parents=True)
        self.send('claude', 'PostToolUse', cwd=self.home, tool_name='Read',
                  tool_input={'file_path': str(root / 'lib/PRIVATE')})
        self.assertTrue(self.status(root)['initialized'])
        self.assertEqual(self.status(root), self.status(root / 'lib'))
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec_command',
                  tool_input={'cmd': f'pytest --label={self.app}/PRIVATE'})
        self.assertFalse(self.status()['initialized'])

    def test_one_delivery_helper_and_no_sticky_scope(self: Any):
        define = ('store("helper", `(async (cmd) => { const x = await tools.exec_command({cmd, '
                  f'workdir:"{self.app}"' + '}); })`);')
        use = 'await eval(load("helper"))("ls")'
        for args in [define, use, define + use, define.replace('});', '}); other();') + use]:
            self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec', tool_input=args)
        self.assertEqual(self.status()['harnesses']['codex']['events'], {'PostToolUse': 1})

    def test_codex_variants_unknown_between_failure_and_retry(self: Any):
        base = dict(workdir=str(self.sub))
        for i, (args, response) in enumerate([
                (dict(base, command=['/bin/bash', '-lc', 'pytest']), {'metadata': {'exit_code': 1}}),
                (dict(base, cmd='pytest'), None),
                (json.dumps(dict(base, cmd='pytest')), {'exit_code': 0}),
                (dict(base, command=['pytest']), {'exit_code': 0})]):
            self.send('codex', 'PostToolUse', cwd=self.home, tool_name='shell', tool_use_id=str(i),
                      tool_input=args, tool_response=response)
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec_command', tool_use_id='2',
                  tool_input=dict(base, cmd='pytest'), tool_response={'exit_code': 0})
        self.send('codex', 'PostToolUse', tool_name='Bash', tool_input={'command': 'npm test'})
        row = self.status()['harnesses']['codex']
        self.assertEqual(row['checks'], dict(failed=1, passed=2, recoveries=1, unknown=1))
        self.assertEqual(row['duplicates'], 1)
        self.assertEqual(row['last_errors'], {'PostToolUse': 'missing-tool-id'})

    def test_literal_code_mode_is_delivery_only_and_nested(self: Any):
        (self.sub / '.git').touch()  # worktree marker
        code = f'await tools.exec_command({{cmd:"pytest", workdir:"{self.sub}", yield_time_ms:100}})'
        for args in [code, {'code': f'text({code});'}, {'input': f'await tools.read_file({{path:"{self.sub}/PRIVATE"}})'}]:
            self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec', tool_input=args,
                      tool_response={'exit_code': 0})
        self.send('codex', 'Stop', cwd=self.home)
        self.send('codex', cwd=self.home, prompt='The PRD lacks success metrics.')
        row = self.status(self.sub)
        self.assertEqual(row['harnesses']['codex']['events'], {'PostToolUse': 3})
        self.assertFalse(any(row['harnesses']['codex']['checks'].values()))
        self.assertFalse(self.status()['initialized'])
        self.assertNotIn(b'PRIVATE', Path(row['database']).read_bytes())

    def test_ambiguous_payloads_and_dynamic_code_never_select(self: Any):
        (self.sub / '.git').mkdir()
        direct = f'await tools.exec_command({{cmd:"ls",workdir:"{self.sub}"}})'
        for text in [direct + ';' + direct, f'"{direct}"', '// ' + direct,
                     direct.replace('"ls"', 'someVariable'), 'await eval(load("helper"))("ls")',
                     direct.replace('ls"', f'cat {self.other}/x"'), direct.replace('ls"', 'cat ../x"')]:
            self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec', tool_input=text)
        for name, args in [('exec', 'await tools.exec_command({cmd:dynamic})'),
                           ('exec', {'input': direct, 'workdir': str(self.other)}),
                           ('Bash', {'command': 'pytest outreach'}),
                           ('Bash', {'command': 'pytest', 'cwd': str(self.other)}),
                           ('apply_patch', {'input': '*** Begin Patch\n*** Delete File: a\n*** End Patch',
                                            'patch': 'invalid'}),
                           ('shell', {'command': ['bash', '-lc', 'ls', 'PRIVATE']}),
                           ('Bash', {'command': 'ls', 'path': str(self.other)}),
                           ('Bash', '{"cmd":"ls","cmd":"ls"}')]:
            self.send('codex', 'PostToolUse', tool_name=name, tool_input=args)
        for folder in self.app, self.other, self.sub:
            self.assertFalse(self.status(folder)['initialized'])

    def test_explicit_recurring_feedback_and_non_feedback(self: Any):
        for msg in ['Did you miss the empty input case again?', 'Please handle empty input.',
                    '"You missed empty input again."', 'You missed empty input again. PRIVATE',
                    'You did not forget to handle empty input.', 'Correction: queue overflow\nreject item']:
            self.send('claude', prompt=msg)
        self.assertFalse(self.status()['counts']['work'])
        for session, msg in [('one', 'You missed empty input again.'), ('one', "You didn't handle empty input."),
                             ('two', 'You still forgot to handle empty input!'),
                             ('one', 'You forgot to add the acceptance criteria to the PRD.'),
                             ('two', 'Acceptance criteria are still missing from the PRD.')]:
            self.send('claude', session=session, prompt=msg)
        report = self.status(command='doctor')
        self.assertEqual(report['counts'], dict(work=4, corrections=4, lessons=2, audit=2))
        self.assertEqual(report['activation'], 'manual')
        self.assertEqual(report['diagnostics']['claude']['feedback'], 4)
        self.assertEqual(report['harnesses']['claude']['duplicates'], 1)

    def test_stale_db_is_diagnosed_not_migrated_by_hook(self: Any):
        self.invoke('ensure')
        path = Path(self.status()['database'])
        for version in (4, 6):
            db = sqlite3.connect(path)
            db.execute(f'PRAGMA user_version={version}')
            db.close()
            prior = path.read_bytes()
            self.send('claude', prompt='PRIVATE')
            report = self.status(command='doctor')
            self.assertEqual(report['store'], 'unavailable')
            self.assertIsNone(report['initialized'])
            self.assertEqual(path.read_bytes(), prior)

    def test_reject_unsafe_explicit_scope_and_linked_store(self: Any):
        (self.app / 'escape').symlink_to(self.other)
        for cmd in ['pytest --rootdir=escape', 'pytest escape', 'pytest --prefix escape',
                    'pytest -m /tmp/example', 'pytest --filter=../other', 'cd escape && pytest']:
            self.check('codex', cmd, {'exit_code': 0}, command=cmd)
        self.assertFalse(self.status()['initialized'])
        path = Path(self.status()['database'])
        path.symlink_to(self.other / 'untouched')
        self.send('codex', prompt='PRIVATE')
        self.assertEqual(self.status(command='doctor')['store'], 'unavailable')
        self.assertFalse((self.other / 'untouched').exists())

    def test_intercepted_patch_workspace_and_effective_directory(self: Any):
        self.send('codex', 'PostToolUse', cwd=self.sub, workspace_cwd=str(self.home),
                  tool_name='apply_patch', tool_use_id='patch', tool_target_is_remote=False,
                  tool_input={'patch': '*** Begin Patch\n*** Update File: file\n+x\n*** End Patch'})
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec_command', tool_use_id='first',
                  tool_input={'workdir':str(self.app), 'cmd':'pytest'}, tool_response={'exit_code':1})
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec_command', tool_use_id='second',
                  tool_input={'workdir':str(self.sub), 'cmd':'pytest'}, tool_response={'exit_code':0})
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec_command', tool_use_id='third',
                  tool_input={'workdir':str(self.app), 'cmd':f'cat {self.other}/x'})
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec_command', tool_use_id='fourth',
                  tool_input={'cmd':f'pytest {self.sub}/tests'}, tool_response={'exit_code':0})
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='exec_command', tool_use_id='fifth',
                  tool_input={'cmd':f'cd {self.app} && cat /tmp/other'})
        report = self.status()['harnesses']['codex']
        self.assertEqual(report['events'], {'PostToolUse': 4})
        self.assertEqual(report['checks'], dict(passed=2, failed=1, unknown=0, recoveries=0))
        self.assertFalse(self.status(self.other)['initialized'])

    def test_home_tools_scope_each_delivery_without_sticking(self: Any):
        for i, (src, name, args) in enumerate([
                ('claude', 'Write', dict(file_path=str(self.sub / 'PRIVATE'), content=str(self.other))),
                ('claude', 'Read', dict(file_path=str(self.sub / 'PRIVATE'))),
                ('claude', 'Bash', dict(command=f'cat "{self.sub}/PRIVATE"')),
                ('codex', 'apply_patch', dict(input=f'*** Begin Patch\n*** Add File: {self.sub}/PRIVATE\n+x\n*** End Patch')),
                ('codex', 'exec_command', dict(cmd='pytest', workdir=str(self.sub))),
                ('codex', 'Bash', dict(command='cd ~/Projects/app/outreach && pytest')),
                ('codex', 'exec_command', dict(cmd='pytest', workdir=str(self.other)))]):
            self.send(src, 'PostToolUse', cwd=self.home, tool_name=name, tool_input=args,
                      tool_use_id=str(i), tool_response={'exit_code': int(i == 4)})
        self.send('codex', 'UserPromptSubmit', cwd=self.home, prompt='You forgot to handle empty input.')
        self.send('claude', 'Stop', cwd=self.home)
        row = self.status(self.sub)
        for source in ('claude', 'codex'):
            self.assertEqual(row['harnesses'][source]['events'], {'PostToolUse': 3})
        self.assertEqual(row['harnesses']['codex']['checks']['recoveries'], 1)
        self.assertEqual(self.status(self.other)['harnesses']['codex']['checks']['recoveries'], 0)
        self.assertNotIn(b'PRIVATE', Path(row['database']).read_bytes())

    def test_ambiguous_unrelated_and_diagnostics_fail_closed(self: Any):
        (self.app / 'link').symlink_to(self.other)
        for cwd, tool, args in [
                (self.home, 'Bash', dict(command=f'echo "{self.app}"')),
                (self.home, 'Bash', dict(command=f'cd {self.app} && agentloop doctor')),
                (self.home, 'Bash', dict(command=f'cat {self.app}/x {self.other}/y')),
                (self.home, 'Bash', dict(command=f'cd {self.app} && $(touch PRIVATE)')),
                (self.app, 'Bash', dict(command=f'cd {self.other} && pytest')),
                (self.app, 'Read', dict(file_path='/tmp/unrelated')),
                (self.app, 'Edit', dict(file_path=str(self.app / 'link/x'))),
                (self.home, 'Read', dict(file_path=str(self.app / '../other/x'))),
                (self.home, 'Grep', dict(pattern=str(self.app))),
                (self.app, 'Write', dict(file_path=str(self.other / 'x')))]:
            self.send('claude', 'PostToolUse', cwd=cwd, tool_name=tool, tool_input=args, tool_use_id='x')
        self.send('codex', 'PostToolUse', cwd=self.home, tool_name='apply_patch', tool_use_id='id',
                  tool_input=f'*** Begin Patch\n*** Update File: {self.app}/x\n*** Move to: {self.other}/x\n*** End Patch')
        self.send('codex', cwd=self.app, prompt=f'Review queue overflow in {self.other}')
        self.assertFalse(self.status()['initialized'])
        self.assertFalse(self.status(self.other)['initialized'])
