"""SQLite persistence. One connection per operation, WAL for concurrent readers."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv('BV_DATABASE', str(ROOT / 'behavior_vision.sqlite3')))

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('''CREATE TABLE IF NOT EXISTS sessions(
          id TEXT PRIMARY KEY, kind TEXT NOT NULL, filename TEXT, stored_filename TEXT,
          status TEXT NOT NULL, created_at TEXT, started_at TEXT, completed_at TEXT,
          duration REAL DEFAULT 0, size_bytes INTEGER DEFAULT 0, fps REAL DEFAULT 0,
          error TEXT, error_code TEXT, analysis TEXT, elapsed_sec REAL,
          cpu_sec REAL, rss_peak_mb REAL, request_count INTEGER DEFAULT 0)''')
        # Additive migration for V9.6: preserves all old sessions and analysis JSON.
        existing={r[1] for r in conn.execute('PRAGMA table_info(sessions)')}
        for col,decl in [('queued_at','TEXT'),('queue_wait_sec','REAL'),
                         ('recorded_frames','INTEGER'),('dropped_frames','INTEGER'),('ai_provider','TEXT'),
                         ('dispatch_mode','TEXT'),('dispatch_reason','TEXT'),('dispatch_policy','TEXT'),('dispatch_workers','INTEGER')]:
            if col not in existing:
                conn.execute(f'ALTER TABLE sessions ADD COLUMN {col} {decl}')
        conn.execute('CREATE INDEX IF NOT EXISTS ix_sessions_created ON sessions(created_at DESC)')
        conn.execute("CREATE TABLE IF NOT EXISTS evaluation_ground_truth(session_id TEXT PRIMARY KEY, annotations TEXT NOT NULL, updated_at TEXT NOT NULL)")
        conn.execute("UPDATE sessions SET status='interrupted', error='Máy chủ đã dừng trong khi xử lý; bạn có thể yêu cầu phân tích lại.' WHERE status IN ('analyzing','queued','running','paused')")

def _row(row):
    if row is None: return None
    result = dict(row)
    result['analysis'] = json.loads(result['analysis']) if result.get('analysis') else None
    return result

def put_session(**fields):
    fields.setdefault('created_at', now())
    with connect() as conn:
        keys = list(fields)
        conn.execute(f"INSERT INTO sessions ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})", [fields[k] for k in keys])

def update_session(session_id, **fields):
    if not fields: return
    if 'analysis' in fields and fields['analysis'] is not None:
        fields['analysis'] = json.dumps(fields['analysis'], ensure_ascii=False)
    with connect() as conn:
        conn.execute('UPDATE sessions SET '+', '.join(f'{k}=?' for k in fields)+' WHERE id=?', list(fields.values())+[session_id])

def get_session(session_id):
    with connect() as conn:
        return _row(conn.execute('SELECT * FROM sessions WHERE id=?', (session_id,)).fetchone())

def list_sessions(limit=100):
    with connect() as conn:
        return [_row(x) for x in conn.execute('SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?', (limit,)).fetchall()]

def delete_session(session_id):
    with connect() as conn:
        conn.execute('DELETE FROM evaluation_ground_truth WHERE session_id=?', (session_id,))
        conn.execute('DELETE FROM sessions WHERE id=?', (session_id,))


def mutate_analysis(session_id, callback):
    """Atomically edit analysis JSON; protects AI worker / UI verification updates."""
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row=conn.execute('SELECT analysis FROM sessions WHERE id=?',(session_id,)).fetchone()
        if row is None: return None
        analysis=json.loads(row['analysis']) if row['analysis'] else {}
        callback(analysis)
        conn.execute('UPDATE sessions SET analysis=? WHERE id=?',
                     (json.dumps(analysis,ensure_ascii=False),session_id))
        return analysis


def save_ground_truth(session_id, annotations):
    """Manual annotations are stored independently from Gemini's results."""
    with connect() as conn:
        if conn.execute('SELECT id FROM sessions WHERE id=?',(session_id,)).fetchone() is None:
            raise ValueError('Session no longer exists')
        conn.execute("""INSERT INTO evaluation_ground_truth(session_id,annotations,updated_at)
                        VALUES(?,?,?)
                        ON CONFLICT(session_id) DO UPDATE SET
                        annotations=excluded.annotations,updated_at=excluded.updated_at""",
                     (session_id,json.dumps(annotations,ensure_ascii=False),now()))


def get_ground_truth(session_id):
    with connect() as conn:
        row=conn.execute('SELECT annotations,updated_at FROM evaluation_ground_truth WHERE session_id=?',(session_id,)).fetchone()
        if not row:return None
        return {**json.loads(row['annotations']),'updated_at':row['updated_at']}


def list_ground_truth_ids(limit=500):
    with connect() as conn:
        return [row[0] for row in conn.execute(
            'SELECT session_id FROM evaluation_ground_truth ORDER BY updated_at DESC LIMIT ?',
            (limit,)).fetchall()]
