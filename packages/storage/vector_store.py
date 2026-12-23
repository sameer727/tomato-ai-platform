"""M4 storage: semantic-cache vector retrieval for SQLite and PostgreSQL+pgvector.

SQLite (local dev) compares float32 vectors in Python. PostgreSQL uses the pgvector
``<=>`` cosine-distance operator with typed bound parameters and a composite scope
index, so retrieval is exact on the filtered set before any approximate index exists.
"""
from __future__ import annotations

import json
from typing import Any

import numpy as np


def _parse_embedding(raw: Any) -> np.ndarray:
    if isinstance(raw, str):
        return np.array(json.loads(raw), dtype=np.float32)
    if isinstance(raw, (list, tuple)):
        return np.array(raw, dtype=np.float32)
    return np.asarray(raw, dtype=np.float32)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return 0.0 if denom == 0.0 else float(np.dot(a, b) / denom)


class SQLiteVectorStore:
    """Exact cosine retrieval over rows already filtered by team/scope/slot/expiry."""

    backend = "sqlite"

    def __init__(self, db: Any) -> None:
        self.db = db

    def lookup(
        self, *, team_id: str, scope_hash: str, slot_hash: str, query_vec: np.ndarray, threshold: float, now: float
    ) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT id, provider, model_alias, answer, embedding_json
                FROM semantic_cache
                WHERE team_id = ? AND scope_hash = ? AND slot_hash = ? AND expires_at > ?
                ORDER BY id DESC LIMIT 2
                """,
                (team_id, scope_hash, slot_hash, now),
            ).fetchall()
        scored = []
        for r in rows:
            vec = _parse_embedding(r["embedding_json"])
            scored.append({"row": dict(r), "similarity": cosine_similarity(query_vec, vec)})
        scored.sort(key=lambda item: item["similarity"], reverse=True)
        return [s for s in scored if s["similarity"] >= threshold]

    def insert(self, row: dict[str, Any]) -> None:
        with self.db.tx() as conn:
            conn.execute(
                """
                INSERT INTO semantic_cache
                    (id, team_id, scope_hash, slot_hash, provider, model_alias,
                     answer, embedding_json, prompt_revision, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["team_id"],
                    row["scope_hash"],
                    row["slot_hash"],
                    row["provider"],
                    row["model_alias"],
                    row["answer"],
                    json.dumps([round(float(x), 6) for x in row["vector"]]),
                    row["prompt_revision"],
                    row["expires_at"],
                    row["created_at"],
                ),
            )


# pgvector cosine distance operator: similarity = 1 - (embedding <=> $query)
PGVECTOR_LOOKUP_SQL = """
SELECT id, provider, model_alias, answer, 1 - (embedding <=> ?::vector) AS similarity
FROM semantic_cache
WHERE team_id = ?
  AND scope_hash = ?
  AND slot_hash = ?
  AND expires_at > ?
ORDER BY embedding <=> ?::vector
LIMIT 2
"""

PGVECTOR_INSERT_SQL = """
INSERT INTO semantic_cache
    (id, team_id, scope_hash, slot_hash, provider, model_alias,
     answer, embedding, prompt_revision, expires_at, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?::vector, ?, ?, ?)
"""


def to_pgvector_literal(vec: np.ndarray) -> str:
    """Serialize a vector for the ``::vector`` cast (bounded, no string interpolation of user text)."""
    return "[" + ",".join(f"{float(x):.7f}" for x in vec) + "]"


class PostgresVectorStore:
    """pgvector-backed store used when STORAGE_BACKEND=postgres.

    Uses the repository's PostgreSQL connection with typed bound parameters and the
    pgvector cosine-distance operator over rows filtered by team/scope/slot/expiry.
    """

    backend = "postgres-pgvector"

    def __init__(self, db: Any) -> None:
        self.db = db

    def lookup(
        self, *, team_id: str, scope_hash: str, slot_hash: str, query_vec: np.ndarray, threshold: float, now: float
    ) -> list[dict[str, Any]]:
        literal = to_pgvector_literal(query_vec)
        with self.db.read() as conn:
            rows = conn.execute(
                PGVECTOR_LOOKUP_SQL,
                (literal, team_id, scope_hash, slot_hash, float(now), literal),
            ).fetchall()
        scored = [
            {"row": dict(r), "similarity": float(r["similarity"])}
            for r in rows
            if float(r["similarity"]) >= threshold
        ]
        scored.sort(key=lambda item: item["similarity"], reverse=True)
        return scored

    def insert(self, row: dict[str, Any]) -> None:
        with self.db.tx() as conn:
            conn.execute(
                PGVECTOR_INSERT_SQL,
                (
                    row["id"],
                    row["team_id"],
                    row["scope_hash"],
                    row["slot_hash"],
                    row["provider"],
                    row["model_alias"],
                    row["answer"],
                    to_pgvector_literal(row["vector"]),
                    row["prompt_revision"],
                    float(row["expires_at"]),
                    str(row["created_at"]),
                ),
            )


def select_store(db: Any) -> SQLiteVectorStore | PostgresVectorStore:
    if getattr(db, "backend", "sqlite") == "postgres":
        return PostgresVectorStore(db)
    return SQLiteVectorStore(db)
