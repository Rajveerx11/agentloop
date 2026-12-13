"""Bounded two-way transfer experiment. Replay rebuilds tips, prompts and gates, not source."""
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Callable

from agentloop import LocalParser
from .contracts import ROOT, ImportProblem, count, label, local_file, records
from .evaluation import Trial, score, used
from .learning import capture, correct
from .lessons import Key, mine, show
from .pilot import ARMS, COMPLETE, _summary
from .release import tips
from .store import transaction
from .subjects import Answer, FAILURES, LOGIN_RESULTS, MODEL_IDS, login
from .tasks import BOUNDS, TASKS, TIES, Task, validate
from .work import LIMIT, perform

# Source learns one convention; the opposite harness receives it on new tasks.
DIRECTIONS = (('claude', 'codex', BOUNDS), ('codex', 'claude', TIES))
CAP = 20
PROJECT = 'transfer'
HEADER = dict(version=3, effort='low', claude='sonnet', codex='default')


def decode(row: dict, meta: dict, task: Task) -> Answer:
    if row.keys() != meta.keys() | {'ms', 'failed', 'answer'} or any(row[k] != v for k, v in meta.items()):
        raise ImportProblem('unexpected task, arm or prompt')
    count(row['ms'], 'ms')
    data, failed = row['answer'], row['failed']
    if not isinstance(data, dict) or data.keys() != asdict(Answer('ok')).keys():
        raise ImportProblem('bad metrics')
    answer = Answer(**data)
    if label(answer.status, 'status') in FAILURES:
        if answer != Answer(answer.status) or failed is not None:
            raise ImportProblem('metrics on failed launch')
        return answer
    tool = meta['tool']
    if (answer.status not in COMPLETE or answer.choice is not None or not isinstance(answer.model, str)
            or not MODEL_IDS[tool].fullmatch(answer.model) or not isinstance(failed, list)
            or any(count(i, 'case') >= len(task.cases) for i in failed) or sorted(set(failed)) != failed
            or (answer.status == 'invalid-answer' and len(failed) != len(task.cases))):
        raise ImportProblem('invalid check results')
    for field in ('inputs', 'outputs', 'read', 'created', 'reasoning', 'total'):
        n = getattr(answer, field)
        if n is not None:
            count(n, field)
    if tool == 'codex' and answer.inputs is not None and (answer.read or 0) > answer.inputs:
        raise ImportProblem('invalid cache subset')
    return answer


def experiment(auth: dict, take: Callable, db: sqlite3.Connection) -> dict:
    blocked = [f'{tool}:{state}' for tool, state in auth.items() if state != 'ok']
    attempts = []
    entries: dict[str, list] = {t: [] for t in auth}
    discovery: dict[str, list] = {t: [] for t in auth}
    advice: dict[str, str] = {t: '' for t in auth}

    def request(tool: str, task: Task, arm: str, tip: str = '') -> None:
        if blocked:
            return
        if len(attempts) >= CAP or task.name in used(db, PROJECT):
            raise ImportProblem('request limit or discovery overlap')
        body = task.prompt(tip)
        checks = json.dumps(task.cases, sort_keys=True).encode()
        meta = dict(tool=tool, task=task.name, arm=arm, sha256=sha256(body.encode()).hexdigest(),
                    checks=sha256(checks).hexdigest())
        row = take(meta, body, task)
        if row is None:
            blocked.append('incomplete')
            return
        answer = decode(row, meta, task)
        attempts.append(row)
        if answer.status not in COMPLETE:
            blocked.append(tool + ':' + answer.status)
            return
        failed = row['failed']
        trial = Trial(task.name, 'instruction-pair', arm, not failed, 0, answer.total,
                      tool, answer.model, 'low')
        if task.discovery:
            capture(db, PROJECT, task.name, tool, task.trigger, 'failed' if failed else 'passed',
                    answer.status, answer.total, row['ms'])
            for correction in task.feedback(failed):
                correct(db, PROJECT, task.name, correction)
            discovery[tool].append((trial, answer, row['ms']))
        else:
            entries[tool].append((trial, answer, row['ms']))

    for source, target, trigger in DIRECTIONS:
        for task in TASKS:
            if task.discovery and task.trigger == trigger:
                request(source, task, 'discovery')
                # Predeclared early stop: support on two tasks for each boundary
                # (one tie condition for rankings). Never inspect held-out outcomes.
                learned = [p for p in mine(db, PROJECT) if p['trigger'] == trigger]
                if learned:
                    item, = learned
                    advice[target] = f"{trigger}: {item['action']} {item['check']}"
                    if len(('\n' + advice[target]).encode()) > LIMIT:
                        raise ImportProblem('tip over budget')
                    snapshot = show(db, Key(PROJECT, item['rule'], item['version']))
                    if trigger == TIES or len({r['edge'] for r in snapshot['evidence']}) == 2:
                        break
    for source, target, trigger in DIRECTIONS:
        if not advice[target]:
            continue
        held = [task for task in TASKS if not task.discovery and task.trigger == trigger]
        for i, task in enumerate(held):
            order = ARMS if (i % 2 == 0) == (target == 'claude') else ARMS[::-1]
            for arm in order:
                request(target, task, arm, advice[target] if arm == 'candidate' else '')

    report = dict(requests=len(attempts), ms=sum(row['ms'] for row in attempts),
                  blocked=blocked, active_bytes=0)
    for source, target, trigger in DIRECTIONS:
        report['active_bytes'] += tips(db, PROJECT, trigger, target, LIMIT)['bytes']
        trials = [t for t, _, _ in entries[target]]
        models = {t.model for t in trials}
        gate = score(trials)
        if blocked or len(trials) != 6:
            gate['reasons'].append('incomplete')
        if len(models) > 1:
            gate['reasons'].append('mixed-model')
        if 'default' in models or not models:
            gate['reasons'].append('unverified-model')
        if not advice[target]:
            gate['reasons'].append('no-candidate')
        gate['eligible'] = not gate['reasons']
        arms = {a: _summary([e for e in entries[target] if e[0].arm == a]) for a in ARMS}
        text = advice[target]
        report[target] = dict(gate=gate, models=sorted(models), tip=text, learned_from=source,
                              bytes=len(text.encode()) + bool(text), discovery=_summary(discovery[target]),
                              **arms)
    return report


def live(path: Path) -> dict:
    if local_file(path) != path.absolute() or path.is_symlink():
        raise ImportProblem('redirected receipt')
    validate()
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as out:
        def save(row: dict) -> None:
            print(json.dumps(row, sort_keys=True), file=out, flush=True)
            os.fsync(out.fileno())

        auth = {tool: login(tool) for tool in ('claude', 'codex')}
        save(dict(HEADER, auth=auth))

        def take(meta: dict, body: str, task: Task) -> dict:
            answer, _, ms, failed = perform(meta['tool'], body, task.cases)
            row = dict(meta, answer=asdict(answer), ms=ms, failed=failed)
            decode(row, meta, task)
            save(row)
            return row

        with tempfile.TemporaryDirectory(dir=ROOT) as folder, transaction(Path(folder) / 'bench.db') as db:
            experiment(auth, take, db)
    return replay(path)


def replay(path: Path) -> dict:
    header, *rows = records(path, CAP + 1)
    auth = header.pop('auth', None)
    if (header != HEADER or type(header['version']) is not int or not isinstance(auth, dict)
            or auth.keys() != {'claude', 'codex'}
            or any(label(v, 'login') not in LOGIN_RESULTS for v in auth.values())):
        raise ImportProblem('invalid run header')
    with tempfile.TemporaryDirectory(dir=ROOT) as folder, transaction(Path(folder) / 'bench.db') as db:
        report = experiment(auth, lambda *_: rows.pop(0) if rows else None, db)
        if rows:
            raise ImportProblem('unexpected trailing attempts')
        return report


def main(argv: list[str] | None = None) -> None:
    parser = LocalParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest='mode', required=True)
    run = sub.add_parser('live', allow_abbrev=False)
    run.add_argument('name')
    run.add_argument('--subscription-only', action='store_true', required=True)
    sub.add_parser('replay').add_argument('path', type=Path)
    try:
        args = parser.parse_args(argv)
        if args.mode == 'live':
            report = live(ROOT / 'evidence' / (label(args.name, 'name') + '.jsonl'))
        else:
            report = replay(args.path)
    except ImportProblem as exc:
        parser.exit(2, f'transfer: {exc}\n')
    except (OSError, sqlite3.Error):
        parser.exit(2, 'transfer: check permissions, existing receipts and database\n')
    print(json.dumps(report, sort_keys=True))
    if report['blocked']:
        parser.exit(1)


if __name__ == '__main__':
    main()
