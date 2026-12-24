"""M6 evaluation worker process: claims durable eval jobs and executes them."""
from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import sys
import time
from typing import Any

from packages.contracts.config import get_settings
from packages.storage.db import get_db
from services.eval_worker.worker import run_eval_job

POLL_SECONDS = 1.0
LEASE_SECONDS = 120


def claim_job(db: Any) -> str | None:
    """Claim one queued (or abandoned) run with a lease. Exactly one worker wins."""
    from packages.contracts.security import utc_now_iso
    from datetime import datetime, timedelta, timezone

    stale_before = (datetime.now(timezone.utc) - timedelta(seconds=LEASE_SECONDS)).isoformat()
    with db.tx() as conn:
        row = conn.execute(
            """
            SELECT id FROM eval_runs
            WHERE status = 'queued'
               OR (status = 'running' AND updated_at < ?)
            ORDER BY created_at ASC LIMIT 1
            """,
            (stale_before,),
        ).fetchone()
        if row is None:
            return None
        run_id = str(row["id"])
        conn.execute(
            "UPDATE eval_runs SET status = 'running', updated_at = ? WHERE id = ? AND status IN ('queued','running')",
            (utc_now_iso(), run_id),
        )
    return run_id


async def _main() -> None:
    settings = get_settings()
    db = get_db()
    stop = asyncio.Event()

    def _handle(*_: Any) -> None:
        stop.set()

    with contextlib.suppress(Exception):
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, _handle)

    print(json.dumps({"service": "eval_worker", "gateway": settings.internal_gateway_url}), file=sys.stderr)
    while not stop.is_set():
        run_id = await asyncio.to_thread(claim_job, db)
        if run_id is None:
            await asyncio.sleep(POLL_SECONDS)
            continue
        try:
            await run_eval_job(run_id, resume=True)
        except Exception as exc:  # keep the worker alive and record the failure
            with db.tx() as conn:
                conn.execute(
                    "UPDATE eval_runs SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
                    (exc.__class__.__name__, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), run_id),
                )


if __name__ == "__main__":
    asyncio.run(_main())
