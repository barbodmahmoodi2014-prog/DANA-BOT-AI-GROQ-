
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Tehran")


def today():
    return datetime.now(ZONE).date().isoformat()


def folder():
    path = Path(os.getenv("DATA_DIR", "./data"))
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


@contextmanager
def db():
    conn = sqlite3.connect(folder() / "danabot_memory.db", timeout=10)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init():
    with db() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS profiles(
                uid INTEGER PRIMARY KEY,
                lang TEXT NOT NULL,
                note TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS usage(
                uid INTEGER,
                day TEXT,
                n INTEGER,
                PRIMARY KEY(uid, day)
            );

            CREATE TABLE IF NOT EXISTS daily(
                day TEXT PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS reminder_log(
                reminder_key TEXT PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS tracked_messages(
                uid INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                PRIMARY KEY(uid, message_id)
            );

            CREATE INDEX IF NOT EXISTS idx_tracked_messages_time
            ON tracked_messages(uid, created_at);
        """)


def profile(uid):
    with db() as c:
        return c.execute(
            "SELECT lang,note FROM profiles WHERE uid=?",
            (uid,)
        ).fetchone()


def consent(uid, lang):
    with db() as c:
        c.execute(
            "INSERT INTO profiles(uid,lang) VALUES(?,?) "
            "ON CONFLICT(uid) DO UPDATE SET lang=excluded.lang",
            (uid, lang)
        )


def reserve(uid, day):
    if str(uid) == os.getenv("OWNER_ID"):
        return True

    with db() as c:
        c.execute("DELETE FROM usage WHERE day < ?", (day,))
        return c.execute("""
            INSERT INTO usage VALUES(?,?,1)
            ON CONFLICT(uid,day)
            DO UPDATE SET n=n+1 WHERE n<50
        """, (uid, day)).rowcount == 1


def claim(day):
    with db() as c:
        return c.execute(
            "INSERT OR IGNORE INTO daily VALUES(?)",
            (day,)
        ).rowcount == 1


def claim_reminder(key):
    with db() as c:
        return c.execute(
            "INSERT OR IGNORE INTO reminder_log(reminder_key) VALUES(?)",
            (key,)
        ).rowcount == 1


def track_message(uid, message_id, created_at=None):
    if created_at is None:
        created_at = int(datetime.now().timestamp())

    with db() as c:
        c.execute(
            "INSERT OR IGNORE INTO tracked_messages "
            "(uid,message_id,created_at) VALUES(?,?,?)",
            (uid, message_id, created_at)
        )


def recent_messages(uid, since):
    with db() as c:
        return c.execute(
            "SELECT message_id FROM tracked_messages "
            "WHERE uid=? AND created_at>=? ORDER BY created_at DESC",
            (uid, since)
        ).fetchall()


def clear_tracked_messages(uid):
    with db() as c:
        c.execute(
            "DELETE FROM tracked_messages WHERE uid=?",
            (uid,)
        )
