"""Opt-in pilot subprocess boundary. Never persist or echo native CLI output."""
from dataclasses import dataclass
import json
import os
import re
import subprocess
import tempfile

from .contracts import ROOT, ImportProblem, _unique_keys, count

MODELS = {'claude': 'sonnet', 'codex': 'default'}
MODEL_IDS = {
    'claude': re.compile(r'claude-sonnet-[0-9.-]{1,24}'),
    'codex': re.compile(r'default|gpt-\d+(?:\.\d+)?(?:-(?:codex|mini|astra|\d+k?)){0,3}'),
}
STATUS = {'claude': ['auth', 'status', '--json'], 'codex': ['login', 'status']}
LOGIN_RESULTS = {'ok', 'not-logged-in', 'login-status-failed', 'chatgpt-login-unconfirmed',
                 'claude-ai-login-unconfirmed', 'subscription-unconfirmed', 'login-check-unavailable'}
FLAGS = {
    'claude': ['--print', '--output-format', 'json', '--safe-mode', '--restricted',
               '--no-session-persistence', '--strict-mcp-config', '--disable-slash-commands',
               '--tools', '', '--system-prompt', 'Select one patch. No tools. Return one letter.',
               '--effort', 'low', '--model', MODELS['claude']],
    'codex': ['exec', '--json', '--ephemeral', '--ignore-user-config', '--sandbox', 'read-only',
              '-c', 'forced_login_method="chatgpt"', '-c', 'model_reasoning_effort="low"',
              '-c', 'features.shell_tool=false', '-c', 'features.hooks=false',
              '-c', 'features.memories=false', '-c', 'features.multi_agent=false',
              '-c', 'web_search="disabled"', '-c', 'project_doc_max_bytes=0',
              '-'],
}


@dataclass(frozen=True)
class Answer:
    status: str
    choice: str | None = None
    model: str | None = None
    inputs: int | None = None
    outputs: int | None = None
    read: int | None = None
    created: int | None = None
    reasoning: int | None = None

    @property
    def total(self) -> int | None:
        # Claude input excludes both cache buckets. Codex input includes cache hits.
        if self.inputs is None or self.outputs is None:
            return None
        if self.model and not self.model.startswith('claude-'):
            return self.inputs + self.outputs
        if self.read is not None and self.created is not None:
            return self.inputs + self.outputs + self.read + self.created
        return None


def _run(tool: str, args: list[str], text: str, timeout: int = 60) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        env = {k: os.environ[k] for k in ('HOME', 'PATH', 'USER') if k in os.environ}
        env.update(TMPDIR=folder, NO_COLOR='1', DISABLE_AUTOUPDATER='1',
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', CLAUDE_CODE_DISABLE_AUTO_MEMORY='1')
        return subprocess.run([tool, *args], input=text.encode(), cwd=folder, env=env,
                              capture_output=True, timeout=timeout, umask=0o077)


def login(tool: str) -> str:
    """Inspect only auth mode via the vendor CLI; no account details leave this function."""
    try:
        result = _run(tool, STATUS[tool], '', timeout=15)
        if result.returncode:
            if b'not logged in' in (result.stdout + result.stderr).lower():
                return 'not-logged-in'
            return 'login-status-failed'
        if tool == 'codex':
            if re.search(rb'Logged in (using|with) ChatGPT\b', result.stdout + result.stderr):
                return 'ok'
            return 'chatgpt-login-unconfirmed'
        auth = json.loads(result.stdout)
        if auth.get('loggedIn') is not True:
            return 'not-logged-in'
        if auth.get('authMethod') != 'claude.ai' or auth.get('apiProvider') != 'firstParty':
            return 'claude-ai-login-unconfirmed'
        if auth.get('subscriptionType') not in ('max', 'pro', 'team', 'enterprise'):
            return 'subscription-unconfirmed'
        return 'ok'
    except (ValueError, AttributeError, RecursionError, OSError, subprocess.TimeoutExpired):
        return 'login-check-unavailable'


ERROR_MARKERS = {
    b'usage limit': 'usage-limit', b'rate limit': 'rate-limit', b'hit your limit': 'usage-limit',
    b'invalid api key': 'invalid-auth', b'401 unauthorized': 'http-401', b'403 forbidden': 'http-403',
    b'429 too many': 'http-429', b'not logged in': 'not-logged-in', b'authentication': 'auth-error',
    b'model is not supported': 'model-unsupported', b'not supported': 'unsupported',
    b'unknown option': 'unknown-option', b'unknown feature': 'unknown-feature',
    b'not a trusted': 'untrusted-cwd', b'unexpected argument': 'invalid-flag',
    b'connection': 'connection-error', b'error sending request': 'request-failed',
    b'failed to connect': 'connect-failed', b'quota': 'quota', b'not available': 'unavailable',
}
FAILURES = {'timeout', 'launch-failed', 'cli-error', 'unexpected-model', 'extra-action',
            'invalid-protocol', *ERROR_MARKERS.values()}


def _failure(result: subprocess.CompletedProcess) -> Answer:
    raw = (result.stdout + result.stderr).lower()
    for marker, code in ERROR_MARKERS.items():
        if marker in raw:
            return Answer(code)
    return Answer('cli-error')


def decode(tool: str, result: subprocess.CompletedProcess, *, source: list[str] | None = None) -> Answer:
    if result.returncode:
        return _failure(result)
    try:
        if tool == 'claude':
            row = json.loads(result.stdout, object_pairs_hook=_unique_keys)
            if row['type'] != 'result' or row['is_error'] is not False or row['subtype'] != 'success':
                return _failure(result)
            if row['num_turns'] != 1 or row.get('permission_denials'):
                return Answer('extra-action')
            model, = row['modelUsage'].keys()
            if not MODEL_IDS[tool].fullmatch(model):
                return Answer('unexpected-model')
            text, usage = row['result'], row.get('usage', {})
        else:
            rows = [json.loads(line, object_pairs_hook=_unique_keys)
                    for line in result.stdout.splitlines()]
            if [r['type'] for r in rows[:2]] != ['thread.started', 'turn.started'] or (
                    rows[-1]['type'] != 'turn.completed'):
                return _failure(result)
            messages = []
            for row in rows[2:-1]:
                if (row['type'] not in ('item.started', 'item.completed')
                        or row['item']['type'] not in ('agent_message', 'reasoning')):
                    return Answer('extra-action')
                if row['type'] == 'item.completed' and row['item']['type'] == 'agent_message':
                    messages.append(row['item']['text'])
            text, = messages
            models = {r['model'] for r in rows if 'model' in r}
            if len(models) > 1:
                return Answer('unexpected-model')
            model = next(iter(models), MODELS['codex'])
            if not MODEL_IDS[tool].fullmatch(model):
                return Answer('unexpected-model')
            usage = rows[-1].get('usage', {})

        def tokens(field: str) -> int | None:
            return count(usage[field], 'usage') if field in usage else None

        choice = text.strip()
        valid = choice in ('A', 'B', 'C')
        if source is not None:
            block = re.fullmatch(r'```(?:python|py)?\s*\n(.*?)\n```', choice, re.S)
            if block:
                choice = block[1].strip()
            valid = choice.startswith('def solve(') and len(choice.encode()) <= 8192
        answer = Answer('ok' if valid else 'invalid-answer',
                      choice if valid and source is None else None, model,
                      tokens('input_tokens'), tokens('output_tokens'),
                      tokens('cached_input_tokens' if tool == 'codex' else 'cache_read_input_tokens'),
                      tokens('cache_creation_input_tokens'), tokens('reasoning_output_tokens'))
        if (tool == 'codex' and answer.inputs is not None and (answer.read or 0) > answer.inputs):
            return Answer('invalid-protocol')
        if answer.total is not None:
            count(answer.total, 'usage')
        if source is not None and valid:
            source.append(choice)
        return answer
    except (KeyError, ValueError, TypeError, AttributeError, ImportProblem, RecursionError):
        return Answer('invalid-protocol')


def ask(tool: str, text: str) -> Answer:
    try:
        return decode(tool, _run(tool, FLAGS[tool], text))
    except subprocess.TimeoutExpired:
        return Answer('timeout')
    except OSError:
        return Answer('launch-failed')


def solve(tool: str, text: str) -> tuple[Answer, str | None]:
    """One restricted request. Separate transient code from persistable metrics."""
    flags = FLAGS[tool].copy()
    if tool == 'claude':
        flags[flags.index('--system-prompt') + 1] = 'Write one short Python function. No tools.'
    source: list[str] = []
    try:
        answer = decode(tool, _run(tool, flags, text, timeout=35), source=source)
    except subprocess.TimeoutExpired:
        answer = Answer('timeout')
    except OSError:
        answer = Answer('launch-failed')
    return answer, source[0] if source else None
