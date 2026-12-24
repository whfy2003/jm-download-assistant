"""SQLite record stores travel with the download and favorite directories.

TXT paths are retained solely as import sources. Short-lived connections and
the directory lock let Windows move a library without open database handles.
"""
import os
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path

from .config import RECENT_LIMIT
from .progress import _now

library_lock = threading.RLock()


def database_path(legacy):
    return Path(legacy).with_suffix('.db')


def _legacy_rows(path):
    """Accept paired title/PDF lines, standalone entries and simultaneous imports."""
    groups = {}
    rejected = []
    data = path.read_bytes()
    encoding = 'utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    for n, line in enumerate(data.decode(encoding, errors='replace').splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split('|')
        aid, name, stamp = parts[0].strip(), '|'.join(parts[1:-1]).strip(), parts[-1].strip()
        if '\ufffd' in line or not aid or not name or Path(name).name != name or name in ('.', '..') or '\x00' in name:
            rejected.append((n, line))
            continue
        groups.setdefault((aid, stamp), []).append(name)

    rows = {}
    for (aid, stamp), names in groups.items():
        # Old writers could emit several title variants for one real PDF.
        # Distinct PDF entries, including same-second '-' favorites, must survive.
        files = [n for n in names if n.lower().endswith('.pdf')]
        for file in files or [n + '.pdf' for n in names]:
            old = rows.get(file)
            if old is None or stamp > old[2] or (stamp == old[2] and old[0] == '-'):
                rows[file] = (aid, file, stamp)
    return list(rows.values()), rejected


def _initialize(db, source):
    # The existence of a file alone is not proof that its import committed.
    schema = db.execute('PRAGMA user_version').fetchone()[0]
    if schema == 1:
        return
    db.execute('BEGIN IMMEDIATE')
    schema = db.execute('PRAGMA user_version').fetchone()[0]
    if schema == 1:
        db.rollback()
        return
    if schema or db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        raise ValueError('无法识别的记录数据库，未覆盖现有数据')
    db.execute('CREATE TABLE records(file TEXT PRIMARY KEY, id TEXT NOT NULL, time TEXT NOT NULL)')
    db.execute('CREATE INDEX record_time ON records(time DESC)')
    db.execute('CREATE INDEX record_id ON records(id, time DESC)')
    db.execute('CREATE TABLE excluded(file TEXT PRIMARY KEY)')
    db.execute('CREATE TABLE rejected(line_number INTEGER PRIMARY KEY, original TEXT NOT NULL)')
    try:
        rows, rejected = _legacy_rows(source)
    except FileNotFoundError:
        pass
    else:
        db.executemany('INSERT INTO records(id,file,time) VALUES(?,?,?)', rows)
        db.executemany('INSERT INTO rejected VALUES(?,?)', rejected)
        if db.execute('SELECT COUNT(*) FROM records').fetchone()[0] != len(rows):
            raise RuntimeError('导入条数不符，已中止迁移')
        if rejected:
            print(f'{source.name} 有 {len(rejected)} 行格式异常，已保留在 rejected 表及原文件中')
    db.execute('PRAGMA user_version=1')
    db.commit()


@contextmanager
def connection(legacy, *, write=False):
    source = Path(legacy)
    path = database_path(source)
    with library_lock:
        if not write and not path.exists() and not source.exists():
            yield None
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=15)) as db, db:
            _initialize(db, source)
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db


def migrate(legacy):
    with connection(legacy) as db:
        return db.execute('SELECT COUNT(*) FROM records').fetchone()[0] if db else 0


def _record(row):
    aid, file, stamp = row
    return {'id': aid, 'file': file, 'name': file[:-4], 'time': stamp}


def records(legacy, scope='all', *, aid=None):
    sql = 'SELECT id,file,time FROM records'
    args = ()
    if aid is not None:
        sql += ' WHERE id=?'
        args = (aid,)
    sql += ' ORDER BY time DESC, rowid'
    if aid is not None or scope == 'recent':
        sql += ' LIMIT ?'
        args += (1 if aid is not None else RECENT_LIMIT,)
    try:
        with connection(legacy) as db:
            return [_record(row) for row in db.execute(sql, args)] if db else []
    except (PermissionError, sqlite3.OperationalError):
        # Read-only legacy folders remain browsable. Never replace an existing
        # database with an old snapshot when it is locked or inaccessible.
        if database_path(legacy).exists() or not Path(legacy).is_file():
            raise
        rows, _ = _legacy_rows(Path(legacy))
        data = [_record(row) for row in rows if aid is None or row[0] == aid]
        data.sort(key=lambda r: r['time'], reverse=True)
        return data[:RECENT_LIMIT] if scope == 'recent' else data


def add_favorite(legacy, aid, filename):
    with connection(legacy, write=True) as db:
        db.execute('DELETE FROM excluded WHERE file=?', (filename,))
        return bool(db.execute('INSERT OR IGNORE INTO records VALUES(?,?,?)',
                               (filename, str(aid), _now())).rowcount)


def excluded(legacy):
    if not database_path(legacy).exists():
        return set()
    with connection(legacy) as db:
        return {row[0] for row in db.execute('SELECT file FROM excluded')}


def import_copies(legacy, copies):
    if not copies:
        return 0
    with connection(legacy, write=True) as db:
        return db.executemany(
            "INSERT OR IGNORE INTO records SELECT ?, '-', ? "
            "WHERE NOT EXISTS (SELECT 1 FROM excluded WHERE file=?)",
            [(name, stamp, name) for name, stamp in copies]).rowcount


def remove(legacy, filename, *, favorite=False, pdf=None):
    with connection(legacy, write=True) as db:
        removed = db.execute('DELETE FROM records WHERE file=?', (filename,)).rowcount
        if favorite and (Path(legacy).parent / filename).is_file():
            db.execute('INSERT OR IGNORE INTO excluded VALUES(?)', (filename,))
        if pdf is not None:
            os.remove(pdf)
        return removed


def save_download(legacy, aid, stem, staged=None):
    filename = stem + '.pdf'
    with connection(legacy, write=True) as db:
        db.execute('INSERT INTO records VALUES(?,?,?) ON CONFLICT(file) DO UPDATE SET '
                   'id=excluded.id,time=excluded.time', (filename, str(aid), _now()))
        if staged is not None:
            os.replace(staged, Path(legacy).parent / filename)


# Compatibility for local development fixtures using the former log writer.
_append_record_pair = save_download
