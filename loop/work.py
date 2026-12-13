"""Opt-in single-function coding wrapper. Only the brief and selected advice leave AgentLoop."""
import json
from pathlib import Path
import sqlite3
import sys
from time import monotonic_ns

from agentloop import LocalParser
from .contracts import ImportProblem, MAX_BYTES, _decode, count, label
from .evaluation import used
from .learning import capture, correct, fact
from .lessons import Key, audit, mine
from .release import status, tips
from .sandbox import check, probe
from .store import transaction
from .subjects import FAILURES, MODELS, Answer, login, solve
from .tasks import INSTRUCTION

LIMIT = 192


def validate(project: str, data: dict) -> list:
    if (not isinstance(data, dict) or data.keys() - {'corrections'} !=
            {'project', 'trigger', 'brief', 'cases'} or data['project'] != project):
        raise ImportProblem('invalid request or project mismatch')
    trigger = label(data['trigger'], 'trigger')
    brief, cases = data['brief'], data['cases']
    if (not isinstance(brief, str) or not brief.strip() or len(brief.encode()) > 6000
            or not isinstance(cases, list) or not 1 <= len(cases) <= 64
            or any(not isinstance(c, list) or len(c) != 2 for c in cases)):
        raise ImportProblem('expected brief and input/expected pairs')
    json.dumps(cases, allow_nan=False)
    facts = data.get('corrections', [None] * len(cases))
    if (not isinstance(facts, list) or len(facts) != len(cases)
            or any(fact(f)[0] != trigger for f in facts if f is not None)):
        raise ImportProblem('expected aligned corrections matching task trigger')
    keys = [fact(f)[1:3] for f in facts if f is not None]
    if len(set(keys)) != len(keys) or None not in facts:
        raise ImportProblem('use distinct assertions and at least one unlabelled control')
    return facts


def perform(tool: str, prompt: str, cases: list) -> tuple[Answer, str | None, int, list[int] | None]:
    start = monotonic_ns()
    answer, source = solve(tool, prompt)
    ms = (monotonic_ns() - start) // 1_000_000
    if answer.status in FAILURES:
        return answer, None, ms, None
    failed = check(source, cases) if source else list(range(len(cases)))
    return answer, source, ms, failed


def select(db: sqlite3.Connection, project: str, tool: str, trigger: str, budget: int):
    # One exposure per task for attribution. Count the separating newline too.
    match = tips(db, project, trigger, tool, max(0, budget - 1))
    if len(match['versions']) != 1:
        return '', None
    return '\n' + match['text'], Key(project, **match['versions'][0])


def run(database: Path, project: str, task: str, tool: str, data: dict, budget: int) -> dict:
    label(project, 'project')
    label(task, 'task')
    if tool not in MODELS or count(budget, 'budget') > LIMIT:
        raise ImportProblem('unsupported harness or byte budget')
    facts = validate(project, data)
    trigger = data['trigger']
    probe()
    if login(tool) != 'ok':
        raise ImportProblem('subscription login not confirmed')
    with transaction(database) as db:
        if task in used(db, project):
            raise ImportProblem('task already used or dispatched; inspect before retrying')
        text, key = select(db, project, tool, trigger, budget)
        size = len(text.encode())
        scope = (key.rule, key.version) if key else (None, None)
        db.execute('''INSERT INTO dispatch(project,task_id,source,trigger,rule,version,bytes)
                      VALUES(?,?,?,?,?,?,?)''', (project, task, tool, trigger, *scope, size))
    # The committed dispatch consumes this ID even on interruption. Do not hold
    # a writer lock during inference, or attribute to a later release on return.
    answer, source, ms, failed = perform(tool, INSTRUCTION + data['brief'] + text, data['cases'])
    outcome = 'not_run' if failed is None else 'failed' if failed else 'passed'
    alerts = []
    with transaction(database) as db:
        capture(db, project, task, tool, trigger, outcome, answer.status, answer.total, ms, *scope,
                size, answer=answer, failed=failed)
        if key and failed is not None:
            audit(db, key, 'observed', task=task, source=tool, passed=not failed,
                  retries=0, cost=answer.total)
            alerts = status(db, key)['alerts']
        elif key:
            audit(db, key, 'ungraded', task=task, source=tool, error=answer.status)
        elif failed and not any(facts[i] is None for i in failed):
            for i in failed:
                correct(db, project, task, facts[i])
        proposals = mine(db, project)
    return dict(outcome=outcome, status=answer.status, failed=failed, tokens=answer.total, ms=ms,
                bytes=size, rule=scope[0], version=scope[1], alerts=alerts, proposals=proposals,
                source=source)


def main(argv: list[str] | None = None) -> None:
    parser = LocalParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='mode', required=True)
    for name in ('run', 'correct', 'inspect'):
        sub = commands.add_parser(name, allow_abbrev=False)
        sub.add_argument('--project', required=True)
        sub.add_argument('--task', required=True)
        sub.add_argument('--db', required=True, type=Path)
        if name == 'run':
            sub.add_argument('tool', choices=MODELS)
            sub.add_argument('--subscription-only', action='store_true', required=True)
            sub.add_argument('--budget', type=int, default=LIMIT)
    try:
        args = parser.parse_args(argv)
        project, task = label(args.project, 'project'), label(args.task, 'task')
        if args.mode == 'inspect':
            with transaction(args.db) as db:
                row = db.execute('''SELECT d.*,w.outcome,w.status,w.ms,w.tokens,w.metrics FROM dispatch d
                    LEFT JOIN work w USING(project,task_id) WHERE project=? AND task_id=?''',
                    (project, task)).fetchone()
                if not row:
                    raise ImportProblem('no dispatch for this scope')
                result = dict(row)
                result.update(json.loads(result.pop('metrics') or '{}'))
        else:
            data = _decode(sys.stdin.buffer.read(MAX_BYTES + 1))
            if args.mode == 'run':
                result = run(args.db, project, task, args.tool, data, args.budget)
            else:
                with transaction(args.db) as db:
                    result = dict(added=correct(db, project, task, data), proposals=mine(db, project))
    except ImportProblem as exc:
        parser.exit(2, f'work: {exc}\n')
    except (OSError, ValueError, RecursionError, sqlite3.Error):
        parser.exit(2, 'work: check private input, local files and database; inspect before retrying\n')
    print(json.dumps(result, sort_keys=True))
    if args.mode == 'run' and result['outcome'] != 'passed':
        parser.exit(1)


if __name__ == '__main__':
    main()
