"""Runtime version, release notes and in-app self-update."""

from __future__ import annotations

import os
import shutil

from fastapi import APIRouter, Depends, HTTPException
from redcell_core.capabilities import host_capabilities
from redcell_core.logs import get_logger
from redcell_core.models import Run
from redcell_core.repositories import notifications as notifications_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.repositories import system_updates as updates_repo
from redcell_core.repositories.runs import LIVE_STATUSES
from redcell_core.schemas import DEFAULT_KALI_IMAGE, DEFAULT_MOBILE_IMAGE, Camel
from redcell_core.security import User, current_user
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .. import kali as kali_mod
from .. import releases as rel
from .. import updater
from ..deps import db

router = APIRouter(tags=["system"], dependencies=[Depends(current_user)])

LOW_DISK_GB = 5.0
UPDATE_KIND = "update_available"
NOTIFY_LOCK = 0x52435550


class VersionInfo(Camel):
    current: str
    latest: str | None = None
    update_available: bool = False
    checked_at: str | None = None


class ReleaseNote(Camel):
    tag: str
    version: str
    name: str
    published_at: str | None = None
    body: str = ""
    url: str
    kali_version: str | None = None
    mobile_version: str | None = None


class ReleasesInfo(Camel):
    current: str
    latest: str | None = None
    update_available: bool = False
    checked_at: str | None = None
    error: str | None = None
    releases: list[ReleaseNote] = []


class UpdateStarted(Camel):
    started: bool
    detail: str
    id: str | None = None


class FeatureAvailability(Camel):
    available: bool
    reason: str


class HostInfo(Camel):
    docker_reachable: bool = False
    os: str = ""
    os_type: str = ""
    kernel: str = ""
    arch: str = ""
    cpus: int = 0
    ram_gb: float = 0.0


class Capabilities(Camel):
    host: HostInfo
    features: dict[str, FeatureAvailability]


class UpdateCheck(Camel):
    key: str
    level: str
    title: str
    detail: str


class UpdateChecks(Camel):
    can_update: bool
    self_update: bool
    reason: str
    manual_command: str
    target: str | None = None
    checks: list[UpdateCheck] = []


class UpdateStep(Camel):
    key: str
    label: str
    state: str
    started_at: str | None = None
    finished_at: str | None = None


class UpdateRecord(Camel):
    id: str
    from_version: str
    to_version: str
    started_by: str
    status: str
    error: str | None = None
    steps: list[UpdateStep] = []
    started_at: str
    finished_at: str | None = None


class UpdateStatus(Camel):
    current: str
    update: UpdateRecord | None = None


class ImageInfo(Camel):
    image: str
    in_use: str | None = None
    expected: str | None = None
    latest_release_expects: str | None = None
    differs: bool | None = None
    pull_command: str | None = None
    detail: str = ""


def current_version() -> str:
    return os.environ.get("REDCELL_VERSION") or "dev"


def _norm(v: str | None) -> tuple[int, ...]:
    return rel.norm(v)


def update_available(current: str, latest: str | None) -> bool:
    if not latest or current == "dev":
        return False
    return _norm(latest) > _norm(current)


async def _notify_new_release(s: AsyncSession, current: str, cache: rel.ReleaseCache) -> None:
    top = rel.latest(cache)
    if top is None or not update_available(current, top.tag):
        return
    title = f"REDCELL {top.version} is available"
    try:
        if await notifications_repo.exists(s, kind=UPDATE_KIND, title=title):
            return
        await s.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": NOTIFY_LOCK})
        if await notifications_repo.exists(s, kind=UPDATE_KIND, title=title):
            return
        await notifications_repo.notify(
            s, kind=UPDATE_KIND, title=title,
            body=f"You are on {current}. Read what changed and update from the Updates page.",
            link="updates")
        await s.commit()
    except Exception:
        get_logger("system").debug("release notification failed", exc_info=True)


def _record(row) -> UpdateRecord:
    return UpdateRecord(
        id=row.id, from_version=row.from_version, to_version=row.to_version,
        started_by=row.started_by, status=row.status, error=row.error,
        steps=[UpdateStep(**st) for st in (row.steps or [])],
        started_at=row.started_at, finished_at=row.finished_at)


def _releases_info(current: str, cache: rel.ReleaseCache) -> ReleasesInfo:
    top = rel.latest(cache)
    return ReleasesInfo(
        current=current,
        latest=top.tag if top else None,
        update_available=update_available(current, top.tag if top else None),
        checked_at=cache.checked_at,
        error=cache.error,
        releases=[ReleaseNote(tag=r.tag, version=r.version, name=r.name, published_at=r.published_at,
                              body=r.body, url=r.url, kali_version=r.kali_version,
                              mobile_version=r.mobile_version) for r in cache.releases],
    )


@router.get("/system/version", response_model=VersionInfo)
async def version(s: AsyncSession = Depends(db)) -> VersionInfo:
    current = current_version()
    cache = await rel.refresh()
    await _notify_new_release(s, current, cache)
    top = rel.latest(cache)
    latest = top.tag if top else None
    return VersionInfo(current=current, latest=latest, update_available=update_available(current, latest),
                       checked_at=cache.checked_at)


@router.get("/system/releases", response_model=ReleasesInfo)
async def releases(s: AsyncSession = Depends(db)) -> ReleasesInfo:
    current = current_version()
    cache = await rel.refresh()
    await _notify_new_release(s, current, cache)
    return _releases_info(current, cache)


@router.post("/system/releases/check", response_model=ReleasesInfo)
async def check_releases(s: AsyncSession = Depends(db)) -> ReleasesInfo:
    current = current_version()
    cache = await rel.refresh(force=True)
    await _notify_new_release(s, current, cache)
    return _releases_info(current, cache)


async def _self_update(current: str, docker_reachable: bool) -> FeatureAvailability:
    ok, reason = updater.availability(current, docker_reachable)
    return FeatureAvailability(available=ok, reason=reason)


@router.get("/system/capabilities", response_model=Capabilities)
async def capabilities() -> Capabilities:
    data = await host_capabilities()
    features = {k: FeatureAvailability(**v) for k, v in data["features"].items()}
    features["self_update"] = await _self_update(current_version(), bool(data["host"].get("docker_reachable")))
    return Capabilities(host=HostInfo(**data["host"]), features=features)


def _free_disk_gb() -> float | None:
    for path in (updater.DATA_ROOT, "/"):
        try:
            return shutil.disk_usage(path).free / (1024 ** 3)
        except OSError:
            continue
    return None


@router.get("/system/update/checks", response_model=UpdateChecks)
async def update_checks(s: AsyncSession = Depends(db)) -> UpdateChecks:
    current = current_version()
    await updater.reconcile(s, current)
    data = await host_capabilities()
    self_update = await _self_update(current, bool(data["host"].get("docker_reachable")))
    cache = await rel.refresh()
    top = rel.latest(cache)
    target = top.tag if top else None
    checks: list[UpdateCheck] = []

    live = int(await s.scalar(select(func.count()).select_from(Run).where(Run.status.in_(LIVE_STATUSES))) or 0)
    if live:
        checks.append(UpdateCheck(
            key="runs", level="warn", title=f"{live} run{'s' if live != 1 else ''} in progress",
            detail="The worker restarts during the update, so running work stops. Finish or stop it first."))
    else:
        checks.append(UpdateCheck(key="runs", level="ok", title="No runs in progress",
                                  detail="Nothing is running that the restart would stop."))

    free = _free_disk_gb()
    if free is None:
        checks.append(UpdateCheck(key="disk", level="unknown", title="Free disk space unknown",
                                  detail="The API could not read the free space on this host."))
    elif free < LOW_DISK_GB:
        checks.append(UpdateCheck(
            key="disk", level="warn", title=f"Low disk space: {free:.1f} GB free",
            detail=f"The new images need a few GB. Free up space if you can (under {LOW_DISK_GB:.0f} GB is tight)."))
    else:
        checks.append(UpdateCheck(key="disk", level="ok", title=f"{free:.1f} GB free",
                                  detail="Enough room to download the new images."))

    if target and update_available(current, target):
        mig = await rel.migrations_between(current, target)
        if not mig["known"]:
            checks.append(UpdateCheck(
                key="migration", level="unknown", title="Database changes unknown",
                detail=f"REDCELL can't tell whether this update changes the database: {mig['reason']}. "
                       "Back up the database first to be safe."))
        elif mig["count"]:
            n = mig["count"]
            checks.append(UpdateCheck(
                key="migration", level="warn", title=f"Includes {n} database migration{'s' if n != 1 else ''}",
                detail="The database is upgraded during the update. Take a backup first, since going "
                       "back to the old version afterwards is not automatic."))
        else:
            checks.append(UpdateCheck(key="migration", level="ok", title="No database changes",
                                      detail="No migrations were added between these versions."))

    running = await updates_repo.running(s)
    can = self_update.available and running is None
    reason = self_update.reason if not self_update.available else (
        "An update is already in progress." if running is not None else self_update.reason)
    return UpdateChecks(can_update=can, self_update=self_update.available, reason=reason, manual_command=updater.manual_command(),
                        target=target, checks=checks)


@router.get("/system/kali", response_model=ImageInfo)
async def kali(s: AsyncSession = Depends(db)) -> ImageInfo:
    cfg = await settings_repo.get(s)
    image = str((cfg.execution or {}).get("docker_image") or DEFAULT_KALI_IMAGE)
    top = rel.latest(await rel.refresh())
    return ImageInfo(**await kali_mod.image_status(kali_mod.KALI, image, top.kali_version if top else None))


@router.get("/system/mobile", response_model=ImageInfo)
async def mobile(s: AsyncSession = Depends(db)) -> ImageInfo:
    cfg = await settings_repo.get(s)
    image = str((cfg.execution or {}).get("mobile_docker_image") or DEFAULT_MOBILE_IMAGE)
    top = rel.latest(await rel.refresh())
    return ImageInfo(**await kali_mod.image_status(kali_mod.MOBILE, image, top.mobile_version if top else None))


@router.post("/system/update", response_model=UpdateStarted)
async def start_update(user: User = Depends(current_user), s: AsyncSession = Depends(db)) -> UpdateStarted:
    if user.role != "admin":
        raise HTTPException(403, "Only an admin can start an update.")
    current = current_version()
    if not updater.compose_dir():
        raise HTTPException(400, "Updating from the app is not set up on this server. "
                                 "Use the command on the Updates page instead.")
    await updater.reconcile(s, current)
    if await updates_repo.running(s) is not None:
        raise HTTPException(409, "An update is already in progress.")
    cache = await rel.refresh()
    top = rel.latest(cache)
    row = await updates_repo.create(s, from_version=current, to_version=top.version if top else "",
                                    started_by=user.username)
    await s.commit()
    try:
        await updater.launch(row.id)
    except Exception as exc:
        await updates_repo.finish(s, row, status=updates_repo.FAILED,
                                  error=f"Could not start the updater: {exc}")
        await s.commit()
        raise HTTPException(500, f"could not start the updater: {exc}") from None
    return UpdateStarted(started=True, id=row.id,
                         detail="Update started. The stack will pull new images and restart shortly.")


@router.get("/system/update/status", response_model=UpdateStatus)
async def update_status(s: AsyncSession = Depends(db)) -> UpdateStatus:
    current = current_version()
    await updater.reconcile(s, current)
    row = await updates_repo.latest(s)
    return UpdateStatus(current=current, update=_record(row) if row else None)


@router.get("/system/update/history", response_model=list[UpdateRecord])
async def update_history(s: AsyncSession = Depends(db)) -> list[UpdateRecord]:
    await updater.reconcile(s, current_version())
    return [_record(r) for r in await updates_repo.list_recent(s)]
