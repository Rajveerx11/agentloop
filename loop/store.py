"""Dedicated SQLite store. All commands serialize check-and-write together."""
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
import sqlite3
import stat

from .contracts import Event, ImportProblem, local_file, read_event

DATABASE_ID = 0x414C4F50


def _database_path(database: Path, *, create: bool = True) -> Path:
    if str(database) == ':memory:' or str(database).startswith('file:'):
        raise ImportProblem('expected a persistent database file, not a SQLite URI')
    target = local_file(database)
    for suffix in ('', '-journal', '-wal', '-shm'):
        try:
            info = Path(str(database) + suffix).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ImportProblem('expected dedicated regular database files without links')
    if not create:
        return target
    # Create exclusively before SQLite's default 0666 & umask can expose new data.
    try:
        target.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        pass  # Never chmod or change timestamps on an existing file.
    return target


def _initialize(db: sqlite3.Connection, mode: str, current_only: bool) -> None:
    app_id = db.execute('PRAGMA application_id').fetchone()[0]
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if app_id == 0 and not version and not db.execute('SELECT 1 FROM sqlite_master').fetchone():
        db.execute(f'PRAGMA application_id = {DATABASE_ID}')
        db.execute('''CREATE TABLE events (
            version INTEGER NOT NULL, project TEXT NOT NULL, source TEXT NOT NULL,
            event_id TEXT NOT NULL, task_id TEXT NOT NULL, test_outcome TEXT NOT NULL,
            correction TEXT NOT NULL, retries INTEGER NOT NULL, tokens INTEGER,
            PRIMARY KEY (project, source, event_id)
        )''')
    elif app_id != DATABASE_ID or version not in (0, 1, 2, 3, 4, 5) or (current_only and version != 5):
        raise ImportProblem('expected a supported dedicated AgentLoop database')
    elif not version and mode != 'personal':
        raise ImportProblem('legacy database requires personal mode')
    if not version:
        db.execute('CREATE TABLE settings(mode TEXT NOT NULL)')
        db.execute('INSERT INTO settings VALUES (?)', (mode,))
        db.execute('PRAGMA user_version=1')
    if [r[0] for r in db.execute('SELECT mode FROM settings')] != [mode]:
        raise ImportProblem('database mode mismatch')
    if version < 2:
        db.execute('''CREATE TABLE lessons (
            project TEXT, rule TEXT, version INTEGER, trigger TEXT NOT NULL,
            action TEXT NOT NULL, verification TEXT NOT NULL, evidence TEXT NOT NULL,
            PRIMARY KEY(project,rule,version)) WITHOUT ROWID''')
        db.execute('''CREATE TABLE audit (
            seq INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP,
            project TEXT NOT NULL, rule TEXT NOT NULL, version INTEGER NOT NULL,
            kind TEXT NOT NULL, detail TEXT NOT NULL,
            FOREIGN KEY(project,rule,version) REFERENCES lessons)''')
        db.execute('CREATE INDEX timeline ON audit(project,rule,seq)')
        db.execute('''CREATE TABLE evaluations (
            project TEXT, rule TEXT, version INTEGER, evidence TEXT NOT NULL,
            report TEXT NOT NULL, PRIMARY KEY(project,rule,version),
            FOREIGN KEY(project,rule,version) REFERENCES lessons) WITHOUT ROWID''')
        db.execute('''CREATE TABLE reserved (
            project TEXT, task_id TEXT, rule TEXT NOT NULL, version INTEGER NOT NULL,
            purpose TEXT NOT NULL, PRIMARY KEY(project,task_id),
            FOREIGN KEY(project,rule,version) REFERENCES lessons) WITHOUT ROWID''')
        for table in ('lessons', 'audit', 'evaluations', 'reserved'):
            for operation in ('UPDATE', 'DELETE'):
                db.execute(f'''CREATE TRIGGER freeze_{table}_{operation}
                    BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT,'immutable'); END''')
        db.execute('PRAGMA user_version=2')
    if version < 3:
        db.execute('''CREATE TABLE work (
            project TEXT, task_id TEXT, source TEXT NOT NULL, trigger TEXT NOT NULL,
            outcome TEXT NOT NULL, status TEXT NOT NULL, tokens INTEGER, ms INTEGER NOT NULL,
            rule TEXT, version INTEGER, bytes INTEGER NOT NULL, PRIMARY KEY(project,task_id),
            FOREIGN KEY(project,rule,version) REFERENCES lessons) WITHOUT ROWID''')
        db.execute('''CREATE TABLE corrections (
            project TEXT, task_id TEXT, edge TEXT, object TEXT, effect TEXT NOT NULL,
            PRIMARY KEY(project,task_id,edge,object),
            FOREIGN KEY(project,task_id) REFERENCES work) WITHOUT ROWID''')
        for table in ('work', 'corrections'):
            for operation in ('UPDATE', 'DELETE'):
                db.execute(f'''CREATE TRIGGER freeze_{table}_{operation}
                    BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT,'immutable'); END''')
        db.execute('PRAGMA user_version=3')
    if version < 4:
        db.execute('''CREATE TABLE dispatch (
            project TEXT, task_id TEXT, source TEXT NOT NULL, trigger TEXT NOT NULL,
            rule TEXT, version INTEGER, bytes INTEGER NOT NULL, at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(project,task_id), FOREIGN KEY(project,rule,version) REFERENCES lessons
            ) WITHOUT ROWID''')
        db.execute('PRAGMA user_version=4')
    if version < 5:
        db.execute('ALTER TABLE work ADD COLUMN metrics TEXT')
        for operation in ('UPDATE', 'DELETE'):
            db.execute(f'''CREATE TRIGGER freeze_dispatch_{operation}
                BEFORE {operation} ON dispatch BEGIN SELECT RAISE(ABORT,'immutable'); END''')
        db.execute('PRAGMA user_version=5')


@contextmanager
def inspect_daily(database: Path) -> Iterator[sqlite3.Connection | None]:
    """No initialization, migration or write lock, even on a new project."""
    target = _database_path(database, create=False)
    if not target.exists():
        yield None
        return
    with closing(sqlite3.connect(target.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('BEGIN')
        if (db.execute('PRAGMA application_id').fetchone()[0] != DATABASE_ID
                or db.execute('PRAGMA user_version').fetchone()[0] != 5
                or db.execute('SELECT mode FROM settings').fetchall() != [('personal',)]):
            raise ImportProblem('expected a personal AgentLoop v5 database')
        yield db


@contextmanager
def transaction(database: Path, demo: bool = False, *, timeout: float = 5.0,
                current_only: bool = False) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(_database_path(database), timeout=timeout)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        _initialize(db, 'demo' if demo else 'personal', current_only)
        yield db


def insert(db: sqlite3.Connection, event: Event) -> bool:
    values = asdict(event)
    if db.execute('''SELECT 1 FROM reserved WHERE project=:project AND task_id=:task_id
                     UNION SELECT 1 FROM dispatch WHERE project=:project AND task_id=:task_id
                     UNION SELECT 1 FROM work WHERE project=:project AND task_id=:task_id''',
                  values).fetchone():
        raise ImportProblem('task reserved for evaluation or monitoring')
    existing = db.execute('''SELECT * FROM events WHERE project = :project
        AND source = :source AND event_id = :event_id''', values).fetchone()
    if existing is not None:
        if dict(existing) != values:
            raise ImportProblem('event identity conflicts with stored data')
        return False
    db.execute('''INSERT INTO events
        (version, project, source, event_id, task_id, test_outcome, correction, retries, tokens)
        VALUES (:version, :project, :source, :event_id, :task_id, :test_outcome,
                :correction, :retries, :tokens)''', values)
    return True


def import_event(path: Path, database: Path) -> bool:
    event = read_event(path)
    with transaction(database) as db:
        return insert(db, event)
