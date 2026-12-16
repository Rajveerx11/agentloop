"""Corroborate a correction with an ordered, focused recheck, not causal proof."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from .attribution import PATHS
from .signals import Check, _outcome


def digest(*parts: str) -> str:
    return sha256(json.dumps(parts).encode()).hexdigest()


def prepare(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS hook_pending (
        session_key TEXT PRIMARY KEY, directory TEXT NOT NULL, failed INTEGER NOT NULL REFERENCES hook_checks,
        topic TEXT NOT NULL, task_id TEXT, edit TEXT, started INTEGER NOT NULL) WITHOUT ROWID''')
    db.execute('CREATE INDEX IF NOT EXISTS hook_started ON hook_pending(started)')
    db.execute('''CREATE TABLE IF NOT EXISTS hook_edits (
        call_id TEXT PRIMARY KEY) WITHOUT ROWID''')
    db.execute('''CREATE TABLE IF NOT EXISTS hook_links (
        project TEXT, task_id TEXT, failed INTEGER NOT NULL UNIQUE REFERENCES hook_checks,
        edit TEXT NOT NULL UNIQUE REFERENCES hook_edits, passed INTEGER NOT NULL UNIQUE REFERENCES hook_checks,
        PRIMARY KEY(project,task_id), FOREIGN KEY(project,task_id) REFERENCES work) WITHOUT ROWID''')


# A single named test and matching implementation module, not a broad suite,
# arbitrary path substring, tool failure, collection or a rewritten test.
TOPICS = {'empty_input': 'input-empty', 'queue_overflow': 'queue-overflow',
          'duplicate_records': 'record-duplicates'}
FOCUSED = re.compile(r'(?:pytest|python(?:3)?(?: -[BIS]+)* -m (?:pytest|unittest)) test_([a-z_]+)(?:\.py)?')


def _exit(event: dict) -> int | None:
    response = event.get('tool_response')
    if isinstance(response, dict):
        # check() has already rejected conflicting or malformed results.
        for field in ('exit_code', 'exitCode'):
            if type(response.get(field)) is int:
                return response[field]
    return None


def advance(db: sqlite3.Connection, project: str, source: str, session: str, directory: Path,
            event: dict, *, task: str | None = None, check: Check | None = None,
            seq: int | None = None) -> None:
    scope = digest(project, source, session)
    location = digest(scope, str(directory))
    name = event['hook_event_name']
    edit = event.get('tool_name') in ('Edit', 'Write', 'MultiEdit', 'write_file', 'apply_patch')
    if not check and not edit and name not in ('Stop', 'UserPromptSubmit'):
        return
    db.execute('DELETE FROM hook_pending WHERE started < unixepoch()-900')
    pending = db.execute('''SELECT failed,topic,task_id,edit FROM hook_pending
        WHERE session_key=? AND directory=? AND started<=unixepoch()''', (scope, location)).fetchone()
    if check:
        match = FOCUSED.fullmatch(check.command)
        if seq and check.outcome == 'failed' and _exit(event) == 1 and match and match[1] in TOPICS:
            db.execute('''INSERT OR REPLACE INTO hook_pending VALUES (?,?,?,?,NULL,NULL,unixepoch())''',
                       (scope, location, seq, match[1]))
            return
        if seq and pending and pending[3] and check.outcome == 'passed' and _exit(event) == 0:
            db.execute('''INSERT INTO hook_links
                SELECT ?,?,f.seq,?,p.seq FROM hook_checks f JOIN hook_checks p USING(retry_key)
                WHERE f.seq=? AND p.seq=? AND p.recovery=1''',
                       (project, pending[2], pending[3], pending[0], seq))
    elif name == 'UserPromptSubmit' and pending and task and not pending[2]:
        if db.execute("SELECT 1 FROM work WHERE project=? AND task_id=? AND trigger=? AND status='user-correction'",
                      (project, task, TOPICS[pending[1]])).fetchone():
            db.execute('UPDATE hook_pending SET task_id=? WHERE session_key=?', (task, scope))
            return
    elif edit and name.startswith('PostTool'):
        call = event.get('tool_use_id')
        if isinstance(call, str) and call.strip():
            identity = digest(scope, call)
            fresh = db.execute('INSERT OR IGNORE INTO hook_edits VALUES (?)', (identity,)).rowcount
            args = event['tool_input']
            paths = [args[k] for k in PATHS if isinstance(args, dict) and k in args]
            response = event.get('tool_response')
            if (fresh and pending and pending[2] and not pending[3] and len(paths) == 1
                    and Path(paths[0]).name == pending[1] + '.py' and isinstance(response, dict)
                    and response.get('success') is True and _outcome(event, source) == 'passed'):
                db.execute('UPDATE hook_pending SET edit=? WHERE session_key=?', (identity, scope))
                return
    # Stop, a new prompt, mismatched edit or another check ends the chain.
    db.execute('DELETE FROM hook_pending WHERE session_key=?', (scope,))
