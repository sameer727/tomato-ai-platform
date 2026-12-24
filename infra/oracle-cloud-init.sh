#!/usr/bin/env bash
# First-boot bootstrap for a fresh Ubuntu 22.04/24.04 VM
# (Oracle Cloud Always Free ARM A1 or Hetzner CX23).
#
# Creates an isolated .venv-verify Python environment (PEP 668 safe on Ubuntu 24.04)
# so verification scripts work without touching system-managed packages.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y curl git ca-certificates python3 python3-venv python3-pip ufw

if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi

if [ ! -d /opt/tomato-ai-platform ]; then
  git clone https://github.com/sameer727/tomato-ai-platform.git /opt/tomato-ai-platform
fi

cd /opt/tomato-ai-platform

# Create isolated verification venv and install minimal host script deps
if [ ! -x .venv-verify/bin/python ]; then
  python3 -m venv .venv-verify
fi
.venv-verify/bin/pip install --upgrade pip >/dev/null
.venv-verify/bin/pip install -r requirements-verification.txt >/dev/null

# Preserve normal user ownership when running via sudo/cloud-init
if [ -n "${SUDO_USER:-}" ]; then
  chown -R "${SUDO_USER}:${SUDO_USER}" /opt/tomato-ai-platform
fi

# Open HTTP/HTTPS for Caddy auto-TLS (also allow TCP 80 & 443 in VCN/Security List).
ufw allow OpenSSH || true
ufw allow 80/tcp || true
ufw allow 443/tcp || true
ufw --force enable || true

echo "Bootstrap complete. Next:"
echo "  cd /opt/tomato-ai-platform && cp .env.production.example .env && chmod 600 .env"
echo "  # Set PUBLIC_DOMAIN (e.g. <ip-with-dashes>.sslip.io), GEMINI_API_KEY, ALLOW_SINGLE_PROVIDER_LIVE=true"
echo "  # MODEL_CATALOG_PATH=./config/models.gemini_only.json, TOMATO_EVAL_HOOKS=true"
echo "  bash scripts/deploy.sh"
