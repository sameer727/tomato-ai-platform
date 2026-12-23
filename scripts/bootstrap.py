"""Bootstrap local .env with cryptographically random secrets without overwriting existing credentials."""
from __future__ import annotations

import argparse
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
EXAMPLE_PATH = ROOT / ".env.example"


def bootstrap(mode: str = "simulator", enable_eval_hooks: bool = False) -> None:
    if not EXAMPLE_PATH.exists():
        raise FileNotFoundError(".env.example missing")

    existing: dict[str, str] = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                existing[k.strip()] = v

    lines = []
    for raw in EXAMPLE_PATH.read_text(encoding="utf-8").splitlines():
        if "=" in raw and not raw.strip().startswith("#"):
            k, v = raw.split("=", 1)
            k = k.strip()
            val = existing.get(k, v)
            if k == "PROVIDER_MODE":
                val = mode
            elif k == "TOMATO_EVAL_HOOKS":
                val = "true" if enable_eval_hooks else "false"
            elif k == "KEY_HASH_PEPPER" and not val:
                val = secrets.token_hex(32)
            elif k == "ADMIN_SESSION_SECRET" and not val:
                val = secrets.token_hex(32)
            elif k == "ADMIN_BOOTSTRAP_PASSWORD" and not val:
                val = "tomato-admin-local"
            elif k == "POSTGRES_PASSWORD" and not val:
                val = secrets.token_urlsafe(24)
            lines.append(f"{k}={val}")
        else:
            lines.append(raw)

    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Bootstrapped {ENV_PATH} (mode={mode}, eval_hooks={enable_eval_hooks})")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["simulator", "live"], default="simulator")
    p.add_argument("--enable-eval-hooks", action="store_true")
    args = p.parse_args()
    bootstrap(mode=args.mode, enable_eval_hooks=args.enable_eval_hooks)
