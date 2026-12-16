"""Induce a conjunction of repeatable assertions. Never render supplied prose."""
from collections import defaultdict
import json
import sqlite3

from .contracts import ImportProblem, count, label
from .subjects import Answer, FAILURES, MODEL_IDS

# Data vocabulary, not a mapping from a code to a lesson. Any combination is
# possible. Each operand is one atom; never accept arbitrary sequences of words.
FIELDS = {
    'domain': 'interval ranking text record queue cache price order date path list table graph index input prd outreach report',
    'concern': 'bounds ties duplicates ordering rounding expiry missing normalization overflow identity '
               'empty acceptance success email cta sources',
    'edge': 'left-endpoint right-endpoint top-tie equal-key first last empty null negative zero '
            'half duplicate expired retry whitespace mixed-case overflow adjacent gap cycle missing',
    'object': 'point winner item key value row order index case sign entry separator precision result '
              'criteria metrics opt-out-link cta citations',
    'effect': 'exclude include preserve discard merge reject clamp reset reverse round-up round-down '
              'keep-first keep-last return-no return-one return-all normalize',
}
PREFIX = 'derived-'


def fact(data: dict) -> tuple[str, str, str, str]:
    if (not isinstance(data, dict) or data.keys() != FIELDS.keys()
            or any(data[k] not in values.split() for k, values in FIELDS.items())):
        raise ImportProblem('invalid correction operands')
    return (data['domain'] + '-' + data['concern'], data['edge'], data['object'], data['effect'])


def capture(db: sqlite3.Connection, project: str, task: str, source: str, trigger: str,
            outcome: str, status: str, tokens: int | None, ms: int,
            rule: str | None = None, version: int | None = None, size: int = 0,
            *, answer: Answer | None = None, failed: list[int] | None = None) -> None:
    for value in (project, task, trigger):
        label(value, 'scope')
    if (source not in ('claude', 'codex') or outcome not in ('passed', 'failed', 'not_run')
            or status not in FAILURES | {'ok', 'invalid-answer'}
            or (status in FAILURES) != (outcome == 'not_run')):
        raise ImportProblem('invalid work result')
    if tokens is not None:
        count(tokens, 'tokens')
    count(ms, 'ms')
    metrics = None
    if answer:
        if answer.model is not None and not MODEL_IDS[source].fullmatch(answer.model):
            raise ImportProblem('invalid reported model')
        usage = {field: getattr(answer, field) for field in
                 ('inputs', 'outputs', 'read', 'created', 'reasoning')}
        for n in usage.values():
            if n is not None:
                count(n, 'usage')
        for i in failed or []:
            count(i, 'failed check')
        metrics = json.dumps(dict(model=answer.model, failed=failed, retries=0, **usage))
    db.execute('INSERT INTO work VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
               (project, task, source, trigger, outcome, status, tokens, ms, rule, version, size, metrics))


def correct(db: sqlite3.Connection, project: str, task: str, data: dict) -> bool:
    trigger, edge, obj, effect = fact(data)
    row = db.execute('SELECT trigger,outcome,rule FROM work WHERE project=? AND task_id=?',
                     (project, task)).fetchone()
    if not row or row[0] != trigger or row[1] == 'not_run' or row[2] is not None:
        raise ImportProblem('expected matching completed discovery work')
    key = (project, task, edge, obj)
    existing = db.execute('''SELECT effect FROM corrections WHERE project=? AND task_id=?
                             AND edge=? AND object=?''', key).fetchone()
    if existing:
        if existing[0] != effect:
            raise ImportProblem('conflicting correction')
        return False
    db.execute('INSERT INTO corrections VALUES(?,?,?,?,?)', (*key, effect))
    return True


def render(trigger: str, evidence: str) -> tuple[str, str, str]:
    domain, _, concern = trigger.partition('-')
    actions, checks = [], []
    for edge, obj, effect, tasks in json.loads(evidence):
        fact(dict(domain=domain, concern=concern, edge=edge, object=obj, effect=effect))
        if len(set(tasks)) < 2:
            raise ImportProblem('insufficient correction evidence')
        case = edge.replace('-', ' ')
        actions.append(f'{case}: {effect.replace("-", " ")} {obj}')
        checks.append(case)
    return trigger, '; '.join(actions) + '.', 'Test ' + ' and '.join(checks) + ' against a control.'


def derive(db: sqlite3.Connection, project: str, only_trigger: str | None = None) -> dict[str, tuple[str, int]]:
    groups = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for trigger, edge, obj, effect, task in db.execute('''
            SELECT trigger,edge,object,effect,task_id FROM work JOIN corrections USING(project,task_id)
            WHERE project=? AND rule IS NULL AND (? IS NULL OR trigger=?)
            ORDER BY trigger,edge,object,effect,task_id''', (project, only_trigger, only_trigger)):
        groups[trigger][edge, obj][effect].append(task)
    result = {}
    for trigger, cases in groups.items():
        facts = [[edge, obj, effect, tasks] for (edge, obj), effects in cases.items()
                 if len(effects) == 1 for effect, tasks in effects.items() if len(tasks) >= 2]
        if facts:
            result[trigger] = json.dumps(facts), len({t for *_, tasks in facts for t in tasks})
    return result
