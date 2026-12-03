#!/usr/bin/env bash
# One-time server setup for ulcer.musicsian.com. Safe to re-run.
#
#   1. web root + systemd unit for the vote service
#   2. first release (runs ./deploy.sh)
#   3. Let's Encrypt certificate (needs DNS for the site pointing at this box)
#   4. nginx config
#
# Re-run it after editing deploy/nginx.conf or deploy/faxswamp.service.
set -Eeuo pipefail
umask 022

SITE="ulcer.musicsian.com"
SERVICE="faxswamp"
WEB_ROOT="/var/www/$SITE"
NGINX_CONF="/etc/nginx/conf.d/$SITE.conf"
CERT="/etc/letsencrypt/live/$SITE/fullchain.pem"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "▶ Web root"
sudo install -d -m 0755 "$WEB_ROOT" "$WEB_ROOT/releases"

echo "▶ systemd unit"
sudo install -m 0644 "$PROJECT_DIR/deploy/$SERVICE.service" "/etc/systemd/system/$SERVICE.service"
sudo restorecon "/etc/systemd/system/$SERVICE.service" >/dev/null 2>&1 || true
sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE" >/dev/null

echo "▶ Release"
"$PROJECT_DIR/deploy.sh"

install_conf() {
  local backup=""
  if sudo test -f "$NGINX_CONF"; then
    backup="$(mktemp)"
    sudo cat "$NGINX_CONF" > "$backup"
  fi
  sudo install -m 0644 "$1" "$NGINX_CONF"
  sudo restorecon "$NGINX_CONF" >/dev/null 2>&1 || true
  if ! sudo nginx -t; then
    echo "✗ nginx -t failed with $1; restoring the previous config"
    if [[ -n "$backup" ]]; then
      sudo install -m 0644 "$backup" "$NGINX_CONF"
    else
      sudo rm -f "$NGINX_CONF"
    fi
    exit 1
  fi
  [[ -n "$backup" ]] && rm -f "$backup"
  sudo systemctl reload nginx
}

if ! sudo test -f "$CERT"; then
  echo "▶ Certificate"
  if ! getent hosts "$SITE" >/dev/null; then
    echo "✗ $SITE does not resolve yet."
    echo "  Add a DNS A record for it pointing at this server, then re-run ./setup.sh."
    echo "  Everything else is in place; only the certificate and nginx config remain."
    exit 1
  fi
  install_conf "$PROJECT_DIR/deploy/nginx.bootstrap.conf"
  sudo certbot certonly --nginx -d "$SITE" --deploy-hook "systemctl reload nginx"
fi

echo "▶ nginx config"
install_conf "$PROJECT_DIR/deploy/nginx.conf"

echo "▶ Check"
if curl -fsS -m 10 --resolve "$SITE:443:127.0.0.1" "https://$SITE/api/health" >/dev/null; then
  echo "✓ https://$SITE/ is live"
else
  echo "⚠ https://$SITE/api/health did not answer."
  echo "  Check: sudo journalctl -u $SERVICE -n 50   and   /var/log/nginx/ulcer.error.log"
  exit 1
fi
