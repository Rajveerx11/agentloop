"""Immutable proposals from legacy templates or structured correction evidence."""
import json
import sqlite3
from typing import NamedTuple

from .contracts import ImportProblem
from .learning import PREFIX, derive, render


class Key(NamedTuple):
    project: str
    rule: str
    version: int


class Tip(NamedTuple):
    trigger: str
    action: str
    check: str


CATALOG = {
    'test-double-submit': Tip('order-form', 'Deduplicate submissions by request ID.',
                              'Replay a double click; verify one order per request.'),
    'guard-local-db': Tip('sqlite-write', 'Reject linked database and sidecar files before opening.',
                          'Verify rejected writes leave neighboring files untouched.'),
    'protect-private-data': Tip('local-cli', 'Use owner-only storage and redact diagnostics.',
                                'Check new file permissions and malformed argument output.'),
}
BAD_DEMO = Tip('order-form', 'Deduplicate submissions by customer.',
               'Check that independent requests still work.')


def audit(db: sqlite3.Connection, key: Key, kind: str, **detail: object) -> None:
    db.execute('INSERT INTO audit(project,rule,version,kind,detail) VALUES(?,?,?,?,?)',
               (*key, kind, json.dumps(detail, sort_keys=True)))


def history(db: sqlite3.Connection, project: str) -> list[dict]:
    rows = db.execute('SELECT * FROM audit WHERE project=? ORDER BY seq', (project,))
    return [{**row, 'detail': json.loads(row['detail'])} for row in rows]


def template(db: sqlite3.Connection, rule: str) -> Tip | None:
    if rule == 'dedupe-customer' and db.execute('SELECT mode FROM settings').fetchone()[0] == 'demo':
        return BAD_DEMO
    return CATALOG.get(rule)


def lesson(db: sqlite3.Connection, key: Key) -> Tip:
    row = db.execute('''SELECT trigger,action,verification,evidence FROM lessons
                        WHERE project=? AND rule=? AND version=?''', key).fetchone()
    expected = template(db, key.rule)
    if row and key.rule.startswith(PREFIX):
        expected = Tip(*render(key.rule.removeprefix(PREFIX), row[3]))
    if not row or Tip(*row[:3]) != expected:
        raise ImportProblem('unknown or obsolete lesson version')
    return Tip(*row[:3])


def show(db: sqlite3.Connection, key: Key) -> dict:
    """Private operator view, never part of a prompt. Keep snapshot and current support separate."""
    tip = lesson(db, key)
    snapshot = json.loads(db.execute('''SELECT evidence FROM lessons WHERE project=?
                                      AND rule=? AND version=?''', key).fetchone()[0])
    if not key.rule.startswith(PREFIX):
        return dict(**tip._asdict(), supported=True, evidence=snapshot)
    frozen = {(edge, obj, effect, task) for edge, obj, effect, tasks in snapshot for task in tasks}
    rows = db.execute('''SELECT edge,object,effect,task_id,source,outcome FROM corrections
        JOIN work USING(project,task_id) WHERE project=? AND trigger=? AND rule IS NULL
        ORDER BY edge,object,effect,task_id''', (key.project, tip.trigger))
    evidence = []
    links = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='hook_links'").fetchone():
        links = {task: dict(failed=failed, passed=passed) for task, failed, passed in db.execute('''
            SELECT task_id,failed,passed FROM hook_links JOIN work USING(project,task_id)
            WHERE project=? AND trigger=?''', (key.project, tip.trigger))}
    effects = {(edge, obj): effect for edge, obj, effect, _ in snapshot}
    supported = True
    for row in rows:
        if row[:4] in frozen:
            evidence.append(dict(row))
            if row[3] in links:
                evidence[-1]['recheck'] = links[row[3]]
        if effects.get(row[:2], row[2]) != row[2]:
            supported = False
    return dict(**tip._asdict(), supported=supported and len(evidence) == len(frozen), evidence=evidence)


def mine(db: sqlite3.Connection, project: str, *, only_trigger: str | None = None) -> list[dict]:
    groups: dict[str, list[str]] = {}
    if only_trigger is None:
        for rule, task in db.execute('''SELECT DISTINCT correction,task_id FROM events
                                        WHERE project=? ORDER BY correction,task_id''', (project,)):
            groups.setdefault(rule, []).append(task)
    candidates = []
    for rule, tasks in groups.items():
        tip = template(db, rule)
        if len(tasks) < 2 or not tip:
            continue
        candidates.append((rule, tip, json.dumps(tasks), len(tasks)))
    for trigger, (evidence, size) in derive(db, project, only_trigger).items():
        candidates.append((PREFIX + trigger, Tip(*render(trigger, evidence)), evidence, size))
    result = []
    for rule, tip, evidence, size in candidates:
        prior = db.execute('''SELECT version,trigger,action,verification,evidence FROM lessons
                              WHERE project=? AND rule=? ORDER BY version DESC LIMIT 1''',
                           (project, rule)).fetchone()
        version = prior[0] if prior else 0
        if not prior or prior[1:] != (*tip, evidence):
            version += 1
            key = Key(project, rule, version)
            db.execute('INSERT INTO lessons VALUES(?,?,?,?,?,?,?)', (*key, *tip, evidence))
            audit(db, key, 'proposed', tasks=size)
        result.append(dict(rule=rule, version=version, tasks=size, **tip._asdict()))
    return result
