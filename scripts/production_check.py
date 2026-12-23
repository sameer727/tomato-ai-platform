"""Pre-flight production configuration validator. Never prints secret values."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.contracts.config import get_active_models, get_settings, load_catalog


def main() -> int:
    s = get_settings()
    errors: list[str] = []
    warnings: list[str] = []

    if s.app_env != "production":
        warnings.append(f"APP_ENV={s.app_env!r} (expected 'production' for public deploy)")
    if not s.public_base_url.startswith("https://"):
        warnings.append(f"PUBLIC_BASE_URL={s.public_base_url!r} does not use https://")
    if s.tomato_eval_hooks:
        warnings.append("TOMATO_EVAL_HOOKS=true — disable after controlled grading window ends")

    try:
        warnings.extend(s.validate_startup())
    except RuntimeError as exc:
        errors.append(str(exc))

    try:
        cat = load_catalog(s.model_catalog_path)
        active = get_active_models(s)
        if s.provider_mode == "live" and len({m.provider for m in active}) < 2:
            errors.append("Fewer than 2 distinct credentialed providers match MODEL_CATALOG_PATH in live mode.")
        active_info = [{"alias": m.alias, "provider": m.provider, "upstream_id": m.upstream_id} for m in active]
        cat_version = cat.catalog_version
    except Exception as exc:
        errors.append(f"Catalog validation failed: {exc.__class__.__name__}: {exc}")
        active_info = []
        cat_version = "invalid"

    report = {
        "ok": len(errors) == 0,
        "app_env": s.app_env,
        "provider_mode": s.provider_mode,
        "catalog_path": s.model_catalog_path,
        "catalog_version": cat_version,
        "configured_providers": s.configured_providers(),
        "active_models": active_info,
        "disclosure": s.provider_disclosure(),
        "eval_hooks": s.tomato_eval_hooks,
        "errors": errors,
        "warnings": warnings,
    }
    print(json.dumps(report, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
