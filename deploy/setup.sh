#!/usr/bin/env bash
# Kaagaz one-command setup for a fresh Ubuntu or Debian server (Oracle Cloud, or any VPS).
#
#   curl -fsSL https://raw.githubusercontent.com/Manishmaurya-ds/kaagaz/main/deploy/setup.sh | sudo bash -s -- \
#        --repo https://github.com/Manishmaurya-ds/kaagaz.git --domain kaagaz.in
#
# Only --repo is required. Without --domain the site is served on http://SERVER-IP.
# Optional, for later: --upi yourname@okaxis --name "Your Name" turns on a donation page.
# Run it again any time to change settings; it keeps your existing .env.
set -euo pipefail

REPO="" DOMAIN="" UPI="" NAME="" BRANCH="main" DIR="/opt/kaagaz"
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO="$2"; shift 2 ;;
    --domain) DOMAIN="$2"; shift 2 ;;
    --upi) UPI="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --branch) BRANCH="$2"; shift 2 ;;
    --dir) DIR="$2"; shift 2 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1 (use --help)"; exit 1 ;;
  esac
done

say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
[ "$(id -u)" -eq 0 ] || { echo "Please run this with sudo."; exit 1; }
[ -n "$REPO" ] || { echo "Tell me your GitHub repo, e.g. --repo https://github.com/Manishmaurya-ds/kaagaz.git"; exit 1; }

say "Installing Docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker   # also starts Docker (and Kaagaz) after every reboot

say "Adding 2 GB of swap memory (helps with big conversions)"
if ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

say "Opening ports 80 and 443 in the server's own firewall"
if command -v iptables >/dev/null 2>&1; then
  for p in 80 443; do
    iptables -C INPUT -p tcp --dport "$p" -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp --dport "$p" -j ACCEPT
  done
  if command -v netfilter-persistent >/dev/null 2>&1; then netfilter-persistent save >/dev/null 2>&1 || true; fi
fi
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null && ufw allow 443/tcp >/dev/null
fi

say "Downloading Kaagaz"
command -v git >/dev/null 2>&1 || { apt-get update -qq && apt-get install -y -qq git; }
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  git clone --branch "$BRANCH" "$REPO" "$DIR"
fi
cd "$DIR"

say "Saving your settings in $DIR/.env"
[ -f .env ] || cp .env.example .env
setenv() {
  local val
  val=$(printf '%s' "$2" | sed 's/[&|\\]/\\&/g')
  if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$val|" .env; else echo "$1=$2" >> .env; fi
}
setenv SITE_GITHUB "${REPO%.git}"
[ -z "$UPI" ] || setenv DONATE_UPI "$UPI"
[ -z "$NAME" ] || setenv DONATE_NAME "$NAME"
PROFILE=()
if [ -n "$DOMAIN" ]; then
  setenv DOMAIN "$DOMAIN"; setenv BEHIND_PROXY 1; setenv APP_BIND 127.0.0.1; setenv APP_PORT 8080
  PROFILE=(--profile https)
elif grep -q '^DOMAIN=.' .env; then
  PROFILE=(--profile https)
else
  setenv APP_PORT 80; setenv APP_BIND 0.0.0.0
fi

say "Building and starting Kaagaz (the first time takes 10 to 20 minutes)"
docker compose "${PROFILE[@]}" up -d --build

IP=$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')
DOMAIN_NOW=$(grep '^DOMAIN=' .env | cut -d= -f2-)
say "Kaagaz is running!"
if [ -n "$DOMAIN_NOW" ]; then
  echo "Open https://$DOMAIN_NOW"
  echo "(Your domain's DNS 'A record' must point to $IP. The HTTPS certificate is created on the first visit.)"
else
  echo "Open http://$IP"
fi
echo "Change settings:  sudo nano $DIR/.env   then   sudo bash $DIR/deploy/update.sh"
echo "Update to the newest version from GitHub:  sudo bash $DIR/deploy/update.sh"
