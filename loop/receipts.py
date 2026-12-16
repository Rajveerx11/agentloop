"""Optional daily-only diagnostics, separate from learning and release evidence."""

from pathlib import Path
import sqlite3

from .links import digest as _key, prepare as prepare_links
from . import provisional
from .release import activation_mode
from .signals import Check
from .store import inspect_daily

SOURCES = ('claude', 'codex')
EVENTS = ('UserPromptSubmit', 'PostToolUse', 'PostToolUseFailure', 'Stop')


def prepare(db: sqlite3.Connection) -> None:
    # Additive, like activation_policy. Older v5 readers ignore these tables.
    db.execute('''CREATE TABLE IF NOT EXISTS hook_receipts (
        project TEXT, source TEXT, event TEXT, deliveries INTEGER NOT NULL, seen TEXT NOT NULL,
        errors INTEGER NOT NULL, last_error TEXT, duplicates INTEGER NOT NULL,
        tips INTEGER NOT NULL, tip_bytes INTEGER NOT NULL, stop_tokens INTEGER,
        PRIMARY KEY(project,source,event)) WITHOUT ROWID''')
    db.execute('''CREATE TABLE IF NOT EXISTS hook_checks (
        seq INTEGER PRIMARY KEY, project TEXT NOT NULL, source TEXT NOT NULL, call_id TEXT NOT NULL,
        session_key TEXT NOT NULL, retry_key TEXT NOT NULL, family TEXT NOT NULL,
        outcome TEXT NOT NULL, recovery INTEGER NOT NULL, UNIQUE(project,source,call_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS hook_retry ON hook_checks(retry_key,seq)')
    prepare_links(db)
    provisional.prepare(db)
    db.execute('''CREATE TABLE IF NOT EXISTS hook_detector (
        project TEXT, source TEXT, category TEXT, n INTEGER NOT NULL,
        PRIMARY KEY(project,source,category)) WITHOUT ROWID''')


def record(db: sqlite3.Connection, project: str, source: str, name: str, *,
           error: str | None = None, duplicate: bool = False, size: int = 0,
           tokens: int | None = None) -> None:
    db.execute('''INSERT INTO hook_receipts VALUES (?,?,?,1,CURRENT_TIMESTAMP,?,?,?,?,?,?)
        ON CONFLICT(project,source,event) DO UPDATE SET
        deliveries=deliveries+1, seen=excluded.seen, errors=errors+excluded.errors,
        last_error=coalesce(excluded.last_error,last_error), duplicates=duplicates+excluded.duplicates,
        tips=tips+excluded.tips, tip_bytes=tip_bytes+excluded.tip_bytes, stop_tokens=excluded.stop_tokens''',
        (project, source, name, error is not None, error, duplicate, size > 0, size, tokens))


def add_check(db: sqlite3.Connection, project: str, source: str, session: str,
              call: str, directory: str, result: Check) -> int | None:
    session_key = _key(project, source, session)
    call_id = _key(session_key, call)
    retry = _key(project, source, session, directory, result.command)
    previous = db.execute('''SELECT outcome FROM hook_checks WHERE retry_key=?
        AND outcome IN ('failed','passed') ORDER BY seq DESC LIMIT 1''', (retry,)).fetchone()
    recovered = result.outcome == 'passed' and previous is not None and previous[0] == 'failed'
    added = db.execute('''INSERT INTO hook_checks
        (project,source,call_id,session_key,retry_key,family,outcome,recovery)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(project,source,call_id) DO NOTHING''',
        (project, source, call_id, session_key, retry, result.family, result.outcome, recovered))
    return added.lastrowid if added.rowcount else None


def _summary(db: sqlite3.Connection | None, project: str, source: str) -> dict:
    checks = dict(passed=0, failed=0, unknown=0, recoveries=0)
    row: dict = dict(events={}, last_seen=None, errors=0, last_errors={}, duplicates=0,
               detector=dict(ordinary=0, abstained=0, accepted=0), corroborated=0,
               tips=0, tip_bytes=0, last_stop_tokens=None, checks=checks, recurring_failures=[])
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hook_receipts'").fetchone():
        return row
    scope = (project, source)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='hook_links'").fetchone():
        row['corroborated'] = db.execute('''SELECT count(*) FROM hook_links JOIN work USING(project,task_id)
            WHERE project=? AND source=?''', scope).fetchone()[0]
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='hook_detector'").fetchone():
        row['detector'].update(db.execute('SELECT category,n FROM hook_detector WHERE project=? AND source=?', scope))
    for name, n, seen, errors, error, dup, tips, size, tokens in db.execute('''
            SELECT event,deliveries,seen,errors,last_error,duplicates,tips,tip_bytes,stop_tokens
            FROM hook_receipts WHERE project=? AND source=? ORDER BY seen''', scope):
        row['events'][name] = n
        row['last_seen'] = seen
        row['errors'] += errors
        if error:
            row['last_errors'][name] = error
        row['duplicates'] += dup
        row['tips'] += tips
        row['tip_bytes'] += size
        if name == 'Stop':
            row['last_stop_tokens'] = tokens
    for outcome, n, recovered in db.execute('''SELECT outcome,count(*),sum(recovery) FROM hook_checks
            WHERE project=? AND source=? GROUP BY outcome''', scope):
        checks[outcome] = n
        checks['recoveries'] += recovered
    row['recurring_failures'] = [family for family, in db.execute('''SELECT family FROM hook_checks
        WHERE project=? AND source=? AND outcome='failed' GROUP BY family
        HAVING count(DISTINCT session_key)>=2 ORDER BY family''', scope)]
    return row


def historical(db: sqlite3.Connection | None, project: str, source: str) -> dict:
    row: dict = dict(tools=0, prompts=0, corrections=0, checks={}, basis={}, first=None, last=None)
    if db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE name='history_evidence'").fetchone():
        for kind, basis, outcome, fact, n, first, last in db.execute('''
                SELECT kind,basis,outcome,fact IS NOT NULL,count(*),min(at),max(at)
                FROM history_evidence WHERE project=? AND source=? GROUP BY 1,2,3,4''', (project, source)):
            row[kind] += n
            row['basis'][basis] = row['basis'].get(basis, 0) + n
            row['corrections'] += fact * n
            if outcome:
                row['checks'][outcome] = row['checks'].get(outcome, 0) + n
            row['first'] = min(row['first'] or first, first)
            row['last'] = max(row['last'] or last, last)
    return row


def status(path: Path, project: str, doctor: bool) -> dict:
    with inspect_daily(path) as db:
        counts = {name: db.execute(f'SELECT count(*) FROM {name} WHERE project=?', (project,)).fetchone()[0]
                  if db else 0 for name in ('work', 'corrections', 'lessons', 'audit')}
        proposals = db.execute('SELECT rule,version FROM lessons WHERE project=?', (project,)).fetchall() if db else []
        harnesses = {source: _summary(db, project, source) for source in SOURCES}
        report: dict = dict(project=project, database=str(path), initialized=db is not None,
                      activation=activation_mode(db, project) if db else 'manual',
                      counts=counts, proposals=proposals, harnesses=harnesses, offline=provisional.results(db, project),
                      historical={s: historical(db, project, s) for s in SOURCES})
        if doctor:
            if db and (db.execute('PRAGMA quick_check').fetchall() != [('ok',)]
                       or db.execute('PRAGMA foreign_key_check').fetchone()):
                raise ValueError('store check failed')
            report['diagnostics'] = {}
            for source, row in harnesses.items():
                events = row['events']
                unseen = [e for e in EVENTS if e not in events
                          and not (source == 'codex' and e == 'PostToolUseFailure')]
                delivery = 'idle' if not events else 'observed'
                if events and any(e != 'PostToolUseFailure' for e in unseen):
                    delivery = 'missing-events'
                if row['errors']:
                    delivery = 'hook-errors'
                feedback = db.execute("SELECT count(*) FROM work WHERE project=? AND source=? AND status='user-correction'",
                                      (project, source)).fetchone()[0] if db else 0
                report['diagnostics'][source] = dict(prompt_seen='UserPromptSubmit' in events,
                    unseen_events=unseen, delivery=delivery, feedback=feedback, client_trust='not verified')
        return report
