#!/usr/bin/env bash
# REDCELL one-line installer.
#   curl -fsSL https://raw.githubusercontent.com/martian56/redcell/main/install.sh | bash
# Fetches the repository (or updates an existing copy) and hands over to deploy.sh.
# Optional environment: REDCELL_DIR, REDCELL_REF, and the REDCELL_DEPLOY_* answers deploy.sh reads.
# REDCELL_REF is a branch, a tag or a full commit hash. A release tag such as v1.2.3 also pins the images to 1.2.3.
set -euo pipefail

main() {
  local repo="https://github.com/martian56/redcell.git"
  local dir="${REDCELL_DIR:-$HOME/redcell}"
  local ref="${REDCELL_REF:-}"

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

  local version=""

  checkout_ref() {
    if git -C "$dir" ls-remote --exit-code --heads origin "refs/heads/$ref" >/dev/null; then
      git -C "$dir" remote set-branches --add origin "$ref"
      git -C "$dir" fetch origin
      if git -C "$dir" show-ref --verify --quiet "refs/heads/$ref"; then
        git -C "$dir" checkout "$ref" --
      else
        git -C "$dir" checkout -b "$ref" --track "refs/remotes/origin/$ref"
      fi
      git -C "$dir" merge --ff-only "refs/remotes/origin/$ref"
    else
      git -C "$dir" fetch origin "$ref"
      if [[ "$ref" =~ ^v([0-9]+\.[0-9]+\.[0-9]+)$ ]]; then
        version="${BASH_REMATCH[1]}"
      fi
      # Check before the checkout, so a refusal leaves the previous one in place.
      if ! git -C "$dir" grep -q 'REDCELL_VERSION' FETCH_HEAD -- docker-compose.yml; then
        say "$ref cannot be pinned: its docker-compose.yml always uses the newest images. See Rolling back in docs/UPDATING.md."
        exit 1
      fi
      git -C "$dir" checkout --detach FETCH_HEAD
    fi
  }

  if [ -d "$dir/.git" ]; then
    say "Updating the existing copy in $dir..."
    if [ -n "$ref" ]; then
      checkout_ref
    elif git -C "$dir" symbolic-ref -q HEAD >/dev/null; then
      git -C "$dir" pull --ff-only
    elif grep -qE 'redcell-(api|worker|web):latest' "$dir/docker-compose.yml"; then
      say "$dir is on an older tag or commit whose docker-compose.yml always uses the newest images, and those may not start with it."
      say "Nothing was changed. Set REDCELL_REF=main to go back to the newest release, or see Rolling back in docs/UPDATING.md on main to stay on the old one."
      exit 1
    else
      say "$dir is on a tag or commit, so it stays there. Set REDCELL_REF=main to go back to the newest release."
    fi
  elif [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
    say "$dir exists and is not a REDCELL checkout. Set REDCELL_DIR to another folder and run this again."
    exit 1
  else
    say "Downloading REDCELL into $dir..."
    git clone --depth 1 --branch main "$repo" "$dir"
    if [ -n "$ref" ]; then
      checkout_ref
    fi
  fi

  cd "$dir"

  if [ -n "$ref" ]; then
    export REDCELL_DEPLOY_VERSION="$version"
  fi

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
