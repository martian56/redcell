#!/usr/bin/env bash
set -euo pipefail

base="${1:?usage: check-image-versions.sh <base ref>}"
changed="$(git diff --name-only "$base"...HEAD)"
failed=0

bumped() {
  grep -qx "docker/$1/VERSION" <<<"$changed"
}

for image in kali mobile; do
  if grep -E "^docker/$image/" <<<"$changed" | grep -qvx "docker/$image/VERSION" && ! bumped "$image"; then
    echo "::error file=docker/$image/VERSION::Files in docker/$image changed, so raise docker/$image/VERSION. A release only publishes an image version that is not on GHCR yet, so without a new version this change never reaches a server."
    failed=1
  fi
done

if bumped kali && ! bumped mobile; then
  echo "::error file=docker/mobile/VERSION::docker/kali/VERSION changed, so raise docker/mobile/VERSION too. The mobile image is built on the Kali image and is only rebuilt for a new version."
  failed=1
fi

exit "$failed"
