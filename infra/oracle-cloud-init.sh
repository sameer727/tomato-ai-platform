#!/usr/bin/env bash
# First-boot bootstrap for a fresh Ubuntu 22.04/24.04 VM
# (Oracle Cloud Always Free ARM A1 or Hetzner CX23).
# Safe to run repeatedly under cloud-init (root, no SUDO_USER), sudo, or root SSH.
set -euo pipefail

APP_DIR="/opt/tomato-ai-platform"
REPO_URL="https://github.com/sameer727/tomato-ai-platform.git"

# Detect intended non-root deployment user when cloud-init runs as root without SUDO_USER.
if [ -n "${DEPLOY_USER:-}" ] && id -u "$DEPLOY_USER" >/dev/null 2>&1; then
  TARGET_USER="$DEPLOY_USER"
elif [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ] && id -u "$SUDO_USER" >/dev/null 2>&1; then
  TARGET_USER="$SUDO_USER"
elif id -u ubuntu >/dev/null 2>&1; then
  TARGET_USER="ubuntu"
elif id -u opc >/dev/null 2>&1; then
  TARGET_USER="opc"
else
  DETECTED="$(awk -F: '$3 >= 1000 && $3 < 65534 && $6 ~ /^\/home\// {print $1; exit}' /etc/passwd || true)"
  TARGET_USER="${DETECTED:-root}"
fi
TARGET_GROUP="$(id -gn "$TARGET_USER")"

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y curl git ca-certificates python3 python3-venv python3-pip ufw

if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
if command -v systemctl >/dev/null 2>&1; then
  systemctl enable --now docker
fi

# Grant Docker socket access to the deployment user (re-login required for interactive shells).
if [ "$TARGET_USER" != "root" ]; then
  groupadd -f docker
  usermod -aG docker "$TARGET_USER"
fi

# Clone once or keep existing checkout intact on re-runs
if [ ! -d "$APP_DIR/.git" ]; then
  mkdir -p "$(dirname "$APP_DIR")"
  git clone "$REPO_URL" "$APP_DIR"
fi

cd "$APP_DIR"

# Isolated verification venv (PEP 668 safe on Ubuntu 22.04/24.04)
if [ ! -x "$APP_DIR/.venv-verify/bin/python" ]; then
  python3 -m venv "$APP_DIR/.venv-verify"
fi
"$APP_DIR/.venv-verify/bin/pip" install --upgrade pip >/dev/null
"$APP_DIR/.venv-verify/bin/pip" install -r "$APP_DIR/requirements-verification.txt" >/dev/null

# Ensure repository and venv ownership match the deployment user (no root-owned files blocking deploy.sh)
chown -R "${TARGET_USER}:${TARGET_GROUP}" "$APP_DIR"
if [ -f "$APP_DIR/.env" ]; then
  chmod 600 "$APP_DIR/.env"
  chown "${TARGET_USER}:${TARGET_GROUP}" "$APP_DIR/.env"
fi

# Preserve SSH access first, then allow HTTP/HTTPS for Caddy auto-TLS.
ufw allow OpenSSH || true
ufw allow 80/tcp || true
ufw allow 443/tcp || true
ufw --force enable || true

echo "Bootstrap complete for user=${TARGET_USER} dir=${APP_DIR}."
echo "Re-login as ${TARGET_USER} (so docker group applies), then run:"
echo "  cd ${APP_DIR} && cp -n .env.production.example .env && chmod 600 .env"
echo "  # Set PUBLIC_DOMAIN=<ip-with-dashes>.sslip.io, PUBLIC_BASE_URL=https://<PUBLIC_DOMAIN>,"
echo "  # CORS_ALLOW_ORIGINS=https://<PUBLIC_DOMAIN>, PROVIDER_MODE=live, ALLOW_SINGLE_PROVIDER_LIVE=true,"
echo "  # MODEL_CATALOG_PATH=./config/models.gemini_only.json, GEMINI_API_KEY=<rotated-key>, TOMATO_EVAL_HOOKS=true"
echo "  bash scripts/deploy.sh"
