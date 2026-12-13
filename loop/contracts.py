"""Strict, text-minimizing input boundary shared by the CLI and library."""
from dataclasses import dataclass
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 65536
MAX_ROWS = 1000


class ImportProblem(Exception):
    """A safe diagnostic that never includes input values."""


@dataclass(frozen=True)
class Event:
    version: int
    project: str
    source: str
    event_id: str
    task_id: str
    test_outcome: str
    correction: str
    retries: int
    tokens: int | None


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ImportProblem('duplicate JSON key')
    return result


def label(value: object, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', value):
        raise ImportProblem(f'invalid label for {field}')
    return value


def count(value: object, field: str) -> int:
    if type(value) is not int or not 0 <= value < 2**63:
        raise ImportProblem(f'invalid count for {field}')
    return value


def local_file(path: Path) -> Path:
    try:
        target = path.resolve()
    except (OSError, RuntimeError):
        raise ImportProblem('cannot resolve local path') from None
    if not target.is_relative_to(ROOT) or target.is_relative_to(ROOT / '.git'):
        raise ImportProblem('expected a file in the project working tree')
    if target.exists() and not target.is_file():
        raise ImportProblem('expected a regular file')
    return target


def _decode(raw: bytes) -> dict:
    line = raw.removesuffix(b'\n').removesuffix(b'\r')
    if len(raw) > MAX_BYTES or not line or b'\n' in line or b'\r' in line:
        raise ImportProblem('expected JSONL records of at most 65536 bytes')
    try:
        data = json.loads(line.decode('utf-8'), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        raise ImportProblem('invalid UTF-8 JSON') from None
    if not isinstance(data, dict):
        raise ImportProblem('expected JSON object')
    return data


def records(path: Path, limit: int = MAX_ROWS) -> list[dict]:
    rows = []
    with local_file(path).open('rb') as stream:
        while raw := stream.readline(MAX_BYTES + 1):
            if len(rows) >= limit:
                raise ImportProblem('too many records')
            rows.append(_decode(raw))
    if not rows:
        raise ImportProblem('empty input')
    return rows


def read_event(path: Path) -> Event:
    return adapt(records(path, 1)[0])


def adapt(data: dict, fmt: str = 'event') -> Event:
    if fmt == 'runner':
        if data.keys() - {'usage'} != {'v', 'repo', 'run', 'issue', 'ok', 'fix', 'attempts'}:
            raise ImportProblem('invalid runner fields')
        if type(data['ok']) is not bool or not count(data['attempts'], 'attempts'):
            raise ImportProblem('expected boolean ok and positive attempts')
        data = dict(version=data['v'], project=data['repo'], source=fmt, event_id=data['run'],
                    task_id=data['issue'], test_outcome='passed' if data['ok'] else 'failed',
                    correction={'code': data['fix']}, retries=data['attempts'] - 1,
                    **({'tokens': data['usage']} if 'usage' in data else {}))
    elif fmt == 'review':
        fields = {'schema', 'workspace', 'review', 'ticket', 'tests', 'request', 'retries'}
        if data.keys() - {'tokens'} != fields:
            raise ImportProblem('invalid review fields')
        data = dict(version=data['schema'], project=data['workspace'], source=fmt,
                    event_id=data['review'], task_id=data['ticket'], test_outcome=data['tests'],
                    correction=data['request'], retries=data['retries'],
                    **({'tokens': data['tokens']} if 'tokens' in data else {}))
    elif fmt != 'event':
        raise ImportProblem('unknown format')
    required = {'version', 'project', 'source', 'event_id', 'task_id',
                'test_outcome', 'correction', 'retries'}
    if data.keys() - {'tokens'} != required:
        raise ImportProblem('missing or unexpected event fields')
    if type(data['version']) is not int or data['version'] != 1:
        raise ImportProblem('expected integer version 1')
    if data['test_outcome'] not in ('passed', 'failed', 'not_run'):
        raise ImportProblem('invalid test_outcome')
    correction = data['correction']
    if (not isinstance(correction, dict) or correction.keys() - {'detail'} != {'code'}
            or not isinstance(correction.get('detail', ''), str)):
        raise ImportProblem('expected correction code and optional text detail')
    # Drop all free text instead of trying to recognize every kind of secret.
    return Event(
        version=1, project=label(data['project'], 'project'),
        source=label(data['source'], 'source'), event_id=label(data['event_id'], 'event_id'),
        task_id=label(data['task_id'], 'task_id'), test_outcome=data['test_outcome'],
        correction=label(correction['code'], 'correction.code'),
        retries=count(data['retries'], 'retries'),
        tokens=count(data['tokens'], 'tokens') if 'tokens' in data else None,
    )
