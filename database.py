import os
import psycopg2
from psycopg2.extras import RealDictCursor

DATABASE_URL = os.environ.get("DATABASE_URL")

# Render بيدي اللينك بـ postgres:// و psycopg2 بيحبه postgresql://
if DATABASE_URL and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# متوافق مع Main.py اللي بيستورد DB_PATH (مش مستخدم فعلياً مع PostgreSQL)
DB_PATH = os.environ.get("PG_BACKUP_PATH", "postgres_backup.dump")


class _Conn:
    """Wrapper يخلي psycopg2 يدعم conn.execute(...) و ? و lastrowid بشكل متوافق."""
    def __init__(self, conn):
        self._conn = conn

    def cursor(self, *a, **kw):
        return self._conn.cursor(*a, **kw)

    def execute(self, sql, params=None):
        cur = self._conn.cursor()
        # نحوّل ? إلى %s لو مفيش %s أصلاً
        if "?" in sql and "%s" not in sql:
            sql = sql.replace("?", "%s")
        cur.execute(sql, params or ())
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __getattr__(self, name):
        return getattr(self._conn, name)


def get_db():
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    return _Conn(conn)


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            grade TEXT NOT NULL,
            birth_date TEXT,
            guardian_phone TEXT,
            address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS teachers (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            subject TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            hire_date TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS classes (
            id SERIAL PRIMARY KEY,
            grade TEXT NOT NULL,
            day TEXT NOT NULL,
            period INTEGER NOT NULL,
            subject TEXT NOT NULL,
            teacher_id INTEGER REFERENCES teachers(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS grades (
            id SERIAL PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            subject TEXT NOT NULL,
            score REAL NOT NULL,
            max_score REAL DEFAULT 100,
            exam_date TEXT,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS attendance (
            id SERIAL PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            date TEXT NOT NULL,
            status TEXT NOT NULL,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        );

        CREATE TABLE IF NOT EXISTS custom_sections (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            icon TEXT,
            fields_json TEXT
        );

        CREATE TABLE IF NOT EXISTS custom_records (
            id SERIAL PRIMARY KEY,
            section_id INTEGER NOT NULL REFERENCES custom_sections(id) ON DELETE CASCADE,
            data_json TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS activity_log (
            id SERIAL PRIMARY KEY,
            action TEXT NOT NULL,
            detail TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    conn.commit()
    cur.close()
    conn.close()