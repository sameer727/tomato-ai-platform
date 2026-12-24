"""Vercel Fluid Compute entrypoint mounting Gateway, Control API, and Refund Agent."""
from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]

# Prefer persistent PostgreSQL (e.g. Vercel Marketplace Neon / Supabase) whenever provided.
_pg_url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or ""
if _pg_url:
    os.environ.setdefault("STORAGE_BACKEND", "postgres")
    os.environ.setdefault("DATABASE_URL", _pg_url)
else:
    os.environ.setdefault("STORAGE_BACKEND", "sqlite")
    os.environ.setdefault("SQLITE_PATH", "/tmp/tomato.db")

os.environ.setdefault("REDIS_BACKEND", "memory")
os.environ.setdefault("EMBEDDING_BACKEND", "hash-384-fallback")

if os.getenv("VERCEL_PROJECT_PRODUCTION_URL"):
    os.environ.setdefault("PUBLIC_BASE_URL", f"https://{os.environ['VERCEL_PROJECT_PRODUCTION_URL']}")
elif os.getenv("VERCEL_URL"):
    os.environ.setdefault("PUBLIC_BASE_URL", f"https://{os.environ['VERCEL_URL']}")

if os.getenv("PUBLIC_BASE_URL"):
    os.environ.setdefault("INTERNAL_GATEWAY_URL", f"{os.environ['PUBLIC_BASE_URL'].rstrip('/')}/v1")

if os.getenv("MODEL_CATALOG_PATH") and not os.path.isabs(os.environ["MODEL_CATALOG_PATH"]):
    os.environ["MODEL_CATALOG_PATH"] = str((ROOT_DIR / os.environ["MODEL_CATALOG_PATH"]).resolve())

from services.edge.app import create_edge_app

app = create_edge_app()
