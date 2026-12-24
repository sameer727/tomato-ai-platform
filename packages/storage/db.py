from __future__ import annotations

import json
import os
import random
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from packages.contracts.config import get_settings
from packages.contracts.security import current_period, utc_now_iso

_SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=5000;

CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    rpm_limit INTEGER NOT NULL DEFAULT 60,
    token_budget INTEGER NOT NULL DEFAULT 250000,
    budget_inr REAL NOT NULL DEFAULT 100.0,
    blocked_topics_json TEXT NOT NULL DEFAULT '[]',
    allowed_providers_json TEXT NOT NULL DEFAULT '["openai","anthropic"]',
    default_policy TEXT NOT NULL DEFAULT 'cheapest',
    cache_enabled INTEGER NOT NULL DEFAULT 1,
    cache_threshold REAL NOT NULL DEFAULT 0.93,
    cache_ttl_seconds INTEGER NOT NULL DEFAULT 900,
    is_eval_team INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NULL,
    active_policy_rev INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    lookup_id TEXT NOT NULL UNIQUE,
    key_digest TEXT NOT NULL UNIQUE,
    masked_prefix TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT 'default',
    rpm_limit INTEGER NOT NULL DEFAULT 60,
    scopes_json TEXT NOT NULL DEFAULT '["chat"]',
    revoked_at TEXT NULL,
    expires_at TEXT NULL,
    last_used_at TEXT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS route_policies (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    route_name TEXT NOT NULL,
    revision INTEGER NOT NULL,
    policy TEXT NOT NULL DEFAULT 'cheapest',
    provider_order_json TEXT NOT NULL DEFAULT '["openai","anthropic"]',
    prompt_slug TEXT NULL,
    expected_output_tokens INTEGER NOT NULL DEFAULT 256,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (team_id, route_name, revision)
);

CREATE TABLE IF NOT EXISTS budget_periods (
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    period TEXT NOT NULL,
    budget_inr REAL NOT NULL,
    token_budget INTEGER NOT NULL,
    spent_inr REAL NOT NULL DEFAULT 0.0,
    held_inr REAL NOT NULL DEFAULT 0.0,
    spent_tokens INTEGER NOT NULL DEFAULT 0,
    held_tokens INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (team_id, period)
);

CREATE TABLE IF NOT EXISTS reservations (
    attempt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    period TEXT NOT NULL,
    held_inr REAL NOT NULL,
    held_tokens INTEGER NOT NULL,
    status TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    created_at TEXT NOT NULL,
    settled_at TEXT NULL
);

CREATE TABLE IF NOT EXISTS usage_ledger (
    attempt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    key_id TEXT NULL,
    period TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    upstream_model TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL,
    completion_tokens INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL,
    cached_prompt_tokens INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr REAL NOT NULL,
    usd_inr REAL NOT NULL,
    catalog_version TEXT NOT NULL,
    charge_status TEXT NOT NULL,
    injected INTEGER NOT NULL DEFAULT 0,
    is_shadow INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS semantic_cache (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    scope_hash TEXT NOT NULL,
    slot_hash TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    answer TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    prompt_revision INTEGER NOT NULL DEFAULT 1,
    expires_at REAL NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sem_cache_lookup ON semantic_cache (team_id, scope_hash, slot_hash, expires_at);

CREATE TABLE IF NOT EXISTS prompts (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    active_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (team_id, slug)
);

CREATE TABLE IF NOT EXISTS prompt_versions (
    id TEXT PRIMARY KEY,
    prompt_id TEXT NOT NULL REFERENCES prompts(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    system_template TEXT NOT NULL,
    user_template TEXT NOT NULL DEFAULT '',
    variables_schema_json TEXT NOT NULL DEFAULT '{}',
    author TEXT NOT NULL DEFAULT 'admin',
    change_note TEXT NOT NULL DEFAULT '',
    checksum TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (prompt_id, version)
);

CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    checksum TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dataset_cases (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    case_key TEXT NOT NULL,
    input_text TEXT NOT NULL,
    variables_json TEXT NOT NULL DEFAULT '{}',
    gold_label TEXT NOT NULL,
    split TEXT NOT NULL DEFAULT 'eval',
    UNIQUE (dataset_id, case_key)
);

CREATE TABLE IF NOT EXISTS eval_runs (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    dataset_id TEXT NOT NULL REFERENCES datasets(id),
    prompt_slug TEXT NOT NULL,
    version_a INTEGER NOT NULL,
    version_b INTEGER NOT NULL,
    model_a TEXT NOT NULL,
    model_b TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    seed INTEGER NOT NULL DEFAULT 42,
    total_cases INTEGER NOT NULL DEFAULT 0,
    completed_cases INTEGER NOT NULL DEFAULT 0,
    estimated_cost_inr REAL NOT NULL DEFAULT 0.0,
    error_message TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS eval_results (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    prompt_version INTEGER NOT NULL,
    model_alias TEXT NOT NULL,
    case_key TEXT NOT NULL,
    gold_label TEXT NOT NULL,
    predicted_label TEXT NULL,
    is_correct INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr REAL NOT NULL DEFAULT 0.0,
    trace_id TEXT NULL,
    error_kind TEXT NULL,
    UNIQUE (run_id, prompt_version, model_alias, case_key)
);

CREATE TABLE IF NOT EXISTS traces (
    request_id TEXT PRIMARY KEY,
    team_id TEXT NULL,
    key_id TEXT NULL,
    route_name TEXT NOT NULL DEFAULT 'default',
    policy TEXT NOT NULL DEFAULT 'cheapest',
    policy_revision INTEGER NOT NULL DEFAULT 1,
    prompt_slug TEXT NULL,
    prompt_version INTEGER NULL,
    requested_model TEXT NOT NULL DEFAULT 'auto',
    selected_provider TEXT NULL,
    selected_model TEXT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    fallback_reason TEXT NULL,
    chaos_target TEXT NULL,
    cache_status TEXT NOT NULL DEFAULT 'bypass',
    cache_similarity REAL NULL,
    cache_bypass_reason TEXT NULL,
    redactions_json TEXT NOT NULL DEFAULT '{}',
    blocked_policy_id TEXT NULL,
    schema_result TEXT NULL,
    repair_count INTEGER NOT NULL DEFAULT 0,
    streaming INTEGER NOT NULL DEFAULT 0,
    status_code INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    error_code TEXT NULL,
    total_latency_ms REAL NOT NULL DEFAULT 0.0,
    first_content_ms REAL NULL,
    overhead_ms REAL NULL,
    full_overhead_ms REAL NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr REAL NOT NULL DEFAULT 0.0,
    session_id TEXT NULL,
    eval_run_id TEXT NULL,
    ab_variant TEXT NULL,
    ab_served_variant TEXT NULL,
    is_shadow INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_traces_team_time ON traces (team_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_traces_session ON traces (session_id);

CREATE TABLE IF NOT EXISTS trace_attempts (
    attempt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES traces(request_id) ON DELETE CASCADE,
    attempt_index INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    upstream_model TEXT NOT NULL,
    injected INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_code TEXT NULL,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    payment_status TEXT NOT NULL,
    order_status TEXT NOT NULL,
    delivery_status TEXT NOT NULL,
    item_summary TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refunds (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
    customer_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    receipt_code TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS confirmations (
    token TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    amount_paise INTEGER NOT NULL,
    order_version INTEGER NOT NULL,
    expires_at REAL NOT NULL,
    consumed_at TEXT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS support_tickets (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    UNIQUE (order_id, reason)
);

CREATE TABLE IF NOT EXISTS ab_experiments (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    variant_a_provider TEXT NOT NULL,
    variant_b_provider TEXT NOT NULL,
    split_ratio REAL NOT NULL DEFAULT 0.5,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shadow_comparisons (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    team_id TEXT NOT NULL,
    primary_provider TEXT NOT NULL,
    shadow_provider TEXT NOT NULL,
    primary_latency_ms REAL NOT NULL,
    shadow_latency_ms REAL NOT NULL,
    primary_cost_inr REAL NOT NULL,
    shadow_cost_inr REAL NOT NULL,
    exact_agreement INTEGER NOT NULL DEFAULT 0,
    shadow_failed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    before_json TEXT NULL,
    after_json TEXT NULL,
    created_at TEXT NOT NULL
);
"""


def translate_postgres_sql(sql: str) -> str:
    """Translate the small SQLite dialect surface used by this repository to PostgreSQL.

    * ``?`` positional placeholders -> ``%s``
    * ``INSERT OR IGNORE INTO ...`` -> ``INSERT INTO ... ON CONFLICT DO NOTHING``
    """
    translated = sql.replace("?", "%s")
    if "INSERT OR IGNORE INTO" in translated:
        translated = translated.replace("INSERT OR IGNORE INTO", "INSERT INTO")
        stripped = translated.rstrip()
        if stripped.endswith(";"):
            translated = stripped[:-1] + " ON CONFLICT DO NOTHING;"
        else:
            translated = stripped + " ON CONFLICT DO NOTHING"
    return translated


class PgRow(dict):
    """Minimal sqlite3.Row-compatible mapping supporting key and positional access."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class _PgResult:
    def __init__(self, cursor: Any) -> None:
        self._cursor = cursor

    @property
    def rowcount(self) -> int:
        return int(self._cursor.rowcount or 0)

    def fetchone(self) -> PgRow | None:
        row = self._cursor.fetchone()
        return PgRow(row) if row is not None else None

    def fetchall(self) -> list[PgRow]:
        return [PgRow(r) for r in self._cursor.fetchall()]


class PgConn:
    """Adapter exposing the small DB-API surface the gateway/control code relies on."""

    def __init__(self, raw: Any) -> None:
        self.raw = raw

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> _PgResult:
        from psycopg.rows import dict_row

        cur = self.raw.cursor(row_factory=dict_row)
        cur.execute(translate_postgres_sql(sql), tuple(params) if params else None)
        return _PgResult(cur)

    def executescript(self, script: str) -> None:
        for statement in _split_sql_script(script):
            self.execute(statement)


def _split_sql_script(script: str) -> list[str]:
    out: list[str] = []
    buf: list[str] = []
    for line in script.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(buf).strip()
            if stmt:
                out.append(stmt)
            buf = []
    tail = "\n".join(buf).strip()
    if tail:
        out.append(tail)
    return out


class TomatoDB:
    """Thread-safe repository supporting SQLite (local) and PostgreSQL (Compose/prod).

    SQLite uses one WAL connection guarded by an in-process lock with BEGIN IMMEDIATE
    transactions. PostgreSQL uses psycopg with the same SQL surface (see
    ``translate_postgres_sql``) so replicas share budget rows, ledgers and traces.
    """

    def __init__(self, path: str | None = None) -> None:
        settings = get_settings()
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        use_postgres = path is None and settings.storage_backend == "postgres"
        self.backend = "postgres" if use_postgres else "sqlite"
        self.pool = None
        if use_postgres:
            if not settings.database_url:
                raise RuntimeError("STORAGE_BACKEND=postgres requires DATABASE_URL")
            import psycopg  # type: ignore[import-not-found]

            self.path = settings.database_url
            self._conn = None
            self._pg = None
            try:
                from psycopg_pool import ConnectionPool  # type: ignore[import-not-found]

                pool_min = max(1, int(os.getenv("PG_POOL_MIN_SIZE", "2")))
                pool_max = max(pool_min, int(os.getenv("PG_POOL_MAX_SIZE", "12")))
                self.pool = ConnectionPool(
                    settings.database_url,
                    min_size=pool_min,
                    max_size=pool_max,
                    timeout=10.0,
                    kwargs={"autocommit": True, "connect_timeout": 10},
                    check=ConnectionPool.check_connection,
                    open=True,
                )
            except ImportError:
                self._pg = psycopg.connect(settings.database_url, autocommit=True, connect_timeout=10)
            self.migrate()
        else:
            self.path = path or settings.sqlite_path
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            self._memory = self.path == ":memory:"
            self._local = threading.local()
            self._connections: list[sqlite3.Connection] = []
            self._conn = self._new_sqlite_connection()
            self.migrate()

    def _new_sqlite_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15.0)
        conn.row_factory = sqlite3.Row
        # Configure lock waits BEFORE any schema/WAL pragma so a cold connection can
        # never fail or stall on another worker's brief write transaction.
        conn.execute("PRAGMA busy_timeout=5")
        if not getattr(self, "_memory", False):
            if not self._connections:
                conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            # Local benchmark/demo workload: defer auto-checkpoints so bursts of tiny
            # writes do not trigger cross-process checkpoint stalls under concurrency.
            conn.execute("PRAGMA wal_autocheckpoint=100000")
        conn.execute("PRAGMA foreign_keys=ON")
        self._connections.append(conn)
        return conn

    def _sqlite_conn(self) -> sqlite3.Connection:
        if getattr(self, "_memory", False):
            return self._conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._new_sqlite_connection()
            self._local.conn = conn
        return conn

    def migrate(self) -> None:
        with self._lock:
            if self.backend == "postgres":
                migration = Path(__file__).resolve().parents[2] / "db" / "migrations" / "001_postgres_pgvector.sql"
                sql_text = migration.read_text(encoding="utf-8")
                if self.pool is not None:
                    with self.pool.connection() as pg:
                        PgConn(pg).executescript(sql_text)
                else:
                    PgConn(self._ensure_pg()).executescript(sql_text)
                return
            deadline = time.monotonic() + 15.0
            while True:
                try:
                    self._conn.executescript(_SCHEMA_SQL)
                    cols = {r[1] for r in self._conn.execute("PRAGMA table_info(traces)").fetchall()}
                    if "full_overhead_ms" not in cols:
                        self._conn.execute("ALTER TABLE traces ADD COLUMN full_overhead_ms REAL NULL")
                    er_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(eval_results)").fetchall()}
                    if "error_kind" not in er_cols:
                        self._conn.execute("ALTER TABLE eval_results ADD COLUMN error_kind TEXT NULL")
                    self._conn.commit()
                    break
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                        raise
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(random.uniform(0.0002, 0.001))

    def _ensure_pg(self) -> Any:
        import psycopg  # type: ignore[import-not-found]

        if self._pg is None or getattr(self._pg, "closed", False) or getattr(self._pg, "broken", False):
            self._pg = psycopg.connect(self.path, autocommit=True, connect_timeout=10)
        return self._pg

    @contextmanager
    def tx(self) -> Iterator[Any]:
        if self.backend == "postgres":
            if self.pool is not None:
                with self.pool.connection() as pg:
                    try:
                        pg.execute("BEGIN")
                    except Exception:
                        # Discard broken socket cleanly (pool validates on next checkout) and retry once.
                        try:
                            pg.close()
                        except Exception:
                            pass
                        with self.pool.connection() as pg2:
                            pg2.execute("BEGIN")
                            conn2 = PgConn(pg2)
                            try:
                                yield conn2
                                pg2.execute("COMMIT")
                            except Exception:
                                try:
                                    if not getattr(pg2, "closed", False) and not getattr(pg2, "broken", False):
                                        pg2.execute("ROLLBACK")
                                except Exception:
                                    pass
                                raise
                        return
                    conn = PgConn(pg)
                    try:
                        yield conn
                        pg.execute("COMMIT")
                    except Exception:
                        try:
                            if not getattr(pg, "closed", False) and not getattr(pg, "broken", False):
                                pg.execute("ROLLBACK")
                        except Exception:
                            pass
                        raise
                return
            with self._lock:
                pg = self._ensure_pg()
                try:
                    pg.execute("BEGIN")
                except Exception:
                    # Reconnect once if PostgreSQL restarted or dropped an idle socket.
                    try:
                        pg.close()
                    except Exception:
                        pass
                    self._pg = None
                    pg = self._ensure_pg()
                    pg.execute("BEGIN")
                conn = PgConn(pg)
                try:
                    yield conn
                    pg.execute("COMMIT")
                except Exception:
                    try:
                        if not getattr(pg, "closed", False) and not getattr(pg, "broken", False):
                            pg.execute("ROLLBACK")
                    except Exception:
                        pass
                    raise
            return
        with self._write_lock:
            conn = self._sqlite_conn()
            deadline = time.monotonic() + 15.0
            while True:
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    break
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                        raise
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(random.uniform(0.0002, 0.001))
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    @contextmanager
    def read(self) -> Iterator[Any]:
        if self.backend == "postgres":
            if self.pool is not None:
                # Pooled checkout validates connection health when needed — no extra SELECT 1 per read!
                with self.pool.connection() as pg:
                    yield PgConn(pg)
                return
            with self._lock:
                pg = self._ensure_pg()
                if getattr(pg, "closed", False) or getattr(pg, "broken", False):
                    self._pg = None
                    pg = self._ensure_pg()
                yield PgConn(pg)
            return
        yield self._sqlite_conn()

    def list_tables(self) -> list[str]:
        if self.backend == "postgres":
            with self.read() as conn:
                rows = conn.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY table_name"
                ).fetchall()
            return [str(r[0]) for r in rows]
        with self.read() as conn:
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        return [str(r[0]) for r in rows]

    def health(self) -> dict[str, Any]:
        started = time.monotonic()
        try:
            with self.read() as conn:
                conn.execute("SELECT 1").fetchone()
            return {"backend": self.backend, "ok": True, "ping_ms": round((time.monotonic() - started) * 1000.0, 2)}
        except Exception as exc:
            return {"backend": self.backend, "ok": False, "error": exc.__class__.__name__}

    def ensure_budget_period(
        self, conn: sqlite3.Connection, team_id: str, period: str | None = None
    ) -> sqlite3.Row:
        p = period or current_period()
        row = conn.execute(
            "SELECT * FROM budget_periods WHERE team_id = ? AND period = ?",
            (team_id, p),
        ).fetchone()
        if row is not None:
            return row
        team = conn.execute("SELECT budget_inr, token_budget FROM teams WHERE id = ?", (team_id,)).fetchone()
        if team is None:
            raise ValueError(f"Unknown team_id: {team_id}")
        conn.execute(
            """
            INSERT OR IGNORE INTO budget_periods
                (team_id, period, budget_inr, token_budget, spent_inr, held_inr, spent_tokens, held_tokens)
            VALUES (?, ?, ?, ?, 0.0, 0.0, 0, 0)
            """,
            (team_id, p, float(team["budget_inr"]), int(team["token_budget"])),
        )
        return conn.execute(
            "SELECT * FROM budget_periods WHERE team_id = ? AND period = ?",
            (team_id, p),
        ).fetchone()

    def record_audit(
        self,
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        target_type: str,
        target_id: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_events (id, actor, action, target_type, target_id, before_json, after_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"aud_{uuid.uuid4().hex[:12]}",
                actor,
                action,
                target_type,
                target_id,
                json.dumps(before) if before is not None else None,
                json.dumps(after) if after is not None else None,
                utc_now_iso(),
            ),
        )

    def close(self) -> None:
        with self._lock:
            if self.backend == "postgres":
                if self.pool is not None:
                    self.pool.close()
                elif self._pg is not None:
                    self._pg.close()
            else:
                for conn in list(getattr(self, "_connections", [])):
                    try:
                        conn.close()
                    except Exception:
                        pass


_db_instance: TomatoDB | None = None
_db_init_lock = threading.Lock()


def get_db() -> TomatoDB:
    global _db_instance
    if _db_instance is None:
        with _db_init_lock:
            if _db_instance is None:
                _db_instance = TomatoDB()
    return _db_instance


def reset_db_singleton(new_db: TomatoDB | None = None) -> None:
    global _db_instance
    with _db_init_lock:
        _db_instance = new_db
