"""Isolated AgentLoop SQLite pilot. Replay is offline; live spends subscription quota."""
from dataclasses import asdict, fields
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from time import monotonic_ns

from agentloop import LocalParser
from .challenges import CASES, KEY, TRIGGER, candidate, prompt, verify
from .contracts import ROOT, ImportProblem, count, label, local_file, records
from .evaluation import Trial, evaluate, score, used
from .release import tips
from .store import transaction
from .subjects import FAILURES, LOGIN_RESULTS, MODEL_IDS, MODELS, Answer, ask, login

ARMS = ('baseline', 'candidate')
COMPLETE = ('ok', 'invalid-answer')
ANSWER_FIELDS = {field.name for field in fields(Answer)}


def schedule(tool: str, text: str, last_two: bool) -> list[tuple[dict, str]]:
    jobs = []
    for index, task in enumerate(CASES):
        order = ARMS if (index % 2 == 0) == (tool == 'claude') else ARMS[::-1]
        for arm in order:
            body = prompt(task, text if arm == 'candidate' else '')
            jobs.append((dict(task=task, arm=arm, sha256=sha256(body.encode()).hexdigest()), body))
    return jobs[-4:] if last_two else jobs


def prepare(db: sqlite3.Connection) -> str:
    text = candidate(db)
    if set(CASES) & used(db, KEY.project):
        raise ImportProblem('pilot task overlap')
    return text


def live(tool: str, path: Path, *, last_two: bool = False) -> dict:
    verify()
    with tempfile.TemporaryDirectory(dir=ROOT) as folder, transaction(Path(folder) / 'local.db') as db:
        jobs = schedule(tool, prepare(db), last_two)
    # Reserve before even probing login. Never overwrite or implicitly resume a partial run.
    with os.fdopen(os.open(local_file(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as out:
        def save(row: dict) -> None:
            print(json.dumps(row, sort_keys=True), file=out, flush=True)
            os.fsync(out.fileno())

        auth = login(tool)
        save(dict(version=1, tool=tool, login=auth, requested=MODELS[tool], last_two=last_two))
        if auth == 'ok':
            for metadata, body in jobs:
                start = monotonic_ns()
                answer = ask(tool, body)
                elapsed = (monotonic_ns() - start) // 1_000_000
                save(dict(**metadata, **asdict(answer), ms=elapsed))
                if answer.status not in COMPLETE:
                    break
    return replay(path)


def _answer(tool: str, row: dict, metadata: dict) -> Answer:
    if (row.keys() != metadata.keys() | {'ms'} | ANSWER_FIELDS
            or any(row[k] != v for k, v in metadata.items())):
        raise ImportProblem('receipt does not match scheduled task')
    count(row['ms'], 'ms')
    answer = Answer(**{k: row[k] for k in ANSWER_FIELDS})
    label(answer.status, 'status')
    if answer.status not in COMPLETE:
        if answer.status not in FAILURES or answer != Answer(answer.status):
            raise ImportProblem('unexpected result on technical failure')
        return answer
    if (not isinstance(answer.model, str) or not MODEL_IDS[tool].fullmatch(answer.model) or
            (answer.choice not in ('A', 'B', 'C') if answer.status == 'ok' else answer.choice is not None)):
        raise ImportProblem('invalid model or selection')
    for attr in ('inputs', 'outputs', 'read', 'created', 'reasoning', 'total'):
        amount = getattr(answer, attr)
        if amount is not None:
            count(amount, attr)
    if (tool == 'codex' and answer.read is not None and answer.inputs is not None
            and answer.read > answer.inputs):
        raise ImportProblem('invalid cache subset')
    return answer


def _summary(entries: list[tuple[Trial, Answer, int]]) -> dict:
    result: dict[str, int | None] = dict(tasks=len(entries), passed=sum(t.passed for t, _, _ in entries),
                                         retries=0, ms=sum(ms for _, _, ms in entries))
    for attr in ('inputs', 'outputs', 'read', 'created', 'reasoning', 'total'):
        values = [getattr(a, attr) for _, a, _ in entries]
        result['tokens' if attr == 'total' else attr] = (
            sum(values) if values and None not in values else None)
    return result


def replay(path: Path) -> dict:
    header, *rows = records(path, 7)
    tool = label(header.get('tool'), 'tool')
    auth = label(header.get('login'), 'login')
    last_two = header.pop('last_two', False)
    requested = header.get('requested')
    if (tool not in MODELS or type(last_two) is not bool or count(header.get('version'), 'version') != 1
            or header != dict(version=1, tool=tool, login=auth, requested=requested)
            or (requested != MODELS[tool] and not (tool == 'codex' and requested == 'gpt-5.4'))
            or auth not in LOGIN_RESULTS or (auth != 'ok' and rows)):
        raise ImportProblem('invalid receipt header')
    truth = verify()
    with tempfile.TemporaryDirectory(dir=ROOT) as folder, transaction(Path(folder) / 'local.db') as db:
        text = prepare(db)
        jobs = schedule(tool, text, last_two)
        if len(rows) > len(jobs):
            raise ImportProblem('too many attempts')
        blocked = auth if auth != 'ok' else None
        completed = []
        for index, row in enumerate(rows):
            if blocked:
                raise ImportProblem('unexpected attempt after failure')
            answer = _answer(tool, row, jobs[index][0])
            if answer.status not in COMPLETE:
                blocked = answer.status
                continue
            trial = Trial(row['task'], 'instruction-pair', row['arm'],
                          answer.choice == truth[row['task']], 0, answer.total)
            completed.append((trial, answer, row['ms']))
        if len(rows) != len(jobs):
            blocked = blocked or 'incomplete'
        models = {a.model for _, a, _ in completed}
        if len(models) > 1:
            blocked = 'model-changed'
        gate = None
        if not blocked:
            trials = [t for t, _, _ in completed]
            if 'default' in models:
                # A constant CLI setting is not proof of a constant backend model.
                gate = score(trials)
                gate['eligible'] = False
                gate['reasons'].append('unverified-model')
            else:
                gate = evaluate(db, KEY, trials)
        arms = {arm: _summary([entry for entry in completed if entry[0].arm == arm]) for arm in ARMS}
        return dict(tool=tool, attempts=len(rows), blocked=blocked, gate=gate, **arms,
                    attempt_ms=sum(r['ms'] for r in rows),
                    tip_bytes=len(text.encode()), active_bytes=tips(db, KEY.project, TRIGGER, tool, 128)['bytes'])


def main(argv: list[str] | None = None) -> None:
    parser = LocalParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='mode', required=True)
    run = commands.add_parser('live', allow_abbrev=False)
    run.add_argument('tool', choices=MODELS)
    run.add_argument('name', help='fresh label for evidence/NAME.jsonl')
    run.add_argument('--subscription-only', action='store_true', required=True)
    run.add_argument('--last-two', action='store_true', help='only the last two pairs (never eligible)')
    commands.add_parser('replay').add_argument('receipt', type=Path)
    try:
        args = parser.parse_args(argv)
        if args.mode == 'live':
            name = label(args.name, 'name')
            path = ROOT / 'evidence' / (name + '.jsonl')
            if path.resolve() != path:
                raise ImportProblem('refusing redirected receipt')
            report = live(args.tool, path, last_two=args.last_two)
        else:
            report = replay(args.receipt)
    except ImportProblem as exc:
        parser.exit(2, f'pilot: {exc}\n')
    except (OSError, sqlite3.Error):
        parser.exit(2, 'pilot: check local files, existing receipts and permissions\n')
    print(json.dumps(report, sort_keys=True))
    if report['blocked']:
        parser.exit(1)


if __name__ == '__main__':
    main()
