"""Run through both disposable install and pinned, isolated launcher."""
from pathlib import Path
from typing import Any


class ToolCases:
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
