"""Synthetic protocol fixtures only. No vendor processes in the test suite."""
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from loop import subjects
from loop.contracts import ROOT


def done(data):
    return subprocess.CompletedProcess([], 0, json.dumps(data).encode(), b'')


def claude(text='C'):
    return dict(type='result', subtype='success', is_error=False, result=text, num_turns=1,
                modelUsage={'claude-sonnet-4-6': {}}, session_id='PRIVATE',
                usage=dict(input_tokens=4, cache_creation_input_tokens=8,
                           cache_read_input_tokens=10, output_tokens=2))


def codex(text='A'):
    return [dict(type='thread.started', thread_id='PRIVATE'), dict(type='turn.started'),
            dict(type='item.completed', item=dict(type='agent_message', text=text)),
            dict(type='turn.completed', usage=dict(input_tokens=12, cached_input_tokens=10,
                                                  output_tokens=5, reasoning_output_tokens=3))]


def stream(rows):
    return subprocess.CompletedProcess([], 0, b'\n'.join(done(r).stdout for r in rows), b'PRIVATE')


class Subjects(unittest.TestCase):
    def test_counts_and_boundaries(self):
        a = subjects.decode('claude', done(claude()))
        b = subjects.decode('codex', stream(codex()))
        self.assertEqual((a.choice, a.total, a.read, a.created), ('C', 24, 10, 8))
        self.assertEqual((b.choice, b.total, b.read, b.created), ('A', 17, 10, None))
        self.assertNotIn('PRIVATE', str([a, b]))
        data = claude('A; PRIVATE')
        del data['usage']['cache_read_input_tokens']
        invalid = subjects.decode('claude', done(data))
        self.assertIsNone(invalid.total)
        self.assertIsNone(invalid.choice)
        self.assertEqual(invalid.status, 'invalid-answer')
        self.assertNotIn('PRIVATE', str(asdict(invalid)))

    def test_reject_extra_actions_and_bad_protocol(self):
        for item in ['command_execution', 'mcp_tool_call', 'agent_message']:
            events = codex()
            events.insert(2, dict(type='item.completed', item=dict(type=item, text='B')))
            self.assertNotEqual(subjects.decode('codex', stream(events)).status, 'ok')
        events = codex()
        events[-1]['usage']['input_tokens'] = True
        self.assertNotEqual(subjects.decode('codex', stream(events)).status, 'ok')
        for response in [done({}), done(dict(claude(), num_turns=2)),
                         subprocess.CompletedProcess([], 1, b'PRIVATE', b'PRIVATE'),
                         subprocess.CompletedProcess([], 0, b'{"type":1,"type":2}', b'')]:
            value = subjects.decode('claude', response)
            self.assertNotEqual(value.status, 'ok')
            self.assertNotIn('PRIVATE', repr(value))

    def test_codex_model_diagnostics(self):
        self.assertNotIn('--model', subjects.FLAGS['codex'])
        self.assertEqual(subjects.decode('codex', stream(codex())).model, 'default')
        failure = subprocess.CompletedProcess([], 1, b'', b'model is not supported PRIVATE')
        self.assertEqual(subjects.decode('codex', failure).status, 'model-unsupported')

    @patch('loop.subjects.subprocess.run')
    def test_status_does_not_accept_keys(self, run):
        run.return_value = done(dict(loggedIn=True, authMethod='api_key', email='PRIVATE'))
        self.assertNotEqual(subjects.login('claude'), 'ok')
        run.return_value = done(dict(loggedIn=True, authMethod='claude.ai',
                                     apiProvider='firstParty', subscriptionType='max'))
        self.assertEqual(subjects.login('claude'), 'ok')
        run.return_value = subprocess.CompletedProcess([], 0, b'', b'Logged in using an API key')
        self.assertNotEqual(subjects.login('codex'), 'ok')
        run.return_value = subprocess.CompletedProcess([], 0, b'', b'Logged in using ChatGPT\n')
        self.assertEqual(subjects.login('codex'), 'ok')

    @patch('loop.subjects.subprocess.run')
    def test_disposable_fresh_restricted_processes(self, run):
        run.side_effect = [done(claude()), stream(codex()), subprocess.TimeoutExpired('PRIVATE', 1)]
        for tool in ('claude', 'codex', 'codex'):
            result = subjects.ask(tool, 'prompt')
            args, kw = run.call_args
            cmd = args[0]
            self.assertEqual(kw['input'], b'prompt')
            self.assertFalse(kw.get('shell'))
            self.assertFalse(Path(kw['cwd']).exists())
            self.assertEqual(Path(kw['cwd']).parent, ROOT)
            self.assertFalse(any('dangerously' in arg for arg in cmd))
            self.assertFalse({'OPENAI_API_KEY', 'ANTHROPIC_API_KEY'} & kw['env'].keys())
            if tool == 'claude':
                self.assertEqual(cmd[cmd.index('--tools') + 1], '')
                self.assertIn('--no-session-persistence', cmd)
                self.assertIn('--safe-mode', cmd)
            else:
                self.assertEqual(cmd[cmd.index('--sandbox') + 1], 'read-only')
                self.assertIn('--ephemeral', cmd)
                self.assertIn('--ignore-user-config', cmd)
        self.assertEqual(result.status, 'timeout')
        self.assertEqual(len({c.kwargs['cwd'] for c in run.call_args_list}), 3)
