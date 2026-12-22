"""单工位数据库。只初始化结构，不导入示例业务记录。"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "data" / "sentries.db"


@contextmanager
def connection(write=False):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
    finally:
        db.close()


def init_db():
    with connection(True) as db:
        db.executescript(
            """
        CREATE TABLE IF NOT EXISTS people(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, employee_no TEXT UNIQUE NOT NULL,
            list_type TEXT NOT NULL, role TEXT NOT NULL, qualification_expiry TEXT NOT NULL,
            badge_no TEXT NOT NULL, enabled INTEGER NOT NULL, reason TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cameras(
            slot INTEGER PRIMARY KEY CHECK(slot IN (1,2)), host TEXT NOT NULL,
            port INTEGER NOT NULL, channel INTEGER NOT NULL, name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS camera_accounts(
            slot INTEGER PRIMARY KEY REFERENCES cameras(slot) ON DELETE CASCADE, payload BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS camera_startup(
            slot INTEGER PRIMARY KEY REFERENCES camera_accounts(slot) ON DELETE CASCADE,
            enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
            paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0,1))
        );
        CREATE TABLE IF NOT EXISTS tasks(
            id TEXT PRIMARY KEY, object TEXT NOT NULL, equipment TEXT NOT NULL, station TEXT NOT NULL,
            flow TEXT NOT NULL, operator_id INTEGER NOT NULL REFERENCES people(id),
            guard_id INTEGER NOT NULL REFERENCES people(id), operator TEXT NOT NULL, guard TEXT NOT NULL,
            created_at TEXT NOT NULL, started_at TEXT, ended_at TEXT, status TEXT NOT NULL,
            step INTEGER CHECK(step BETWEEN 0 AND 6), CHECK(operator_id != guard_id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS single_open_task ON tasks((1)) WHERE ended_at IS NULL;
        CREATE TABLE IF NOT EXISTS task_steps(
            task_id TEXT NOT NULL REFERENCES tasks(id), step INTEGER NOT NULL,
            confirmed_at TEXT NOT NULL, PRIMARY KEY(task_id,step)
        );
        CREATE TABLE IF NOT EXISTS alarms(
            id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
            time TEXT NOT NULL, step INTEGER NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL,
            level TEXT NOT NULL, status TEXT NOT NULL DEFAULT '待复核', source TEXT NOT NULL DEFAULT '人工登记'
        );
        CREATE INDEX IF NOT EXISTS alarms_task ON alarms(task_id);
        CREATE TABLE IF NOT EXISTS alarm_reviews(
            id INTEGER PRIMARY KEY, alarm_id INTEGER NOT NULL REFERENCES alarms(id),
            status TEXT NOT NULL, note TEXT NOT NULL, reviewed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recording_config(
            id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL, root TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recording_runs(
            id TEXT PRIMARY KEY, slot INTEGER NOT NULL, folder TEXT NOT NULL, closed INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS recording_segments(
            id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES recording_runs(id),
            file TEXT NOT NULL, start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL,
            codec TEXT NOT NULL, size INTEGER NOT NULL, fps REAL NOT NULL, UNIQUE(run,file)
        );
        CREATE INDEX IF NOT EXISTS segment_time ON recording_segments(start_ms,end_ms);
        PRAGMA user_version=4;
        """
        )


def people(db):
    rows = db.execute(
        """SELECT id,name,employee_no AS code,list_type AS type,role,
        qualification_expiry AS expiry,badge_no AS badge,enabled,reason FROM people ORDER BY id DESC"""
    )
    return [dict(row, enabled=bool(row["enabled"])) for row in rows]


def records(db):
    alarms = []
    counts = {}
    for r in db.execute(
        """SELECT a.*, (SELECT note FROM alarm_reviews WHERE alarm_id=a.id
                           ORDER BY id DESC LIMIT 1) AS note FROM alarms a ORDER BY id DESC"""
    ):
        counts[r["task_id"]] = counts.get(r["task_id"], 0) + 1
        alarms.append(
            dict(
                r,
                id=str(r["id"]),
                task=r["task_id"],
                date=r["time"][:10],
                time=r["time"][11:],
                note=r["note"] or "暂无复核意见",
            )
        )
    times = {}
    for r in db.execute("SELECT * FROM task_steps ORDER BY step"):
        times.setdefault(r["task_id"], []).append(r["confirmed_at"])
    tasks = []
    for r in db.execute("SELECT * FROM tasks ORDER BY rowid DESC"):
        tasks.append(
            dict(
                r,
                date=(r["started_at"] or r["created_at"])[:10],
                count=counts.get(r["id"], 0),
                times=times.get(r["id"], []),
            )
        )
    return tasks, alarms
