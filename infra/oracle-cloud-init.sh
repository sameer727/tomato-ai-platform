#!/usr/bin/env bash
# Optional cloud-init / first-boot bootstrap for a fresh Ubuntu 22.04/24.04 VM
# (e.g. Oracle Cloud Always Free ARM A1 or Hetzner CX23).
#
# After boot, SSH into the VM and:
#   cd /opt/tomato-ai-platform
#   cp .env.production.example .env
#   # Fill: PUBLIC_DOMAIN (e.g. 129-154-xx-xx.sslip.io for free HTTPS without buying a domain),
#   #       PUBLIC_BASE_URL=https://<PUBLIC_DOMAIN>, CORS_ALLOW_ORIGINS=https://<PUBLIC_DOMAIN>,
#   #       strong KEY_HASH_PEPPER, ADMIN_SESSION_SECRET, ADMIN_BOOTSTRAP_PASSWORD, POSTGRES_PASSWORD,
#   #       PROVIDER_MODE=live, ALLOW_SINGLE_PROVIDER_LIVE=true,
#   #       MODEL_CATALOG_PATH=./config/models.gemini_only.json, GEMINI_API_KEY=<your-key>,
#   #       TOMATO_EVAL_HOOKS=true (only during controlled grading window).
#   bash scripts/deploy.sh
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y curl git ca-certificates python3 python3-pip ufw

if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi

if [ ! -d /opt/tomato-ai-platform ]; then
  git clone https://github.com/sameer727/tomato-ai-platform.git /opt/tomato-ai-platform
fi

# Open HTTP/HTTPS for Caddy auto-TLS (also allow TCP 80 & 443 in your cloud VCN/Security List).
ufw allow OpenSSH || true
ufw allow 80/tcp || true
ufw allow 443/tcp || true
ufw --force enable || true

echo "Bootstrap complete. Next: cd /opt/tomato-ai-platform && cp .env.production.example .env && vim .env && bash scripts/deploy.sh"
