"""Personal releases, projected from the same append-only log as rollback."""
import json
import sqlite3
import sys

from .contracts import ImportProblem, count, label
from .evaluation import Trial, metrics, used
from .lessons import Key, audit, lesson, show


def active(db: sqlite3.Connection, project: str, rule: str) -> int | None:
    row = db.execute('''SELECT detail FROM audit WHERE project=? AND rule=?
        AND kind IN ('approved','rollback') ORDER BY seq DESC LIMIT 1''', (project, rule)).fetchone()
    return json.loads(row[0])['active'] if row else None


def _report(db: sqlite3.Connection, key: Key) -> dict:
    row = db.execute('''SELECT report FROM evaluations
                        WHERE project=? AND rule=? AND version=?''', key).fetchone()
    if not row:
        raise ImportProblem('evaluation required')
    return json.loads(row[0])


def activation_mode(db: sqlite3.Connection, project: str) -> str:
    label(project, 'project')
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='activation_policy'").fetchone():
        return 'manual'
    row = db.execute('SELECT mode FROM activation_policy WHERE project=? ORDER BY seq DESC LIMIT 1',
                     (project,)).fetchone()
    return 'auto' if row and row[0] == 'auto' else 'manual'


def set_activation_mode(db: sqlite3.Connection, project: str, mode: str) -> None:
    if mode not in ('manual', 'auto') or db.execute('SELECT mode FROM settings').fetchone()[0] != 'personal':
        raise ImportProblem('expected a personal activation mode')
    if activation_mode(db, project) == mode:
        return
    db.execute("""CREATE TABLE IF NOT EXISTS activation_policy (
        seq INTEGER PRIMARY KEY, project TEXT NOT NULL,
        mode TEXT NOT NULL CHECK(mode IN ('manual','auto')), at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    db.execute('INSERT INTO activation_policy(project,mode) VALUES(?,?)', (project, mode))


def _release_checks(db: sqlite3.Connection, key: Key):
    tip = lesson(db, key)
    if not show(db, key)['supported']:
        raise ImportProblem('missing or contradicted evidence')
    report = _report(db, key)
    demo = db.execute('SELECT mode FROM settings').fetchone()[0] == 'demo'
    expected = 'simulation' if demo else 'instruction-pair'
    if not report['eligible'] or report['kind'] != expected:
        raise ImportProblem('quality or evidence gate blocked approval')
    previous = active(db, key.project, key.rule)
    if previous == key.version:
        return tip, demo, previous
    latest = db.execute('SELECT MAX(version) FROM lessons WHERE project=? AND rule=?',
                        key[:2]).fetchone()[0]
    if latest != key.version or db.execute('''SELECT 1 FROM audit WHERE project=? AND rule=?
            AND version=? AND kind='approved' ''', key).fetchone():
        raise ImportProblem('stale or retired version')
    return tip, demo, previous


def auto_apply(db: sqlite3.Connection, key: Key) -> bool:
    if activation_mode(db, key.project) != 'auto':
        return False
    try:
        _, demo, previous = _release_checks(db, key)
    except ImportProblem:
        return False
    if demo or previous == key.version:
        return False
    audit(db, key, 'approved', reviewer='agentloop-auto', method='auto', simulation=False,
          previous=previous, active=key.version, scope='personal')
    return True


def approve(db: sqlite3.Connection, key: Key, reviewer: str, confirm: str) -> dict:
    label(reviewer, 'reviewer')
    tip, demo, previous = _release_checks(db, key)
    if confirm != ('SIMULATE' if demo else 'APPROVE'):
        raise ImportProblem('explicit confirmation required for this mode')
    if previous == key.version:
        return {'active': previous, 'simulation': demo}
    if not demo:
        report = _report(db, key)
        if not sys.stdin.isatty():
            raise ImportProblem('personal approval requires a local interactive terminal')
        phrase = f'{key.project}/{key.rule}/v{key.version}'
        print(json.dumps({'personal': tip._asdict(), 'report': report, 'replaces': previous}),
              file=sys.stderr)
        print(f'Type {phrase} to approve for personal use:', file=sys.stderr, flush=True)
        if sys.stdin.readline().rstrip('\r\n') != phrase:
            raise ImportProblem('approval cancelled')
    audit(db, key, 'approved', reviewer=reviewer, simulation=demo, previous=previous,
          active=key.version, scope='personal')
    return {'active': key.version, 'simulation': demo}


def rollback(db: sqlite3.Connection, key: Key, reviewer: str, confirm: str) -> dict:
    label(reviewer, 'reviewer')
    if confirm != 'ROLLBACK' or active(db, key.project, key.rule) != key.version:
        raise ImportProblem('confirm rollback of the current version only')
    row = db.execute('''SELECT detail FROM audit WHERE project=? AND rule=?
                        AND version=? AND kind='approved' ''', key).fetchone()
    previous = json.loads(row[0])['previous']
    audit(db, key, 'rollback', reviewer=reviewer, active=previous)
    return {'active': previous}


def tips(db: sqlite3.Connection, project: str, trigger: str, source: str, budget: int) -> dict:
    label(trigger, 'trigger')
    label(source, 'source')  # consumer identity is not a permission or a ranking signal
    count(budget, 'budget')
    text = ''
    versions = []
    for rule, in db.execute('''SELECT DISTINCT rule FROM lessons WHERE project=? AND trigger=?
                               ORDER BY rule''', (project, trigger)):
        version = active(db, project, rule)
        if version is None:
            continue
        tip = show(db, Key(project, rule, version))
        if tip['supported'] and tip['trigger'] == trigger:
            line = f"{trigger}: {tip['action']} {tip['check']}"
            proposed = f'{text}\n{line}' if text else line
            if len(proposed.encode()) <= budget:
                text = proposed
                versions.append({'rule': rule, 'version': version})
    return {'bytes': len(text.encode()), 'text': text, 'versions': versions}


def _observations(db: sqlite3.Connection, key: Key) -> list[dict]:
    return [json.loads(row[0]) for row in db.execute('''SELECT detail FROM audit
        WHERE project=? AND rule=? AND version=? AND kind='observed' ORDER BY seq''', key)]


def status(db: sqlite3.Connection, key: Key) -> dict:
    report = _report(db, key)
    target = report['candidate']
    rows = _observations(db, key)
    observed = metrics([Trial(r['task'], report['kind'], 'candidate', r['passed'],
                              r['retries'], r['cost']) for r in rows])
    alerts = []
    if rows and report['eligible']:
        if observed['successes'] * target['tasks'] < target['successes'] * len(rows):
            alerts.append('quality-drop')
        if observed['retries'] * target['tasks'] > target['retries'] * len(rows):
            alerts.append('retry-increase')
        if observed['cost'] is None:
            alerts.append('missing-cost')
        elif not observed['successes']:
            alerts.append('undefined-cost')
        elif observed['cost'] * target['successes'] > target['cost'] * observed['successes']:
            alerts.append('cost-increase')
    return dict(active=active(db, key.project, key.rule), evaluation=report,
                observed=observed, alerts=alerts)


def observe(db: sqlite3.Connection, key: Key, task: str, source: str, outcome: str,
            retries: int, cost: int | None) -> dict:
    if active(db, key.project, key.rule) != key.version:
        raise ImportProblem('expected currently approved version')
    if outcome not in ('passed', 'failed'):
        raise ImportProblem('expected a completed test')
    detail = dict(task=label(task, 'task'), source=label(source, 'source'),
                  passed=outcome == 'passed', retries=count(retries, 'retries'),
                  cost=count(cost, 'cost') if cost is not None else None)
    if task in used(db, key.project):
        if detail not in _observations(db, key):
            raise ImportProblem('task already used or conflicting observation')
    else:
        db.execute('INSERT INTO reserved VALUES(?,?,?,?,?)',
                   (key.project, task, key.rule, key.version, 'observation'))
        audit(db, key, 'observed', **detail)
    return status(db, key)