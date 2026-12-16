"""Private bounded daily queue. Never create, seal or activate a release trial."""
import json
import sqlite3

from .holdouts import score
from .learning import PREFIX
from .lessons import Key, lesson


BUDGET = 160


def prepare(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS hook_trials (
        seq INTEGER PRIMARY KEY, project TEXT NOT NULL, rule TEXT NOT NULL, version INTEGER NOT NULL,
        suite TEXT NOT NULL DEFAULT 'fixture-v1', state TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0, positives INTEGER NOT NULL DEFAULT 0,
        negatives INTEGER NOT NULL DEFAULT 0, misses INTEGER NOT NULL DEFAULT 0,
        false_positives INTEGER NOT NULL DEFAULT 0, UNIQUE(project,rule,version),
        FOREIGN KEY(project,rule,version) REFERENCES lessons)''')
    db.execute('CREATE INDEX IF NOT EXISTS hook_ready ON hook_trials(project,state,attempts,seq)')


def enqueue(db: sqlite3.Connection, project: str, trigger: str, proposals: list[dict]) -> None:
    rule = PREFIX + trigger
    # Daily mining is restricted to this trigger. No surviving assertion means
    # an earlier candidate has lost support. Keep prior measurements visible.
    version = proposals[0]['version'] if proposals else 0
    db.execute('''UPDATE hook_trials SET state=? WHERE project=? AND rule=? AND version!=?
                  AND state NOT IN ('superseded','contradicted')''',
               ('superseded' if version else 'contradicted', project, rule, version))
    if version:
        db.execute('''INSERT INTO hook_trials(project,rule,version) VALUES (?,?,?)
                      ON CONFLICT(project,rule,version) DO NOTHING''', (project, rule, version))


def run(db: sqlite3.Connection, key: Key) -> tuple[int, int, int, int] | None:
    # Never interpret prose, files or commands. Only one validated assertion,
    # a capped snapshot and a fixed number of in-process data transformations.
    row = db.execute('''SELECT evidence FROM lessons WHERE project=? AND rule=? AND version=?
        AND length(CAST(evidence AS BLOB))<=16384''', key).fetchone()
    if not row:
        return None
    tip = lesson(db, key)
    assertions = json.loads(row[0])
    if len(assertions) != 1 or len(f'{tip.trigger}: {tip.action} {tip.check}'.encode()) > BUDGET:
        return None
    edge, obj, effect, _ = assertions[0]
    return score((tip.trigger, edge, obj, effect))


def drain_one(db: sqlite3.Connection, project: str) -> None:
    row = db.execute('''SELECT seq,rule,version,attempts FROM hook_trials
        WHERE project=? AND state='pending' ORDER BY attempts,seq LIMIT 1''', (project,)).fetchone()
    if not row:
        return
    seq, rule, version, attempts = row
    try:
        result = run(db, Key(project, rule, version))
    except Exception:
        # Don't unwind the receipt or persist exception messages. Retry on a
        # later delivery, behind new jobs. A permanent failure is not a miss.
        state = 'error' if attempts >= 2 else 'pending'
        result = None
    else:
        state = 'unsupported' if not result else ('failed' if any(result[2:]) else 'passed')
    db.execute('''UPDATE hook_trials SET state=?, attempts=attempts+1,
                  positives=?,negatives=?,misses=?,false_positives=? WHERE seq=?''',
               (state, *(result or (0, 0, 0, 0)), seq))


def results(db: sqlite3.Connection | None, project: str) -> list[dict]:
    if not db or not db.execute("SELECT 1 FROM sqlite_master WHERE name='hook_trials'").fetchone():
        return []
    rows = db.execute('''SELECT rule,version,suite,state,attempts,positives,negatives,misses,false_positives
                         FROM hook_trials WHERE project=? ORDER BY seq''', (project,))
    names = [col[0] for col in rows.description]
    return [dict(zip(names, row), kind='provisional', eligible=False) for row in rows]
