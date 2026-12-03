#!/usr/bin/env bash
# Build and publish a release of ulcer.musicsian.com.
# Run ./setup.sh once first; after that this is all a content or code change needs.
set -Eeuo pipefail
umask 022

SITE="ulcer.musicsian.com"
SERVICE="faxswamp"
PORT=8377
WEB_ROOT="/var/www/$SITE"
RELEASES="$WEB_ROOT/releases"
CURRENT="$WEB_ROOT/current"
STAMP="$(date +%Y-%m-%d-%H%M%S)"
KEEP="${KEEP:-5}"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
RELEASE="$RELEASES/$STAMP"

if [[ ! -f "/etc/systemd/system/$SERVICE.service" ]]; then
  echo "✗ $SERVICE.service is not installed. Run ./setup.sh first."
  exit 1
fi

echo "▶ Build"
python3 "$PROJECT_DIR/build.py"
DIST="$PROJECT_DIR/dist"
for f in public/index.html public/style.css public/app.js public/favicon.svg blurbs.json server/votes.py; do
  test -s "$DIST/$f" || { echo "✗ $f missing from build"; exit 1; }
done

echo "▶ Publish → $RELEASE"
sudo install -d -m 0755 "$RELEASES"
sudo rsync -a --delete "$DIST"/ "$RELEASE"/
sudo chown -R root:root "$RELEASE"
sudo find "$RELEASE" -type d -exec chmod 0755 {} +
sudo find "$RELEASE" -type f -exec chmod 0644 {} +
sudo restorecon -R "$RELEASE" >/dev/null 2>&1 || true
sudo -u nginx test -r "$RELEASE/public/index.html" || { echo "✗ nginx user cannot read the release"; exit 1; }

echo "▶ Flip symlink"
prev=""
if [[ -L "$CURRENT" ]]; then
  prev="$(readlink -f "$CURRENT" 2>/dev/null || true)"
  # only a real release directory counts as something to roll back to
  [[ "$prev" == "$RELEASES"/* && -d "$prev" ]] || prev=""
fi
if [[ -n "$prev" ]]; then echo "  Previous: $prev"; else echo "  No previous release"; fi
sudo ln -sfn "$RELEASE" "$CURRENT"
sudo restorecon "$CURRENT" >/dev/null 2>&1 || true

rollback() {
  echo "⚠ Deploy failed after the flip"
  if [[ -n "${prev:-}" && -d "$prev" ]]; then
    sudo ln -sfn "$prev" "$CURRENT"
    sudo systemctl restart "$SERVICE" || true
    echo "  Rolled back to $prev"
  fi
}
trap rollback ERR

echo "▶ Restart vote service"
sudo systemctl restart "$SERVICE"
ok=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then ok=1; break; fi
  sleep 0.5
done
if [[ -z "$ok" ]]; then
  echo "✗ Vote service did not come up. Check: sudo journalctl -u $SERVICE -n 50"
  false
fi
echo "  ✓ Vote service responding"

echo "▶ Test & reload Nginx"
sudo nginx -t
sudo systemctl reload nginx
trap - ERR

echo "▶ Prune old releases (keep $KEEP)"
live="$(readlink -f "$CURRENT")"
sudo find "$RELEASES" -mindepth 1 -maxdepth 1 -type d | sort -r | tail -n +"$((KEEP + 1))" |
  while read -r old; do
    [[ "$old" == "$live" ]] && continue
    echo "  Removing $(basename "$old")"
    sudo rm -rf -- "$old"
  done

echo "✓ Deployed $STAMP → $SITE"
if curl -fsS -m 5 --resolve "$SITE:443:127.0.0.1" -o /dev/null "https://$SITE/" 2>/dev/null; then
  echo "  Live at https://$SITE/"
else
  echo "  (https://$SITE/ is not answering yet. If this is the first run, setup.sh finishes the job.)"
fi
