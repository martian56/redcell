#!/usr/bin/env bash
# REDCELL one-line installer.
#   curl -fsSL https://raw.githubusercontent.com/martian56/redcell/main/install.sh | bash
# Fetches the repository (or updates an existing copy) and hands over to deploy.sh.
# Optional environment: REDCELL_DIR, REDCELL_REF, and the REDCELL_DEPLOY_* answers deploy.sh reads.
set -euo pipefail

main() {
  local repo="https://github.com/martian56/redcell.git"
  local dir="${REDCELL_DIR:-$HOME/redcell}"
  local ref="${REDCELL_REF:-main}"

  say() { printf '%s\n' "$*"; }
  as_root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi; }

  case "$(uname -s)" in
    Linux) ;;
    *) say "This installer is for Linux servers. On other systems clone the repository and follow the README."; exit 1 ;;
  esac

  if [ "$(id -u)" -ne 0 ] && ! command -v sudo >/dev/null 2>&1; then
    say "Run this as root, or install sudo first."
    exit 1
  fi

  if ! command -v git >/dev/null 2>&1; then
    say "Installing git..."
    if command -v apt-get >/dev/null 2>&1; then
      as_root apt-get update -y && as_root apt-get install -y git
    elif command -v dnf >/dev/null 2>&1; then
      as_root dnf install -y git
    elif command -v yum >/dev/null 2>&1; then
      as_root yum install -y git
    elif command -v apk >/dev/null 2>&1; then
      as_root apk add --no-cache git bash
    elif command -v pacman >/dev/null 2>&1; then
      as_root pacman -Sy --noconfirm git
    elif command -v zypper >/dev/null 2>&1; then
      as_root zypper --non-interactive install git
    else
      say "Could not install git automatically. Install git, then run this again."
      exit 1
    fi
  fi

  if [ -d "$dir/.git" ]; then
    say "Updating the existing copy in $dir..."
    git -C "$dir" pull --ff-only
  elif [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
    say "$dir exists and is not a REDCELL checkout. Set REDCELL_DIR to another folder and run this again."
    exit 1
  else
    say "Downloading REDCELL into $dir..."
    git clone --depth 1 --branch "$ref" "$repo" "$dir"
  fi

  cd "$dir"
  chmod +x deploy.sh
  if [ "$(id -u)" -eq 0 ]; then
    exec ./deploy.sh
  elif command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    exec ./deploy.sh
  else
    exec sudo -E ./deploy.sh
  fi
}

main "$@"
