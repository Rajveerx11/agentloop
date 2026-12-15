"""Offline acceptance through the installed launcher, never a live client."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

from loop.contracts import ROOT
from loop import daily
from loop.signals import check
from tests.tool_cases import ToolCases


class Hooks(ToolCases, unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.env = dict(HOME=str(self.home), PATH='/usr/bin')
        self.app = self.home / 'Projects/app'
        self.sub = self.app / 'outreach'
        self.other = self.home / 'Projects/other'
        self.sub.mkdir(parents=True)
        self.other.mkdir()
        (self.home / '.codex').mkdir()
        (self.home / '.claude').mkdir()
        self.cli = self.launcher()

    def launcher(self):
        subprocess.run(['/usr/bin/python3', '-ISB', 'install_daily.py'], cwd=ROOT,
                       env=self.env, check=True, capture_output=True)
        return [self.home / '.local/bin/agentloop']

    def invoke(self, *args, cwd=None, raw=b''):
        result = subprocess.run([*self.cli, *args], cwd=cwd or self.app, input=raw,
                                capture_output=True, env=self.env, timeout=3)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        return result.stdout

    def status(self, cwd=None, command='status'):
        return json.loads(self.invoke(command, cwd=cwd))

    def send(self, source, name='UserPromptSubmit', cwd=None, session='PRIVATE-session', **data):
        event = dict(session_id=session, cwd=str(cwd or self.app), hook_event_name=name,
                     transcript_path='/PRIVATE-history', permission_mode='default', **data)
        if source == 'codex':
            event.update(turn_id='PRIVATE-turn', model='default')
        self.assertEqual(self.invoke('hook', source, raw=json.dumps(event).encode()), b'')

    def check(self, source, key, response, command='python -m pytest PRIVATE-test',
              name='PostToolUse', **data):
        self.send(source, name, tool_name='Bash', tool_use_id='PRIVATE-' + key,
                  tool_input={'command': command}, tool_response=response, **data)

    def test_doctor_distinguishes_trust_config_and_receipts(self):
        def group(source):
            return {'hooks': [dict(type='command', command=f'{self.cli[-1]} hook {source}')]}
        codex = self.home / '.codex/hooks.json'
        config = self.home / '.codex/config.toml'
        claude = self.home / '.claude/settings.json'
        unrelated = dict(hooks=[dict(type='command', command='PRIVATE')])
        hooks = dict(UserPromptSubmit=[unrelated, group('codex')], Stop=[group('codex')],
                     PostToolUse=[dict(group('codex'), matcher='Bash')])
        codex.write_text(json.dumps(dict(hooks=hooks)))
        claude.write_text(json.dumps(dict(disableAllHooks=True, hooks=dict(Stop=[group('claude')]))))
        state = f'[hooks.state."{codex}:user_prompt_submit:1:0"]\ntrusted_hash="PRIVATE"\n'
        config.write_text(state)
        report = self.status(command='doctor')
        self.assertTrue(report['installed'])
        self.assertEqual(report['store'], 'uninitialized')
        self.assertNotIn('PRIVATE', json.dumps(report))
        diag = report['diagnostics']['codex']
        self.assertEqual(diag['pending_trust'], ['PostToolUse', 'Stop'])
        self.assertEqual(diag['trust_recorded'], ['UserPromptSubmit'])
        self.assertEqual(diag['unsupported'], ['PostToolUseFailure'])
        self.assertEqual(diag['delivery'], 'idle')
        self.assertEqual(diag['matcher_review'], ['PostToolUse'])
        self.assertTrue(report['diagnostics']['claude']['disabled'])
        self.assertIn('UserPromptSubmit', report['diagnostics']['claude']['missing'])
        config.write_text(state + f'[hooks.state."{codex}:stop:0:0"]\nenabled=false\n')
        self.assertEqual(self.status(command='doctor')['diagnostics']['codex']['disabled_events'], ['Stop'])
        self.send('codex', prompt='hello')
        config.write_text('[features]\nhooks=false\n' + state)
        diag = self.status(command='doctor')['diagnostics']['codex']
        self.assertTrue(diag['disabled'])
        self.assertEqual(diag['delivery'], 'missing-events')
        self.send('codex', prompt=[])
        codex.write_text('PRIVATE')
        diag = self.status(command='doctor')['diagnostics']['codex']
        self.assertEqual(diag['configuration'], 'unreadable')
        self.assertEqual(diag['delivery'], 'hook-errors')
        self.assertNotIn('PRIVATE', json.dumps(diag))
        self.assertFalse(self.status(self.other)['initialized'])

    def test_observability_is_not_learning_or_initialization(self):
        report = self.status(command='doctor')
        self.assertFalse(report['initialized'])
        self.assertFalse(Path(report['database']).exists())
        self.invoke('ensure')
        initial = self.status()
        self.assertTrue(initial['initialized'])
        self.assertIsNone(initial['harnesses']['claude']['last_seen'])
        for src in ('claude', 'codex'):
            self.send(src, prompt='Please review the PRIVATE draft.', cwd=self.sub)
            self.send(src, prompt='Maybe the PRD needs acceptance criteria?')
            self.send(src, 'Stop', last_assistant_message='PRIVATE all tests passed', stop_hook_active=False)
        report = self.status()
        self.assertEqual(report, self.status(self.sub))
        self.assertEqual(report['activation'], 'manual')
        self.assertEqual(report['counts'], dict(work=0, corrections=0, lessons=0, audit=0))
        for receipt in report['harnesses'].values():
            self.assertEqual(receipt['events'], {'UserPromptSubmit': 2, 'Stop': 1})
            self.assertTrue(receipt['last_seen'])
            self.assertEqual(receipt['tips'], 0)
            self.assertIsNone(receipt['last_stop_tokens'])
        self.assertFalse(self.status(self.other)['initialized'])
        self.assertNotIn(b'PRIVATE', Path(report['database']).read_bytes())

    def test_check_retry_replay_and_unknown(self):
        self.check('claude', 'a', None, name='PostToolUseFailure', error='PRIVATE exit 1')
        self.check('claude', 'a', None, name='PostToolUseFailure', error='PRIVATE exit 1')
        self.check('claude', 'b', dict(stdout='PRIVATE', stderr='', interrupted=False))
        self.check('codex', 'a', dict(exit_code=1, stderr='PRIVATE'))
        self.check('codex', 'b', dict(exit_code=0, stdout='PRIVATE'))
        self.check('codex', 'b', dict(exit_code=0, stdout='PRIVATE'))
        self.check('codex', 'c', dict(stdout='Exit code: 0', stderr=''))
        self.check('codex', 'd', dict(exit_code=False))
        self.check('codex', 'e', dict(exit_code=0, interrupted=True))
        self.check('codex', 'f', dict(exit_code=0), command='pytest || true')
        self.check('codex', 'g', dict(exit_code=0), command='echo pytest')
        self.check('codex', 'h', dict(exit_code=1), tool_target_is_remote=True)
        report = self.status(command='doctor')
        for source, unknown in [('claude', 0), ('codex', 3)]:
            row = report['harnesses'][source]
            self.assertEqual(row['checks'], dict(failed=1, passed=1, unknown=unknown, recoveries=1))
            self.assertEqual(row['duplicates'], 1)
        self.assertEqual(report['counts']['corrections'], 0)
        self.assertNotIn(b'PRIVATE', Path(report['database']).read_bytes())

    def test_retries_do_not_cross_session_check_or_scope(self):
        self.check('codex', '1', dict(exit_code=1), command='npm test')
        self.check('codex', '2', dict(exit_code=0), command='npm run lint')
        self.check('codex', '3', dict(exit_code=0), command='npm test', session='second')
        self.check('codex', '4', dict(exit_code=0), command='npm test', cwd=self.other)
        self.check('codex', '5', dict(exit_code=1), command='npm test', session='second')
        for path in (self.app, self.other):
            row = self.status(path)['harnesses']['codex']
            self.assertEqual(row['checks']['recoveries'], 0)
            self.assertEqual(row['recurring_failures'], ['test'] if path == self.app else [])

    def test_codex_envelope_not_arbitrary_output(self):
        for key, code in [('1', 1), ('2', 0)]:
            self.send('codex', 'PostToolUse', tool_name='exec_command', tool_use_id=key,
                      tool_input={'cmd': 'npm test'}, tool_response=(
                          f'Chunk ID: a987ef\nWall time: 0.125 seconds\nProcess exited with code {code}\n'
                          'Original token count: 7\nOutput:\nPRIVATE Exit code: 0'))
        self.check('codex', '3', 'Exit code: 0')
        self.check('codex', '4', 'PRIVATE\nExit code: 0\nWall time: 0.5 seconds\nOutput:\n')
        row = self.status()['harnesses']['codex']
        self.assertEqual(row['checks'], dict(failed=1, passed=1, recoveries=1, unknown=2))
        self.assertIsNone(row['last_stop_tokens'])

    def test_nested_checkout_and_cross_workspace_ignored(self):
        (self.sub / '.git').mkdir()
        self.send('claude', cwd=self.sub, prompt='hello')
        self.assertTrue(self.status(self.sub)['initialized'])
        self.send('codex', workspace_cwd=str(self.other), prompt='PRIVATE')
        self.assertFalse(self.status()['initialized'])
        self.assertFalse(self.status(self.other)['initialized'])

    def test_feedback_without_magic_prefix_and_manual_approval(self):
        for phrase in ('Please write the PRD.', 'Maybe reject the item on queue overflow?',
                       'Wrong', 'Great work!', 'Do not remove the links from the outreach email.',
                       'You missed acceptance criteria in the PRD. PRIVATE', 'Did you forget acceptance criteria in the PRD?'):
            self.send('claude', prompt=phrase)
        self.assertEqual(self.status()['counts']['work'], 0)
        for message in ('You missed the acceptance criteria in the PRD.',
                        'You forgot the opt-out link in the outreach email.',
                        'No, reject the item on queue overflow.'):
            for source in ('claude', 'claude', 'codex'):
                self.send(source, prompt=message)
        self.send('codex', prompt='Review PRD acceptance criteria and outreach email.')
        report = self.status()
        self.assertEqual(report['counts'], dict(work=6, corrections=6, lessons=3, audit=3))
        self.assertEqual(report['activation'], 'manual')
        self.assertEqual(report['harnesses']['codex']['tips'], 0)
        self.assertFalse(self.status(self.other)['initialized'])

    def test_usage_missing_invalid_zero_and_measured(self):
        for usage, expected in [({}, None), ({'total_tokens': False}, None),
                                ({'total_tokens': 0}, 0), ({'input_tokens': 12, 'output_tokens': 4}, 16),
                                ({'input_tokens': 9}, None)]:
            self.send('codex', 'Stop', usage=usage, stop_hook_active=False)
            self.assertEqual(self.status()['harnesses']['codex']['last_stop_tokens'], expected)
        usage = dict(input_tokens=1, output_tokens=2)
        self.send('claude', 'Stop', usage=usage)
        self.assertIsNone(self.status()['harnesses']['claude']['last_stop_tokens'])
        self.send('claude', 'Stop', usage=dict(usage, cache_creation_input_tokens=3, cache_read_input_tokens=4))
        self.assertEqual(self.status()['harnesses']['claude']['last_stop_tokens'], 10)

    def test_fail_open_and_concurrent_delivery(self):
        raw_event = json.dumps(dict(cwd=str(self.app), hook_event_name='Stop', session_id='PRIVATE')).encode()
        for raw in (b'invalid PRIVATE', b'[]', b'x' * 1000000, raw_event[:-1] + b',"usage": NaN}',
                    raw_event[:-1] + b',"session_id":"two"}', raw_event + b' ' * daily.MAX_EVENT):
            self.assertEqual(self.invoke('hook', 'claude', raw=raw), b'')
        self.assertFalse(self.status()['initialized'])
        self.send('claude', prompt=['PRIVATE'])
        self.send('claude', prompt='PRIVATE', cwd=self.home)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i: self.send('claude', prompt='hello'), range(8)))
        report = self.status()
        self.assertEqual(report['harnesses']['claude']['errors'], 1)
        self.assertEqual(report['harnesses']['claude']['events']['UserPromptSubmit'], 9)
        db = sqlite3.connect(report['database'])
        try:
            db.execute('BEGIN IMMEDIATE')
            self.send('claude', prompt='PRIVATE')
        finally:
            db.close()
        self.assertNotIn(b'PRIVATE', Path(report['database']).read_bytes())

    def test_concurrent_duplicate_corrections_on_first_event(self):
        def send(i):
            self.send('codex', session=str(i % 2), prompt='You missed empty input again.')
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(send, range(8)))
        report = self.status(command='doctor')
        self.assertEqual(report['counts'], dict(work=2, corrections=2, lessons=1, audit=1))
        self.assertEqual(report['harnesses']['codex']['duplicates'], 6)
        self.assertEqual(report['harnesses']['codex']['tips'], 0)


class Classification(unittest.TestCase):
    def test_ambiguous_metadata_not_success(self):
        event = dict(hook_event_name='PostToolUse', tool_name='Bash', cwd='/app',
                     tool_input={'command': 'npm test'})
        for response in (dict(exit_code=0, success=False), dict(exit_code=0, exitCode=1),
                         dict(exit_code=0, metadata={'exit_code': 1}), dict(success=True, timed_out=True),
                         dict(exit_code=None), dict(exit_code=0, backgroundTaskId='task')):
            for source in ('claude', 'codex'):
                result = check(dict(event, tool_response=response), source)
                assert result is not None
                self.assertEqual(result.outcome, 'unknown')

    def test_specific_natural_variants_agree(self):
        for left, right in [('the prd is missing acceptance criteria.', 'you forgot acceptance criteria in the prd.'),
                            ('you forgot to include the acceptance criteria in the prd.', 'the prd lacks acceptance criteria.'),
                            ('you forgot to include a call to action in the outreach email.', 'the outreach email is missing a cta.'),
                            ('you omitted the sources from the report.', 'the report lacks citations.'),
                            ('you forgot to handle empty input.', 'you missed the empty input case.'),
                            ('you left out the opt-out link in the outreach email.', 'the outreach email is missing an opt-out link.'),
                            ('no, reject the item on queue overflow.', 'correction: on queue overflow reject the item.')]:
            self.assertIsNotNone(daily.correction(left))
            self.assertEqual(daily.correction(left), daily.correction(right))

    def test_non_check_actions_not_counted(self):
        for command in ('pytest --help', 'npm test --version', 'pytest --collect-only', 'go test -h'):
            self.assertIsNone(check(dict(hook_event_name='PostToolUse', tool_name='Bash', cwd='/app',
                                         tool_input={'command': command}, tool_response={'exit_code': 0}), 'codex'))
