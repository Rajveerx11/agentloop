"""Explicit offline maintenance only. Not imported by the daily hook."""
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys

from .attribution import key, scope
from .daily import DATA
from .history import Evidence, scan, utc
from .receipts import _key
from .store import inspect_daily, transaction


SCHEMA = '''CREATE TABLE IF NOT EXISTS history_evidence (
    project TEXT NOT NULL, source TEXT NOT NULL, event_id TEXT NOT NULL,
    session_key TEXT NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL, basis TEXT NOT NULL,
    family TEXT, outcome TEXT, fact TEXT, nested INTEGER NOT NULL,
    cutoff TEXT NOT NULL, imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(project,source,event_id)) WITHOUT ROWID'''


def _plan(db: sqlite3.Connection, project: str, evidence: list[Evidence], cutoff: str):
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    # Aggregate receipts have no reliable lower time bound or native prompt IDs.
    # Sacrifice coverage rather than guess which deliveries might overlap.
    live = {row[0] for row in db.execute('SELECT source FROM hook_receipts WHERE project=?', (project,))} \
        if 'hook_receipts' in tables else set()
    live.update(row[0] for row in db.execute('SELECT source FROM work WHERE project=?', (project,)))
    known = {row[0] for row in db.execute('SELECT event_id FROM history_evidence WHERE project=?', (project,))} \
        if 'history_evidence' in tables else set()
    rows = sorted(row for row in evidence if row.project == project)
    fresh = [r for r in rows if r.source not in live and r.event_id not in known]
    report = dict(new=len(fresh), existing=sum(r.event_id in known for r in rows),
                  possible_overlap=sum(r.source in live and r.event_id not in known for r in rows),
                  by_source=Counter(r.source for r in fresh), basis=Counter(r.basis for r in fresh),
                  nested=sum(r.nested for r in fresh), sessions=len({r.session_key for r in fresh}),
                  kinds=Counter(r.kind for r in fresh), checks=Counter(r.outcome for r in fresh if r.outcome),
                  corrections=sum(bool(r.fact) for r in fresh), digest=_key(project, cutoff, json.dumps(fresh)))
    return report, fresh


def digest(reports: list[dict]) -> str:
    return _key(*(r['digest'] for r in reports))


def run(home: Path, data: Path, roots: list[Path], until: str, *, apply=False, expected=None) -> list[dict]:
    cutoff = utc(until)
    if (len(roots) != 2 or len(set(roots)) != 2 or data.resolve() != data or data.stat().st_mode & 0o077
            or cutoff > datetime.now(timezone.utc).isoformat(timespec='microseconds')):
        raise ValueError
    paths = {}
    for root in roots:
        if root.parent != home / 'Projects' or scope(str(root), home / 'Projects') != key(root):
            raise ValueError
        path = data / (key(root) + '.db')
        with inspect_daily(path) as db:
            if db is None or path.stat().st_mode & 0o077:
                raise ValueError
        paths[key(root)] = path
    rows: dict[str, Evidence] = {}
    conflicts = set()
    for row in scan(home, roots, cutoff):
        if rows.setdefault(row.event_id, row) != row:
            conflicts.add(row.event_id)
    evidence = [r for k, r in rows.items() if k not in conflicts]
    # Acquire in a consistent order and validate BOTH plans before the first insert.
    # Each DB commits separately. Repeat the dry run after an interruption.
    with ExitStack() as stack:
        plans = {}
        for project, path in sorted(paths.items()):
            db = stack.enter_context(transaction(path) if apply else inspect_daily(path))
            if db is None:
                raise ValueError
            report, fresh = _plan(db, project, evidence, cutoff)
            plans[project] = (db, report, fresh)
        reports = [plans[k][1] for k in paths]
        if apply:
            if expected != digest(reports):
                raise ValueError
            for db, report, fresh in plans.values():
                if fresh:
                    db.execute(SCHEMA)
                    db.executemany('''INSERT INTO history_evidence
                        (project,source,event_id,session_key,at,kind,basis,family,outcome,fact,nested,cutoff)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''', [(*r, cutoff) for r in fresh])
        return reports


def main():
    os.umask(0o077)
    args = sys.argv[1:]
    if len(args) != 3 and not (len(args) == 5 and args[3] == '--apply'):
        raise SystemExit('usage: python -m loop.recovery UTC-CUTOFF ROOT1 ROOT2 [--apply DRY-RUN-DIGEST]')
    try:
        apply = len(args) == 5
        reports = run(Path.home(), DATA, [Path(arg) for arg in args[1:3]], args[0],
                      apply=apply, expected=args[-1] if apply else None)
        print(json.dumps(dict(applied=apply, results=reports, digest=digest(reports))))
    except Exception:
        raise SystemExit('Recovery refused: check scope, private databases, locks, cutoff and dry-run digest') from None


if __name__ == '__main__':
    main()
