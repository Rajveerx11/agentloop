"""Disposable launcher and real local unit checks; no live clients or model calls."""
import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile
from time import perf_counter
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]


class Task(NamedTuple):
    module: str
    feedback: str
    broken: str
    fixed: str
    cases: str


# Only these reviewed local fixtures are executed. Hook JSON is never a command.
TASKS = (
    Task('empty_input', 'This still fails on empty input.',
         "def parse(s): return s.split(',')",
         "def parse(s): return s.split(',') if s else []",
         "self.assertEqual(parse('a,b'), ['a', 'b'])\n        self.assertEqual(parse(''), [])"),
    Task('empty_input', 'You skipped the empty input case.',
         'def parse(s): return len(s.split("/"))',
         'def parse(s): return len(s.split("/")) if s else 0',
         "self.assertEqual(parse('x/y'), 2)\n        self.assertEqual(parse(''), 0)"),
    Task('queue_overflow', 'The queue must reject incoming items when full.',
         'def offer(q, x): q.append(x); return True',
         'def offer(q, x):\n    if len(q) >= 2: return False\n    q.append(x)\n    return True',
         'q = [2]\n        self.assertTrue(offer(q, 5))\n        self.assertFalse(offer(q, 7))\n        self.assertEqual(q, [2, 5])'),
    Task('queue_overflow', 'On queue overflow, always reject the new item.',
         'def reserve(used, size, limit): return used < limit',
         'def reserve(used, size, limit): return used + size <= limit',
         'self.assertTrue(reserve(8, 2, 10))\n        self.assertFalse(reserve(8, 3, 10))'),
)


def demo(home: Path) -> dict:
    env = dict(HOME=str(home), PATH='/usr/bin')
    app, other = home / 'Projects/app', home / 'Projects/quiet'
    app.mkdir(parents=True)
    other.mkdir()
    subprocess.run(['/usr/bin/python3', '-ISB', 'install_daily.py'], cwd=ROOT, env=env,
                   capture_output=True, check=True, timeout=10)
    launcher = home / '.local/bin/agentloop'
    timings = []
    exits = []

    def send(cwd, session, source, name, **fields):
        event = dict(cwd=str(cwd), hook_event_name=name, session_id=session, **fields)
        start = perf_counter()
        result = subprocess.run([launcher, 'hook', source], cwd=cwd, env=env, input=json.dumps(event).encode(),
                                capture_output=True, check=True, timeout=3)
        timings.append(1000 * (perf_counter() - start))
        if result.stdout or result.stderr:
            raise RuntimeError('unexpected hook output')

    def status(cwd):
        return json.loads(subprocess.check_output([launcher, 'status'], cwd=cwd, env=env, timeout=3))

    for index, task in enumerate(TASKS):
        cwd = app / str(index)
        cwd.mkdir()
        source = ('claude', 'codex')[index % 2]
        session = f'PRIVATE-session-{index}'
        module = cwd / (task.module + '.py')
        test = 'test_' + task.module
        (cwd / (test + '.py')).write_text(f'import unittest\nfrom {task.module} import *\n'
                                         f'class Check(unittest.TestCase):\n    def test_contract(self):\n        {task.cases}\n')
        cmd = ['python3', '-B', '-S', '-m', 'unittest', test]
        attempts = []
        for n, implementation in enumerate((task.broken, task.fixed)):
            module.write_text(implementation + '\n')
            if n:
                send(cwd, session, source, 'PostToolUse', tool_use_id='PRIVATE-edit', tool_name='Edit',
                     tool_input=dict(file_path=str(module), new_string='PRIVATE-source'),
                     tool_response=dict(success=module.read_text() == implementation + '\n'))
            check = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=5)
            attempts.append(check.returncode)
            if check.returncode != (0 if n else 1) or (b'OK' if n else b'FAILED (failures=1)') not in check.stderr:
                raise RuntimeError('unexpected fixture check')
            name = 'PostToolUseFailure' if not n and source == 'claude' else 'PostToolUse'
            send(cwd, session, source, name, tool_name='Bash', tool_use_id=f'PRIVATE-check-{n}',
                 tool_input=dict(command=' '.join(cmd)), tool_response=dict(exit_code=check.returncode,
                 stderr=check.stderr.decode(), stdout='PRIVATE-output'))
            if not n:
                send(cwd, session, source, 'UserPromptSubmit', prompt=task.feedback)
        send(cwd, session, source, 'Stop')
        exits.append(attempts)
    send(other, 'PRIVATE-session-0', 'claude', 'UserPromptSubmit', prompt='Please review PRIVATE-draft.')
    send(app, 'PRIVATE-new', 'codex', 'UserPromptSubmit', prompt='Review queue overflow and empty input.')
    report, quiet = status(app), status(other)
    for record in (report, quiet):
        db = Path(record['database'])
        if not db.is_relative_to(home) or db.stat().st_mode & 0o077:
            raise RuntimeError('unexpected storage location or mode')
        raw = db.read_bytes()
        if any(marker in raw for marker in (b'PRIVATE', b'AssertionError', b'def parse', b'python3 -B',
                                             *(task.feedback.encode() for task in TASKS))):
            raise RuntimeError('unexpected private marker')
    rows = report['harnesses'].values()
    offline = report['offline']
    return dict(exits=exits, links=sum(r['corroborated'] for r in rows), activation=report['activation'],
                proposal_count=len(report['proposals']), other_corrections=quiet['counts']['corrections'],
                tips=sum(r['tips'] for r in rows), errors=sum(r['errors'] for r in rows),
                offline_states=[r['state'] for r in offline], eligible=sum(r['eligible'] for r in offline),
                positives=sum(r['positives'] for r in offline), negatives=sum(r['negatives'] for r in offline),
                hook_calls=len(timings), median_ms=round(median(timings), 2), max_ms=round(max(timings), 2))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(demo(Path(folder).resolve()), sort_keys=True))
