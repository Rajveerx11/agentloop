"""Matched-task quality gate. Ratios shown as floats, compared exactly."""
from dataclasses import asdict, dataclass
import json
import sqlite3

from .contracts import ImportProblem, count, label
from .lessons import Key, audit, lesson
from .learning import PREFIX
from .subjects import MODEL_IDS


@dataclass(frozen=True)
class Trial:
    task_id: str
    kind: str
    arm: str
    passed: bool
    retries: int
    cost: int | None
    harness: str | None = None
    model: str | None = None
    effort: str | None = None


def parse(records: list[dict], key: Key) -> list[Trial]:
    required = {'version', 'project', 'rule', 'revision', 'kind', 'arm', 'task_id',
                'test_outcome', 'retries'}
    trials = []
    seen = set()

    if key.rule.startswith(PREFIX):
        required.update(('harness', 'model', 'effort'))
    for row in records:
        if (row.keys() - {'tokens'} != required or count(row['version'], 'version') != 1
                or (row['project'], row['rule'], count(row['revision'], 'revision')) != key
                or row['kind'] not in ('instruction-pair', 'code-comparison')
                or row['arm'] not in ('baseline', 'candidate')
                or row['test_outcome'] not in ('passed', 'failed')):
            raise ImportProblem('invalid or mismatched evaluation record')
        task = label(row['task_id'], 'task_id')
        identity = (task, row['arm'])
        if identity in seen:
            raise ImportProblem('duplicate task arm')
        seen.add(identity)

        trials.append(Trial(task, row['kind'], row['arm'], row['test_outcome'] == 'passed',
                            count(row['retries'], 'retries'),
                            count(row['tokens'], 'tokens') if 'tokens' in row else None,
                            row.get('harness'), row.get('model'), row.get('effort')))
    return trials


def metrics(rows: list[Trial]) -> dict:
    successes = sum(row.passed for row in rows)
    amounts = [row.cost for row in rows if row.cost is not None]
    cost = sum(amounts) if len(amounts) == len(rows) else None
    return dict(tasks=len(rows), successes=successes, retries=sum(r.retries for r in rows),
                cost=cost, cost_per_success=cost / successes if successes and cost is not None else None)


def score(trials: list[Trial]) -> dict:
    baseline = {t.task_id: t for t in trials if t.arm == 'baseline'}
    candidate = {t.task_id: t for t in trials if t.arm == 'candidate'}
    paired = baseline.keys() & candidate.keys()
    reasons = []
    kinds = {t.kind for t in trials}
    if kinds == {'code-comparison'}:
        reasons.append('code-only')
    elif kinds not in ({'instruction-pair'}, {'simulation'}):
        reasons.append('invalid-provenance')
    if len(paired) < 3:
        reasons.append('insufficient')
    if len(trials) != len(paired) * 2 or baseline.keys() != candidate.keys():
        reasons.append('unpaired')
    regressions = sum(baseline[k].passed and not candidate[k].passed for k in paired)
    if regressions:
        reasons.append('regression')
    if any(candidate[k].retries > baseline[k].retries for k in paired):
        reasons.append('retry-increase')
    before, after = metrics(list(baseline.values())), metrics(list(candidate.values()))
    if after['successes'] <= before['successes']:
        reasons.append('no-gain')
    if before['cost'] is None or after['cost'] is None:
        reasons.append('missing-cost')
    elif not before['successes'] or not after['successes']:
        reasons.append('undefined-cost')
    elif after['cost'] * before['successes'] > before['cost'] * after['successes']:
        reasons.append('cost-increase')
    return dict(baseline=before, candidate=after, regressions=regressions, pairs=len(paired),
                kind=next(iter(kinds)) if len(kinds) == 1 else 'mixed',
                unit='simulated-words' if kinds == {'simulation'} else 'tokens',
                eligible=not reasons, reasons=reasons)


def used(db: sqlite3.Connection, project: str) -> set[str]:
    return {row[0] for row in db.execute('''SELECT task_id FROM events WHERE project=?
        UNION SELECT task_id FROM reserved WHERE project=?
        UNION SELECT task_id FROM work WHERE project=?
        UNION SELECT task_id FROM dispatch WHERE project=?''', (project,) * 4)}


def evaluate(db: sqlite3.Connection, key: Key, trials: list[Trial]) -> dict:
    lesson(db, key)
    demo = db.execute('SELECT mode FROM settings').fetchone()[0] == 'demo'
    if not trials or any((t.kind == 'simulation') != demo for t in trials):
        raise ImportProblem('evidence does not match database mode')
    ordered = sorted(trials, key=lambda r: (r.task_id, r.arm))
    # Preserve byte-for-byte legacy evidence for idempotent replay after migration.
    evidence = json.dumps([{k: v for k, v in asdict(t).items() if k == 'cost' or v is not None}
                           for t in ordered], sort_keys=True)
    if key.rule.startswith(PREFIX):
        first = trials[0]
        for t in trials:
            harness = label(t.harness, 'harness')
            if (harness not in MODEL_IDS or not isinstance(t.model, str)
                    or t.model == 'default' or not MODEL_IDS[harness].fullmatch(t.model)
                    or t.effort != 'low' or (t.harness, t.model) != (first.harness, first.model)):
                raise ImportProblem('missing or mixed evaluation profile')
    old = db.execute('''SELECT evidence,report FROM evaluations
                        WHERE project=? AND rule=? AND version=?''', key).fetchone()
    if old:
        if old[0] != evidence:
            raise ImportProblem('version already evaluated with different evidence')
        return json.loads(old[1])
    tasks = {t.task_id for t in trials}
    overlap = tasks & used(db, key.project)
    report = score(trials)
    if overlap:
        report['reasons'].append('overlap')
        report['eligible'] = False
    for task in sorted(tasks - overlap):
        db.execute('INSERT INTO reserved VALUES(?,?,?,?,?)',
                   (key.project, task, key.rule, key.version, 'evaluation'))
    db.execute('INSERT INTO evaluations VALUES(?,?,?,?,?)', (*key, evidence, json.dumps(report)))
    audit(db, key, 'eligible' if report['eligible'] else 'blocked', report=report)
    # Only a fresh result may activate. Replays return earlier, including after rollback.
    if report['eligible'] and report['kind'] == 'instruction-pair':
        from .release import auto_apply
        auto_apply(db, key)
    return report