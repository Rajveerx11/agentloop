"""Local hook integration. Never execute project code, commands or model calls."""

import json
import os
from pathlib import Path
import re
import sqlite3
import sys

from .attribution import TOOLS, key, normalized, resolve, scope
from .contracts import ImportProblem, ROOT, _unique_keys
from .feedback import Fact, classify
from .lessons import mine
from .links import advance, digest
from .provisional import BUDGET, drain_one, enqueue
from .receipts import EVENTS, SOURCES, add_check, prepare, record, status
from .release import activation_mode, set_activation_mode, tips
from .signals import check, correction, matches, stop_tokens
from .store import transaction

PROJECTS = Path.home() / 'Projects'
DATA = ROOT / '.agentloop' / 'daily'
MAX_EVENT = 512 * 1024


def _invalid_number(value: str):
    raise ValueError('invalid JSON number')


def remember(db: sqlite3.Connection, project: str, source: str, session: str, values: Fact) -> str | None:
    trigger, edge, obj, effect = values
    task = 'feedback-' + digest(project, source, session, trigger, edge, obj)[:32]
    # A correction is not a graded task. Never infer success, time or token counts.
    state = 'user-correction'
    existing = db.execute('SELECT effect FROM corrections WHERE project=? AND task_id=?', (project, task)).fetchone()
    if existing:
        if existing[0] == effect:
            return None
        # Preserve the original immutable evidence. The opposing effect vetoes
        # this operand in derive/show; it can never count as independent support.
        state = 'feedback-conflict'
        task = 'conflict-' + digest(task, effect)[:32]
        if db.execute('SELECT 1 FROM work WHERE project=? AND task_id=? AND status=?',
                      (project, task, state)).fetchone():
            return None
    if db.execute('''SELECT 1 FROM reserved WHERE project=? AND task_id=?
                     UNION ALL SELECT 1 FROM dispatch WHERE project=? AND task_id=?
                     UNION ALL SELECT 1 FROM events WHERE project=? AND task_id=?''', (project, task) * 3).fetchone():
        raise ValueError('reserved task')
    db.execute('INSERT INTO work(project, task_id, source, trigger, outcome, status, bytes, ms) '
               'VALUES (?,?,?,?,?,?,0,0)', (project, task, source, trigger, 'not_run', state))
    db.execute('INSERT INTO corrections VALUES (?,?,?,?,?)', (project, task, edge, obj, effect))
    proposals = mine(db, project, only_trigger=trigger)
    enqueue(db, project, trigger, proposals)
    return task


def _process(db: sqlite3.Connection, project: str, source: str, event: dict, directory: Path) -> dict | None:
    name = event['hook_event_name']
    session = event.get('session_id')
    if not isinstance(session, str) or not session.strip():
        raise ValueError('missing session')
    duplicate = False
    tokens = None
    advice = ''
    task = result = seq = None
    if name == 'Stop':
        tokens = stop_tokens(event, source)
    elif name == 'UserPromptSubmit':
        prompt = event.get('prompt')
        if not isinstance(prompt, str) or len(prompt) > 16000:
            raise ValueError('invalid prompt')
        prompt = prompt.strip().lower()
        decision = classify(prompt)
        db.execute('''INSERT INTO hook_detector VALUES (?,?,?,1)
            ON CONFLICT(project,source,category) DO UPDATE SET n=n+1''', (project, source, decision.category))
        if decision.values:
            task = remember(db, project, source, session, decision.values)
            duplicate = task is None
        elif not prompt.startswith('correction:'):
            words = set(re.findall('[a-z0-9]+', prompt))
            for trigger, in db.execute('SELECT DISTINCT trigger FROM lessons WHERE project=? ORDER BY trigger', (project,)):
                if matches(trigger, words):
                    advice = tips(db, project, trigger, source, BUDGET)['text']
                    if advice:
                        break
    else:
        result = check(event, source)
        if result:
            call = event.get('tool_use_id')
            if not isinstance(call, str) or not call.strip():
                advance(db, project, source, session, directory, event, check=result)
                record(db, project, source, name, error='missing-tool-id')
                return None
            seq = add_check(db, project, source, session, call, event['cwd'], result)
            duplicate = seq is None
    if not duplicate:
        advance(db, project, source, session, directory, event, task=task, check=result, seq=seq)
    record(db, project, source, name, duplicate=duplicate, size=len(advice.encode()), tokens=tokens)
    drain_one(db, project)
    if advice:
        return {'hookSpecificOutput': {'hookEventName': name, 'additionalContext': 'Approved project advice: ' + advice}}
    return None


def handle(event: dict, source: str, projects: Path = PROJECTS, data: Path = DATA) -> dict | None:
    if not isinstance(event, dict) or source not in SOURCES:
        return None
    name = event.get('hook_event_name')
    if name not in EVENTS or (source == 'codex' and name == 'PostToolUseFailure'):
        return None
    if name.startswith('PostTool'):
        tool = event.get('tool_name')
        if tool not in TOOLS[source]:
            return None
        args = event.get('tool_input')
        if source == 'codex' and isinstance(args, str) and args.lstrip().startswith('{'):
            try:
                event = dict(event, tool_input=json.loads(args, object_pairs_hook=_unique_keys, parse_constant=_invalid_number))
            except (ValueError, ImportProblem, RecursionError):
                return None
    target = resolve(event, projects)
    if not target:
        return None
    project = key(target.root)
    event = normalized(event, target)
    with transaction(data / (project + '.db'), timeout=0.2, current_only=True) as db:
        prepare(db)
        db.execute('SAVEPOINT delivery')
        try:
            return _process(db, project, source, event, target.directory)
        except Exception as exc:
            db.execute('ROLLBACK TO delivery')
            record(db, project, source, name, error='invalid-event' if isinstance(exc, ValueError) else 'processing')
            return None


def main():
    os.umask(0o077)
    args = sys.argv[1:]
    hook = args[:1] == ['hook']
    try:
        if hook:
            raw = sys.stdin.buffer.read(MAX_EVENT + 1)
            if len(raw) > MAX_EVENT or len(args) != 2:
                return
            event = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys, parse_constant=_invalid_number)
        else:
            if args not in (['ensure'], ['status'], ['doctor'], ['activation'], ['activation', 'auto'], ['activation', 'manual']):
                raise SystemExit('usage: agentloop ensure | status | doctor | activation [auto|manual]')
            project = scope(os.getcwd(), PROJECTS)
            if not project:
                if args[0] == 'activation':
                    raise SystemExit('Run inside a project under ~/Projects')
                return
            if args == ['activation', 'auto'] and not sys.stdin.isatty():
                raise SystemExit('Enable auto-apply from an interactive terminal')
        if DATA.resolve() != DATA or (DATA.exists() and DATA.stat().st_mode & 0o077):
            raise PermissionError('expected private AgentLoop directory')
        if not hook and args[0] in ('status', 'doctor'):
            path = DATA / (project + '.db')
            if args[0] == 'doctor':
                from .doctor import diagnose
                print(json.dumps(diagnose(path, project)))
            else:
                print(json.dumps(status(path, project, False)))
            return
        if not hook:
            DATA.mkdir(parents=True, mode=0o700, exist_ok=True)
        if hook:
            result = handle(event, args[1])
            if result:
                print(json.dumps(result))
        else:
            path = DATA / (project + '.db')
            with transaction(path) as db:
                if args[0] == 'activation':
                    if len(args) == 2:
                        set_activation_mode(db, project, args[1])
                    print(activation_mode(db, project))
    except Exception:
        if not hook:
            raise SystemExit('AgentLoop: check private directory, database version, permissions and locks') from None
        # No untrusted input or raw diagnostics in a model-visible hook response.
        return


if __name__ == '__main__':
    main()