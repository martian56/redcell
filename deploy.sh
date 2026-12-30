#!/usr/bin/env bash
set -euo pipefail

# REDCELL deployment helper.
# Fronts the stack with a Caddy reverse proxy so the web app and API share one
# origin (no CORS). Works with no domain, with a domain (automatic HTTPS), or
# behind a proxy or CDN that terminates TLS.
#
# Answers can be given up front, which also lets it run without a terminal:
#   REDCELL_DEPLOY_MODE   ip | domain | proxy   (or 1 | 2 | 3)
#   REDCELL_DOMAIN        the domain, for the domain and proxy modes
#   REDCELL_ACCEPT_HTTP   1 to accept plain HTTP in ip mode
#   REDCELL_INSTALL_DOCKER 1 to install Docker without asking
#   REDCELL_DEPLOY_VERSION image version to pin, such as 1.2.3; empty removes the pin

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  cat <<'EOF'
Usage: deploy.sh [-h|--help]

Deploy or update the REDCELL stack with a Caddy reverse proxy.

Environment variables:
  REDCELL_DEPLOY_MODE    ip | domain | proxy   (or 1 | 2 | 3)
  REDCELL_DOMAIN         the domain, for the domain and proxy modes
  REDCELL_ACCEPT_HTTP    1 to accept plain HTTP in ip mode
  REDCELL_INSTALL_DOCKER 1 to install Docker without asking
  REDCELL_DEPLOY_VERSION image version to pin, such as 1.2.3; empty removes the pin
EOF
  exit 0
fi

cd "$(dirname "$0")"
ENV_FILE=".env"
DISK_GB_FIRST_RUN=20
DISK_GB_UPDATE=5

say() { printf '%s\n' "$*"; }
TTY=""
if [ -t 0 ]; then TTY="/dev/stdin"; elif (: </dev/tty) 2>/dev/null; then TTY="/dev/tty"; fi
ask() {
  local p="$1" d="${2:-}" a=""
  if [ -n "$TTY" ]; then
    printf '%s' "$p" >&2
    read -r a <"$TTY" || true
  fi
  printf '%s' "${a:-$d}"
}
valid_domain() { printf '%s' "$1" | grep -qE '^[A-Za-z0-9][A-Za-z0-9.-]*$'; }

set_env() {
  local key="$1" val="$2"
  touch "$ENV_FILE"
  if grep -qE "^${key}=" "$ENV_FILE"; then
    sed -i.bak "s|^${key}=.*|${key}=${val}|" "$ENV_FILE" && rm -f "$ENV_FILE.bak"
  else
    printf '%s=%s\n' "$key" "$val" >> "$ENV_FILE"
  fi
}

env_value() {
  [ -f "$ENV_FILE" ] || return 0
  sed -n "s/^[[:space:]]*\(export[[:space:]][[:space:]]*\)\{0,1\}$1[[:space:]]*=//p" "$ENV_FILE" | tail -n 1 \
    | sed -e 's/[[:space:]]#.*$//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e "s/^[\"']//" -e "s/[\"']\$//"
}

ask_domain() {
  local d="${REDCELL_DOMAIN:-}"
  if [ -n "$d" ] && ! valid_domain "$d"; then
    say "REDCELL_DOMAIN is not a valid domain: $d" >&2
    exit 1
  fi
  while ! valid_domain "$d"; do
    if [ -z "$TTY" ]; then
      say "A domain is needed. Set REDCELL_DOMAIN and run this again." >&2
      exit 1
    fi
    d=$(ask "  Domain (e.g. redcell.example.com): " "")
  done
  printf '%s' "$d"
}

server_ip() {
  curl -fsS --connect-timeout 5 --max-time 8 https://api.ipify.org 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}' || echo "your-server-ip"
}

admin_password="${REDCELL_ADMIN_PASSWORD-$(env_value REDCELL_ADMIN_PASSWORD)}"
if [ "$admin_password" = "admin" ]; then
  say "REDCELL_ADMIN_PASSWORD is set to \"admin\", which only works in development." >&2
  say "Set your own password in .env, or remove the line to have one generated, and run this again." >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  say "Docker is not installed."
  if [ "${REDCELL_INSTALL_DOCKER:-}" = "1" ]; then yn="y"; else
    yn=$(ask "Install it now with the official get.docker.com script? [Y/n]: " "y")
  fi
  case "$yn" in
    n|N|no|NO) say "Install Docker, then re-run this script: https://docs.docker.com/engine/install/"; exit 1 ;;
    *) curl -fsSL https://get.docker.com | sh ;;
  esac
fi
if ! docker compose version >/dev/null 2>&1; then
  say "The Docker Compose plugin is missing; attempting to install it..."
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update -y && apt-get install -y docker-compose-plugin
  fi
fi
if ! docker compose version >/dev/null 2>&1; then
  say "Could not set up the Docker Compose plugin. Install it, then re-run this script."
  exit 1
fi

check_disk() {
  local root free need yn
  root=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)
  case "$(docker info --format '{{.DriverStatus}}' 2>/dev/null || true)" in
    *io.containerd.snapshotter*) root="/var/lib/containerd" ;;
  esac
  [ -d "$root" ] || root="/"
  free=$(df -Pk "$root" 2>/dev/null | awk 'NR==2 {print int($4 / 1048576)}' || true)
  case "$free" in ''|*[!0-9]*) return 0 ;; esac
  need=$DISK_GB_FIRST_RUN
  if docker image inspect ghcr.io/martian56/redcell-kali:latest >/dev/null 2>&1; then need=$DISK_GB_UPDATE; fi
  if [ "$free" -ge "$need" ]; then return 0; fi
  say "WARNING: only ${free} GB is free on the disk that holds Docker's images (${root}). REDCELL needs about ${need} GB."
  if [ "$need" = "$DISK_GB_FIRST_RUN" ]; then
    say "The first run downloads the Kali image, and it fails when the disk is full."
  fi
  if [ -n "$TTY" ] && [ -z "${REDCELL_DEPLOY_MODE:-}" ]; then
    yn=$(ask "Continue anyway? [y/N]: " "n")
    case "$yn" in
      y|Y|yes|YES) ;;
      *) say "Stopped. Free some space or use a larger disk, then run this again."; exit 1 ;;
    esac
  fi
  say ""
}
check_disk

say "=================================================="
say " REDCELL deploy"
say "=================================================="
say ""
say "How will REDCELL be reached?"
say "  1) This server directly, no domain (plain HTTP on the server IP)"
say "  2) A domain pointed straight at this server (automatic HTTPS)"
say "  3) A domain behind Cloudflare, Coolify, or another proxy or CDN (the proxy provides HTTPS)"
case "${REDCELL_DEPLOY_MODE:-}" in
  1|ip) mode=1 ;;
  2|domain) mode=2 ;;
  3|proxy) mode=3 ;;
  "") mode=$(ask "Choose [1/2/3] (default 1): " "1") ;;
  *) say "REDCELL_DEPLOY_MODE must be ip, domain or proxy."; exit 1 ;;
esac

case "$mode" in
  2)
    say ""
    domain=$(ask_domain) || exit 1
    set_env SITE_ADDRESS "$domain"
    set_env CADDYFILE "Caddyfile"
    set_env REDCELL_COOKIE_SECURE "true"
    set_env REDCELL_CORS_ORIGINS "https://${domain}"
    set_env REDCELL_ENV "production"
    url="https://${domain}"
    say ""
    say "Point an A or AAAA record for ${domain} at this server before continuing."
    say "Caddy requests a TLS certificate automatically on first request."
    ;;
  3)
    say ""
    domain=$(ask_domain) || exit 1
    set_env SITE_ADDRESS "$domain"
    set_env CADDYFILE "Caddyfile.proxy"
    set_env REDCELL_COOKIE_SECURE "true"
    set_env REDCELL_CORS_ORIGINS "https://${domain}"
    set_env REDCELL_ENV "production"
    url="https://${domain}"
    say ""
    say "Point your proxy or CDN at this server. On Cloudflare, set the SSL mode to Full."
    say "The proxy provides the public certificate; the origin serves its own."
    say "If the proxy connects from public addresses (a CDN such as Cloudflare), set"
    say "TRUSTED_PROXIES in .env to its address ranges. See docs/DEPLOY.md."
    ;;
  *)
    say ""
    say "WARNING: without a domain, REDCELL is served over plain HTTP."
    say "Login credentials and session cookies are not encrypted in transit."
    if [ "${REDCELL_ACCEPT_HTTP:-}" = "1" ]; then ok="y"; else
      ok=$(ask "Continue with an insecure HTTP deployment? [y/N]: " "n")
    fi
    case "$ok" in
      y|Y|yes|YES) ;;
      *) say "Aborted. Re-run and choose a domain for HTTPS, or set REDCELL_ACCEPT_HTTP=1 to accept plain HTTP."; exit 1 ;;
    esac
    ip=$(server_ip)
    host="$ip"
    case "$ip" in *:*) host="[$ip]" ;; esac
    set_env SITE_ADDRESS ":80"
    set_env CADDYFILE "Caddyfile"
    set_env REDCELL_COOKIE_SECURE "false"
    set_env REDCELL_CORS_ORIGINS "http://${host}"
    set_env REDCELL_ENV "production"
    url="http://${host}"
    ;;
esac

set_env REDCELL_COMPOSE_DIR "$(pwd)"
if [ -n "${REDCELL_DEPLOY_VERSION+x}" ]; then
  set_env REDCELL_VERSION "$REDCELL_DEPLOY_VERSION"
fi

say ""
say "Pulling images..."
docker compose pull

say "Starting the stack..."
docker compose up -d

api_id=$(docker compose ps -a -q api 2>/dev/null || true)
app_env=$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$api_id" 2>/dev/null || true)
app_value() { printf '%s\n' "$app_env" | sed -n "s/^$1=//p"; }
username=$(app_value REDCELL_ADMIN_USERNAME)
username="${username:-admin}"
own_password=$(app_value REDCELL_ADMIN_PASSWORD | tr -d '[:space:]')

password=$(docker compose logs --no-log-prefix init-secrets 2>/dev/null \
  | awk '/generated an admin password/ {getline; gsub(/^[ \t]+|[ \t]+$/, ""); print; exit}' || true)

say ""
say "=================================================="
say " REDCELL is starting at: ${url}"
say ""
say " Username: ${username}"
if [ -n "$own_password" ]; then
  say " Password: using the password from REDCELL_ADMIN_PASSWORD"
  say " It is set when the account is first created. If you have changed it since, use your own."
elif [ -n "$password" ]; then
  say " Password: ${password}"
  say " Log in and change the password in Settings."
else
  say " The admin password was generated on the first run. Read it with:"
  say "   docker compose exec api cat /run/redcell/admin_password"
  say " If you have already changed it, use your own."
fi
say "=================================================="
