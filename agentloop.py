"""AgentLoop: personal offline learning from sanitized task records."""
import argparse
import json
from pathlib import Path
import sqlite3
from typing import Never

from loop.contracts import Event, ImportProblem, MAX_BYTES, ROOT, adapt, label, read_event, records
from loop.evaluation import evaluate, parse
from loop.experiment import replay
from loop.lessons import Key, history, lesson, mine, show
from loop.release import approve, observe, rollback, status, tips
from loop.store import DATABASE_ID, import_event, insert, transaction


class LocalParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse diagnostics can include supplied strings, not just flag names.
        raise ImportProblem('invalid arguments; use --help for syntax')


def arguments() -> argparse.ArgumentParser:
    parser = LocalParser(prog='agentloop', description=__doc__, allow_abbrev=False)
    parser.add_argument('--db', dest='global_db', type=Path, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest='command', required=True)
    common = LocalParser(add_help=False, allow_abbrev=False)
    common.add_argument('--db', type=Path, help='required dedicated local database')
    common.add_argument('--demo', action='store_true', help='separate simulation database')
    for name in ('import', 'ingest'):
        sub = commands.add_parser(name, parents=[common], allow_abbrev=False)
        sub.add_argument('input', type=Path)
        if name == 'ingest':
            sub.add_argument('--format', default='event', choices=['event', 'runner', 'review'])
    common.add_argument('--project', required=True)
    for name in ('mine', 'audit'):
        commands.add_parser(name, parents=[common], allow_abbrev=False)
    retrieval = commands.add_parser('tips', parents=[common], allow_abbrev=False)
    retrieval.add_argument('--trigger', required=True)
    retrieval.add_argument('--source', required=True)
    retrieval.add_argument('--budget', required=True, type=int, help='UTF-8 bytes of tip text')
    common.add_argument('--rule', required=True)
    common.add_argument('--version', required=True, type=int)
    for name in ('evaluate', 'replay', 'show', 'status', 'approve', 'rollback', 'observe'):
        sub = commands.add_parser(name, parents=[common], allow_abbrev=False)
        if name == 'evaluate':
            sub.add_argument('input', type=Path)
        elif name in ('approve', 'rollback'):
            sub.add_argument('--reviewer', required=True)
            sub.add_argument('--confirm', required=True)
        elif name == 'observe':
            sub.add_argument('--task', required=True)
            sub.add_argument('--source', required=True)
            sub.add_argument('--outcome', choices=['passed', 'failed'], required=True)
            sub.add_argument('--retries', type=int, required=True)
            sub.add_argument('--tokens', type=int)
            sub.add_argument('--words', type=int, help='demo only')
    return parser


def run(args: argparse.Namespace) -> dict | str:
    # v1 accepted --db before or after the import verb. Never guess between two paths.
    if (args.db is None) == (args.global_db is None):
        raise ImportProblem('supply --db once')
    database = args.db or args.global_db
    if args.command in ('import', 'ingest'):
        events = ([read_event(args.input)] if args.command == 'import' else
                  [adapt(row, args.format) for row in records(args.input)])
        with transaction(database, args.demo) as db:
            added = sum(insert(db, event) for event in events)
        if args.command == 'import':
            return 'imported' if added else 'duplicate'
        return {'inserted': added, 'duplicates': len(events) - added}
    project = label(args.project, 'project')
    if args.command in ('mine', 'audit', 'tips'):
        with transaction(database, args.demo) as db:
            if args.command == 'mine':
                return {'lessons': mine(db, project)}
            if args.command == 'audit':
                return {'history': history(db, project)}
            return tips(db, project, args.trigger, args.source, args.budget)
    if not 1 <= args.version < 2**63:
        raise ImportProblem('invalid lesson version')
    key = Key(project, label(args.rule, 'rule'), args.version)
    if args.command == 'evaluate':
        trials = parse(records(args.input), key)
        with transaction(database, args.demo) as db:
            return evaluate(db, key, trials)
    with transaction(database, args.demo) as db:
        if args.command == 'show':
            return show(db, key)
        if args.command == 'approve':
            return approve(db, key, args.reviewer, args.confirm)
        if args.command == 'rollback':
            return rollback(db, key, args.reviewer, args.confirm)
        if args.command == 'status':
            return status(db, key)
        if args.command == 'observe':
            if (args.tokens if args.demo else args.words) is not None:
                raise ImportProblem('wrong cost unit for this mode')
            return observe(db, key, args.task, args.source, args.outcome, args.retries,
                           args.words if args.demo else args.tokens)
        if args.command == 'replay':
            if not args.demo:
                raise ImportProblem('simulation requires --demo')
            return evaluate(db, key, replay(key, lesson(db, key)))
        raise ImportProblem('unknown command')


def main() -> None:
    parser = arguments()
    try:
        result = run(parser.parse_args())
    except ImportProblem as exc:
        parser.exit(2, f'agentloop: error: {exc}\n')
    except OSError:
        parser.exit(2, 'agentloop: error: cannot access local file\n')
    except sqlite3.Error:
        parser.exit(2, 'agentloop: error: check database path, permissions, format and locks\n')
    print(result if isinstance(result, str) else json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
