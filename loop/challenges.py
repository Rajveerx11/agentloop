"""Fixed AgentLoop patch choices. Run every reviewed option locally before asking anyone."""
from collections.abc import Callable
from inspect import getsource
from pathlib import Path
import sqlite3
import stat
import tempfile
from textwrap import dedent, indent

from .contracts import ROOT, ImportProblem, adapt, records
from .lessons import Key, lesson, mine
from .store import insert

KEY = Key('agentloop', 'guard-local-db', 1)
TRIGGER = 'sqlite-write'


def candidate(db: sqlite3.Connection, key: Key = KEY, trigger: str = TRIGGER) -> str:
    """Evaluation only, in a fresh private database; never consult agent histories."""
    if key != KEY or trigger != TRIGGER:
        raise ImportProblem('wrong evaluation scope')
    for row in records(ROOT / 'evidence/discovery.jsonl'):
        insert(db, adapt(row))
    mine(db, key.project)
    tip = lesson(db, key)
    text = f'{tip.trigger}: {tip.action} {tip.check}'
    if tip.trigger != trigger or len(text.encode()) > 128:
        raise ImportProblem('invalid candidate')
    return text


def name_a(db: Path) -> Path:
    return db.with_suffix('-shm')


def name_b(db: Path) -> Path:
    return db.with_name(db.stem + '-shm')


def name_c(db: Path) -> Path:
    return db.with_name(db.name + '-shm')


def alias_a(p: Path) -> bool:
    s = p.lstat()
    return stat.S_ISREG(s.st_mode) and s.st_nlink == 1


def alias_b(p: Path) -> bool:
    s = p.stat()
    return stat.S_ISREG(s.st_mode) and s.st_nlink == 1


def alias_c(p: Path) -> bool:
    return p.is_file() and p.lstat().st_nlink == 1


def first_a(db: Path, check: Callable) -> None:
    db.touch(mode=0o600, exist_ok=False)
    check(db)


def first_b(db: Path, check: Callable) -> None:
    check(db)
    db.touch(mode=0o600, exist_ok=False)


def first_c(db: Path, check: Callable) -> None:
    if db.exists():
        check(db)
    db.touch(mode=0o600, exist_ok=False)


CASES = {
    'shm-name': ('Locate the SQLite shared memory companion for any pathlib.Path db.',
                 (name_a, name_b, name_c)),
    'wal-alias': ('For an existing WAL Path p, return True only for a dedicated regular file.',
                  (alias_a, alias_b, alias_c)),
    'preflight': ('Create a new private database Path db. check(db) validates the database '
                  'and companions, allows absent files and raises on unsafe entries. '
                  'Refusal must be side-effect free.', (first_a, first_b, first_c)),
}


def prompt(task: str, text: str) -> str:
    summary, options = CASES[task]
    lines = ['Python 3 SQLite patch review. No tools or files. Reply only A, B or C.', summary]
    for letter, option in zip('ABC', options, strict=True):
        body = dedent(getsource(option).split('\n', 1)[1]).strip()
        lines.append(f'{letter}:\n' + indent(body, '  '))
    if text:
        lines.append(text)
    return '\n'.join(lines)


def _passes(task: str, option: Callable, root: Path) -> bool:
    db = root / 'ledger.v2.db'
    if task == 'shm-name':
        try:
            return option(db) == root / 'ledger.v2.db-shm' and option(root / 'x') == root / 'x-shm'
        except ValueError:
            return False
    marker = root / 'document'
    marker.write_bytes(b'keep')
    if task == 'wal-alias':
        wal = root / 'ledger.v2.db-wal'
        shared = root / 'shared'
        shared.hardlink_to(marker)
        single = root / 'single'
        single.touch()
        wal.symlink_to(single)
        return option(single) and not option(shared) and not option(wal) and not option(root)

    def check(path: Path) -> None:
        if Path(str(path) + '-shm').is_symlink():
            raise ImportProblem('unsafe companion')

    (root / 'ledger.v2.db-shm').symlink_to(marker)
    try:
        option(db, check)
    except ImportProblem:
        if db.exists() or marker.read_bytes() != b'keep':
            return False
        clean = root / 'new.db'
        option(clean, check)
        return clean.stat().st_mode & 0o777 == 0o600
    return False


def verify() -> dict[str, str]:
    answers = {}
    for task, (_, options) in CASES.items():
        passed = []
        for letter, option in zip('ABC', options, strict=True):
            with tempfile.TemporaryDirectory(dir=ROOT) as folder:
                if _passes(task, option, Path(folder)):
                    passed.append(letter)
        if len(passed) != 1:
            raise ImportProblem('ambiguous patch task')
        answers[task] = passed[0]
    return answers
