"""
Database Engine & Connection Manager (Choice 2C: Dual Support for SQLite Local ENV & PostgreSQL Production).
Provides zero-dependency SQLite execution out-of-the-box and transparent PostgreSQL adapter support
when psycopg2/asyncpg is installed in production containers.
"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator, List, Optional, Tuple
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger("app.db.session")


class DatabaseManager:
    """
    Thread-safe Dual Database Manager supporting SQLite (default for local venv & tests)
    and PostgreSQL (via DATABASE_URL in production).
    """

    def __init__(self, db_url: Optional[str] = None):
        self.db_url = db_url or settings.DATABASE_URL
        self._lock = threading.RLock()
        self._memory_conn: Optional[sqlite3.Connection] = None

        if self.db_url in ("sqlite:///:memory:", ":memory:"):
            self.backend = "sqlite"
            self.sqlite_path = ":memory:"
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_conn.row_factory = sqlite3.Row
        elif self.db_url.startswith("sqlite:///"):
            self.backend = "sqlite"
            self.sqlite_path = self.db_url.replace("sqlite:///", "", 1)
            Path(self.sqlite_path).parent.mkdir(parents=True, exist_ok=True)
        elif self.db_url.startswith(("postgresql://", "postgres://")):
            self.backend = "postgresql"
            self.sqlite_path = ""
        else:
            self.backend = "sqlite"
            self.sqlite_path = self.db_url

    @contextmanager
    def get_connection(self) -> Generator[Any, None, None]:
        """Yields a database connection with automatic commit/rollback."""
        with self._lock:
            if self.backend == "sqlite":
                if self._memory_conn is not None:
                    try:
                        yield self._memory_conn
                        self._memory_conn.commit()
                    except Exception:
                        self._memory_conn.rollback()
                        raise
                else:
                    conn = sqlite3.connect(self.sqlite_path, check_same_thread=False)
                    conn.row_factory = sqlite3.Row
                    conn.execute("PRAGMA foreign_keys = ON;")
                    try:
                        yield conn
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
                    finally:
                        conn.close()
            else:
                # PostgreSQL production adapter via psycopg2
                import psycopg2
                import psycopg2.extras
                conn = psycopg2.connect(self.db_url, cursor_factory=psycopg2.extras.RealDictCursor)
                try:
                    yield conn
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()

    def init_schema(self) -> None:
        """Creates the three core tables (Orders, Chat_History, Store_Knowledge) and indexes if not present."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            if self.backend == "sqlite":
                cursor.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS Orders (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        store_order_id TEXT NOT NULL UNIQUE,
                        customer_name TEXT NOT NULL DEFAULT 'عميلنا العزيز',
                        customer_phone TEXT NOT NULL,
                        shipping_address TEXT NOT NULL DEFAULT 'غير محدد',
                        cart_items TEXT NOT NULL DEFAULT '[]',
                        total_amount REAL NOT NULL DEFAULT 0.0,
                        status TEXT NOT NULL DEFAULT 'PENDING_CONTACT',
                        platform TEXT NOT NULL DEFAULT 'custom',
                        reminder_sent INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        risk_score INTEGER NOT NULL DEFAULT 0,
                        risk_level TEXT NOT NULL DEFAULT '',
                        risk_reasons TEXT NOT NULL DEFAULT '[]',
                        initial_risk_score INTEGER NOT NULL DEFAULT 0,
                        contact_channel TEXT NOT NULL DEFAULT '',
                        risk_updated_at TEXT NOT NULL DEFAULT ''
                    );

                    CREATE INDEX IF NOT EXISTS idx_orders_phone ON Orders(customer_phone);
                    CREATE INDEX IF NOT EXISTS idx_orders_status ON Orders(status);

                    CREATE TABLE IF NOT EXISTS Chat_History (
                        message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id INTEGER NOT NULL,
                        sender_type TEXT NOT NULL,
                        message_text TEXT NOT NULL,
                        media_type TEXT NOT NULL DEFAULT 'text',
                        external_message_id TEXT,
                        timestamp TEXT NOT NULL,
                        FOREIGN KEY (order_id) REFERENCES Orders(id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_chat_order_id ON Chat_History(order_id);

                    CREATE TABLE IF NOT EXISTS Store_Knowledge (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        topic TEXT NOT NULL UNIQUE,
                        content TEXT NOT NULL,
                        keywords TEXT NOT NULL DEFAULT '[]',
                        category TEXT NOT NULL DEFAULT 'policy',
                        metadata TEXT NOT NULL DEFAULT '{}',
                        updated_at TEXT NOT NULL
                    );
                    """
                )
            else:
                # PostgreSQL DDL
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS Orders (
                        id SERIAL PRIMARY KEY,
                        store_order_id VARCHAR(128) NOT NULL UNIQUE,
                        customer_name VARCHAR(255) NOT NULL DEFAULT 'عميلنا العزيز',
                        customer_phone VARCHAR(64) NOT NULL,
                        shipping_address TEXT NOT NULL DEFAULT 'غير محدد',
                        cart_items JSONB NOT NULL DEFAULT '[]'::jsonb,
                        total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.0,
                        status VARCHAR(64) NOT NULL DEFAULT 'PENDING_CONTACT',
                        platform VARCHAR(64) NOT NULL DEFAULT 'custom',
                        reminder_sent BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMPTZ NOT NULL,
                        updated_at TIMESTAMPTZ NOT NULL,
                        risk_score INTEGER NOT NULL DEFAULT 0,
                        risk_level VARCHAR(16) NOT NULL DEFAULT '',
                        risk_reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
                        initial_risk_score INTEGER NOT NULL DEFAULT 0,
                        contact_channel VARCHAR(32) NOT NULL DEFAULT '',
                        risk_updated_at VARCHAR(64) NOT NULL DEFAULT ''
                    );
                    CREATE TABLE IF NOT EXISTS Chat_History (
                        message_id SERIAL PRIMARY KEY,
                        order_id INTEGER NOT NULL REFERENCES Orders(id) ON DELETE CASCADE,
                        sender_type VARCHAR(32) NOT NULL,
                        message_text TEXT NOT NULL,
                        media_type VARCHAR(32) NOT NULL DEFAULT 'text',
                        external_message_id VARCHAR(128),
                        timestamp TIMESTAMPTZ NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS Store_Knowledge (
                        id SERIAL PRIMARY KEY,
                        topic VARCHAR(255) NOT NULL UNIQUE,
                        content TEXT NOT NULL,
                        keywords JSONB NOT NULL DEFAULT '[]'::jsonb,
                        category VARCHAR(64) NOT NULL DEFAULT 'policy',
                        metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                        updated_at TIMESTAMPTZ NOT NULL
                    );
                    """
                )
        self.migrate_risk_columns()

    # (column name, SQLite definition, PostgreSQL definition) added to pre-existing Orders tables.
    _RISK_COLUMNS = [
        ("risk_score", "INTEGER NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0"),
        ("risk_level", "TEXT NOT NULL DEFAULT ''", "VARCHAR(16) NOT NULL DEFAULT ''"),
        ("risk_reasons", "TEXT NOT NULL DEFAULT '[]'", "JSONB NOT NULL DEFAULT '[]'::jsonb"),
        ("initial_risk_score", "INTEGER NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0"),
        ("contact_channel", "TEXT NOT NULL DEFAULT ''", "VARCHAR(32) NOT NULL DEFAULT ''"),
        ("risk_updated_at", "TEXT NOT NULL DEFAULT ''", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ]

    def migrate_risk_columns(self) -> None:
        """Adds the risk-scoring columns to an Orders table created by an older version (safe to run repeatedly)."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            if self.backend == "sqlite":
                cursor.execute("PRAGMA table_info(Orders)")
                existing = {row[1] for row in cursor.fetchall()}
                for name, sqlite_def, _ in self._RISK_COLUMNS:
                    if name not in existing:
                        cursor.execute(f"ALTER TABLE Orders ADD COLUMN {name} {sqlite_def}")
            else:
                for name, _, pg_def in self._RISK_COLUMNS:
                    cursor.execute(f"ALTER TABLE Orders ADD COLUMN IF NOT EXISTS {name} {pg_def}")

    def close(self) -> None:
        if self._memory_conn is not None:
            self._memory_conn.close()
            self._memory_conn = None


db_manager = DatabaseManager()
