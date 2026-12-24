"""Operational CLI used by ``docker compose run --rm ops <command>``.

No host Python environment is required: every command runs inside the app image.
"""
from __future__ import annotations

import json
import subprocess
import sys

from db.seed.seed import seed_all
from packages.contracts.config import get_settings
from packages.storage.db import get_db


def cmd_migrate() -> int:
    db = get_db()
    tables = db.list_tables()
    print(json.dumps({
        "storage_backend": get_settings().storage_backend,
        "backend": db.backend,
        "tables": len(tables),
        "table_names": tables,
        "status": "migrated",
    }))
    return 0


def cmd_seed() -> int:
    result = seed_all(get_db())
    print(json.dumps(result, indent=2))
    return 0


def cmd_reset_orders() -> int:
    result = seed_all(get_db(), reset_orders=True)
    print(json.dumps({**result, "reset_orders": True}, indent=2))
    return 0


def cmd_check_ready(require_live: bool = False) -> int:
    settings = get_settings()
    db = get_db()
    ready = settings.live_readiness()
    redis_status: dict[str, object]
    if settings.redis_backend == "redis":
        try:
            import redis

            client = redis.from_url(settings.redis_url, decode_responses=True)
            redis_status = {"backend": "redis", "ok": bool(client.ping())}
            client.close()
        except Exception as exc:
            redis_status = {"backend": "redis", "ok": False, "error": exc.__class__.__name__}
    else:
        redis_status = {"backend": "memory", "ok": True, "replica_scope": "single-process"}
    db_status = db.health()
    payload = {
        "provider_mode": settings.provider_mode,
        "configured_providers": settings.configured_providers(),
        "disclosure": settings.provider_disclosure(),
        "live_readiness": ready,
        "eval_hooks": settings.tomato_eval_hooks,
        "storage": db_status,
        "rate_limiter": redis_status,
    }
    print(json.dumps(payload, indent=2))
    if not db_status.get("ok"):
        print("NOT READY: database health check failed", file=sys.stderr)
        return 1
    if settings.redis_backend == "redis" and not redis_status.get("ok"):
        print("NOT READY: Redis health check failed", file=sys.stderr)
        return 1
    if require_live and not ready["live_ready"]:
        if settings.allow_single_provider_live and ready.get("live_operational"):
            print(
                "WARNING: single-provider live mode operational "
                "(independent_provider_redundancy=false, assignment_provider_requirement_met=false).",
                file=sys.stderr,
            )
        else:
            print("NOT READY: missing " + ", ".join(ready["missing_credentials"]), file=sys.stderr)
            return 1
    return 0


def cmd_test(*args: str) -> int:
    return subprocess.call([sys.executable, "-m", "pytest", "-q", *args])


def cmd_test_ui(*args: str) -> int:
    import shutil

    node = shutil.which("node")
    if not node:
        print("test-ui requires Node.js + Playwright on the host (run: cd apps/admin && npm ci && node scripts/verify-ui.mjs)", file=sys.stderr)
        return 1
    script = "apps/admin/scripts/verify-ui.mjs"
    cmd = [node, script, *args] if args else [node, script, get_settings().public_base_url]
    return subprocess.call(cmd)


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: python -m scripts.ops {migrate|seed|reset-orders|check-ready|test} [--require-live]", file=sys.stderr)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "migrate":
        return cmd_migrate()
    if cmd == "seed":
        return cmd_seed()
    if cmd == "reset-orders":
        return cmd_reset_orders()
    if cmd == "check-ready":
        return cmd_check_ready("--require-live" in rest)
    if cmd == "test":
        return cmd_test(*[a for a in rest if not a.startswith("--")])
    if cmd == "test-live":
        return cmd_test("tests/test_live_providers.py", "-m", "live")
    if cmd == "test-ui":
        return cmd_test_ui(*rest)
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
