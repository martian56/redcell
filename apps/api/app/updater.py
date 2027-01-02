"""In-app update: launch the one-shot updater container and follow its progress."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import re
import shlex
from pathlib import Path

from redcell_core.repositories import system_updates as repo
from sqlalchemy.ext.asyncio import AsyncSession

DATA_ROOT = "/var/lib/redcell"
STALL_SECONDS = 40 * 60
GONE_GRACE_SECONDS = 120
ERROR_TAIL = 1500
_ID = re.compile(r"^upd-[0-9a-f]{8,16}$")

STEPS: list[tuple[str, str]] = [
    ("files", "Refresh the install files"),
    ("pull", "Download the new images"),
    ("migrate", "Apply database changes"),
    ("restart", "Restart REDCELL"),
]
LABELS = dict(STEPS)

SCRIPT = r"""
set -u
d="$RC_STATE/$RC_UPDATE_ID"
mkdir -p "$d"
mark() { printf '%s %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" >> "$d/steps"; }
step() {
  k="$1"; shift
  mark "$k" start
  if "$@" > "$d/$k.log" 2>&1; then mark "$k" ok; else mark "$k" fail; exit 1; fi
}
soft_step() {
  k="$1"; shift
  mark "$k" start
  "$@" > "$d/$k.log" 2>&1
  case $? in
    0) mark "$k" ok ;;
    2) mark "$k" fail; exit 1 ;;
    *) mark "$k" skip ;;
  esac
}
repo() { git -c safe.directory="$PWD" "$@"; }
refresh_files() {
  if ! command -v git >/dev/null; then echo "git is not available in the updater image"; return 1; fi
  if [ ! -e .git ]; then echo "$PWD is not a git checkout"; return 1; fi
  owner=$(stat -c %u:%g .)
  before=$(repo rev-parse HEAD)
  state=$(repo status --porcelain | cksum)
  code=0
  if ! timeout 300 git -c safe.directory="$PWD" fetch; then
    code=1
  elif ! repo merge --ff-only '@{u}'; then
    code=1
    if [ "$(repo status --porcelain | cksum)" != "$state" ]; then
      echo "The checkout was left partly updated. Run git status in $PWD and fix it before updating again."
      code=2
    fi
  fi
  after=$(repo rev-parse HEAD)
  if [ "$before" != "$after" ] && repo diff --name-only "$before" "$after" -- docker/caddy | grep -q .; then
    [ -d .git ] && : > .git/redcell-recreate-caddy
  fi
  if [ "$owner" != "$(id -u):$(id -g)" ]; then
    owned=0
    chown -R "$owner" .git || owned=1
    repo ls-tree -r -t -z --name-only HEAD | xargs -0 chown -h "$owner" || owned=1
    if [ "$owned" -ne 0 ]; then
      echo "Could not give the files back to their owner. Run chown -R $owner $PWD on the server."
      [ "$code" -ne 0 ] || code=1
    fi
  fi
  return "$code"
}
restart_all() {
  docker compose up -d || return 1
  if [ -e .git/redcell-recreate-caddy ]; then
    docker compose up -d --force-recreate --no-deps caddy || return 1
    rm -f .git/redcell-recreate-caddy
  fi
}
worker_files() {
  if grep -qsE '^(export[[:space:]]+)?COMPOSE_FILE=.' .env; then return; fi
  id=$(docker compose ps -a -q worker 2>/dev/null | head -n 1)
  [ -n "$id" ] || return
  label='{{ index .Config.Labels "com.docker.compose.project.config_files" }}'
  files=$(docker inspect --format "$label" "$id" 2>/dev/null)
  out=""
  IFS=,
  for f in $files; do
    f="${f#"$RC_COMPOSE_DIR"/}"
    f="${f#/repo/}"
    case "$f" in /*) return ;; esac
    [ -f "$f" ] || return
    out="$out${out:+:}$f"
  done
  [ "$out" = docker-compose.yml ] || printf '%s' "$out"
}
soft_step files refresh_files
files=$(worker_files)
if [ -n "$files" ]; then export COMPOSE_FILE="$files"; fi
step pull docker compose pull
step migrate docker compose run --rm -T migrate
step restart restart_all
mark done ok
"""


def state_dir() -> Path:
    return Path(os.environ.get("REDCELL_UPDATE_STATE_DIR") or f"{DATA_ROOT}/updates")


def compose_dir() -> str:
    return (os.environ.get("REDCELL_COMPOSE_DIR") or "").strip()


def updater_image() -> str:
    return os.environ.get("REDCELL_UPDATER_IMAGE") or "docker:cli"


def availability(current: str, docker_reachable: bool) -> tuple[bool, str]:
    if not compose_dir():
        return False, "In-app update is off on this install because REDCELL_COMPOSE_DIR is not set."
    if not docker_reachable:
        return False, "The API can't reach Docker on this host, so it can't run the updater."
    if current == "dev":
        return False, "This is a development build. It doesn't track releases, so it can't update itself."
    return True, "The API can start the updater container on this host."


def manual_command() -> str:
    where = shlex.quote(compose_dir()) if compose_dir() else "~/redcell"
    return f"cd {where}\ngit pull\ndocker compose pull\ndocker compose up -d"


async def _exec(*cmd: str, timeout: float = 60.0) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "timed out"
    return proc.returncode or 0, (out or b"").decode(errors="replace")


async def data_volume() -> str | None:
    me = os.environ.get("HOSTNAME") or ""
    if not me:
        return None
    try:
        code, out = await _exec("docker", "inspect", "--format", "{{json .Mounts}}", me, timeout=10)
    except Exception:
        return None
    if code != 0:
        return None
    try:
        mounts = json.loads(out.strip() or "[]")
    except ValueError:
        return None
    for m in mounts if isinstance(mounts, list) else []:
        if isinstance(m, dict) and m.get("Destination") == DATA_ROOT and m.get("Name"):
            return str(m["Name"])
    return None


def container_name(update_id: str) -> str:
    return f"redcell-updater-{update_id.removeprefix('upd-')}"


async def launch(update_id: str) -> bool:
    """Start the updater. Returns whether it can report step progress."""
    if not _ID.match(update_id):
        raise ValueError("bad update id")
    repo_dir = compose_dir().rstrip("/")
    if not repo_dir.startswith("/"):
        raise ValueError("REDCELL_COMPOSE_DIR must be the absolute path of the checkout on the host")
    volume = await data_volume()
    cmd = ["docker", "run", "-d", "--rm", "--name", container_name(update_id),
           "-v", "/var/run/docker.sock:/var/run/docker.sock",
           "-v", f"{repo_dir}:{repo_dir}", "-w", repo_dir,
           "-e", f"RC_UPDATE_ID={update_id}", "-e", f"RC_COMPOSE_DIR={repo_dir}"]
    if volume:
        cmd += ["-v", f"{volume}:/state", "-e", "RC_STATE=/state/updates"]
    else:
        cmd += ["-e", "RC_STATE=/tmp/redcell-updates"]
    cmd += [updater_image(), "sh", "-c", SCRIPT]
    code, out = await _exec(*cmd, timeout=120)
    if code != 0:
        raise RuntimeError(out.strip()[-300:] or f"docker run exited with {code}")
    return volume is not None


def read_marks(update_id: str) -> list[tuple[str, str, str]]:
    path = state_dir() / update_id / "steps"
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    marks: list[tuple[str, str, str]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3:
            marks.append((parts[0], parts[1], parts[2]))
    return marks


def read_log_tail(update_id: str, key: str) -> str:
    path = state_dir() / update_id / f"{key}.log"
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return ""
    return text.strip()[-ERROR_TAIL:]


def build_steps(marks: list[tuple[str, str, str]]) -> list[dict]:
    seen: dict[str, dict] = {}
    for at, key, state in marks:
        if key not in LABELS:
            continue
        entry = seen.setdefault(key, {"key": key, "label": LABELS[key], "state": "pending",
                                      "startedAt": None, "finishedAt": None})
        if state == "start":
            entry["state"] = "active"
            entry["startedAt"] = at
        elif state == "ok":
            entry["state"] = "done"
            entry["finishedAt"] = at
        elif state == "fail":
            entry["state"] = "failed"
            entry["finishedAt"] = at
        elif state == "skip":
            entry["state"] = "skipped"
            entry["finishedAt"] = at
    without_files = bool(seen) and "files" not in seen
    return [seen.get(k) or {"key": k, "label": label, "state": "pending", "startedAt": None, "finishedAt": None}
            for k, label in STEPS if not (k == "files" and without_files)]


def _age(iso: str | None, now: dt.datetime) -> float:
    if not iso:
        return 0.0
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.UTC)
    return (now - t).total_seconds()


async def updater_running(update_id: str) -> bool | None:
    try:
        code, out = await _exec("docker", "inspect", "--format", "{{.State.Running}}",
                                container_name(update_id), timeout=10)
    except Exception:
        return None
    if code != 0:
        return False
    return out.strip() == "true"


def _same(a: str, b: str) -> bool:
    return a.strip().lstrip("vV") == b.strip().lstrip("vV")


async def reconcile(s: AsyncSession, current: str, now: dt.datetime | None = None) -> None:
    """Settle a running update from the updater's marks and the version this API runs."""
    row = await repo.running(s)
    if row is None:
        return
    now = now or dt.datetime.now(dt.UTC)
    marks = read_marks(row.id)
    steps = build_steps(marks)
    failed = next((st for st in steps if st["state"] == "failed"), None)
    done = any(key == "done" and state == "ok" for _, key, state in marks)
    on_target = bool(row.to_version) and _same(current, row.to_version)

    if failed is not None:
        tail = read_log_tail(row.id, failed["key"])
        msg = f"{failed['label']} failed."
        await repo.finish(s, row, status=repo.FAILED, error=f"{msg}\n{tail}" if tail else msg, steps=steps)
        return
    if done:
        if not row.to_version or on_target:
            await repo.finish(s, row, status=repo.SUCCEEDED, steps=steps)
        else:
            await repo.finish(s, row, status=repo.FAILED, steps=steps, error=(
                f"The updater finished, but REDCELL is still on {current}. "
                f"The {row.to_version} images may not be published yet."))
        return
    last = marks[-1][0] if marks else row.started_at
    idle = _age(last, now)
    if not marks and on_target and not _same(row.from_version, current):
        if await updater_running(row.id) is not True:
            await repo.finish(s, row, status=repo.UNCONFIRMED, steps=steps, error=(
                f"The API now runs {current}, but the updater could not report its steps, so the "
                "worker and web could not be confirmed. Check `docker compose ps` on the server."))
            return
    elif idle > GONE_GRACE_SECONDS:
        alive = await updater_running(row.id)
        if alive is False:
            await repo.finish(s, row, status=repo.FAILED, steps=steps, error=(
                "The updater container stopped before it finished. Check `docker compose ps` on the server."))
            return
        if alive is None and idle > STALL_SECONDS:
            await repo.finish(s, row, status=repo.FAILED, steps=steps, error=(
                "The update stopped reporting progress. Check `docker compose ps` and "
                "`docker compose logs` on the server."))
            return
    if steps != (row.steps or []):
        row.steps = steps
        await s.flush()
