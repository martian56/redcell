"""WebSocket fan-out. Each socket subscribes to one Redis channel."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import shlex
from collections.abc import AsyncIterator
from contextlib import aclosing
from urllib.parse import urlsplit

import jwt
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, WebSocketException
from redcell_core import steer
from redcell_core.bus import (
    agents_channel,
    browser_channel,
    bus,
    chat_channel,
    events_channel,
    notifications_channel,
)
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.logs import get_logger
from redcell_core.repositories import servers as servers_repo
from redcell_core.repositories import session_servers as session_servers_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.security import COOKIE_NAME


def _origin_allowed(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if origin is None:
        return True
    origin = origin.strip().lower()
    if origin in {o.lower().rstrip("/") for o in settings.origins}:
        return True
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    forwarded = ws.headers.get("x-forwarded-host", "").split(",")[0]
    return parts.netloc in {ws.headers.get("host", "").strip().lower(), forwarded.strip().lower()}


async def _require_known_origin(ws: WebSocket) -> None:
    if not _origin_allowed(ws):
        raise WebSocketException(code=4403, reason="origin not allowed")


router = APIRouter(dependencies=[Depends(_require_known_origin)])

SUBSCRIBED_FRAME = b'{"type":"subscribed"}'


def _authed(ws: WebSocket) -> bool:
    token = ws.cookies.get(COOKIE_NAME)
    if not token:
        return False
    try:
        jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        return True
    except jwt.PyJWTError:
        return False


async def _announce(ws: WebSocket, subscribed: asyncio.Event) -> None:
    await subscribed.wait()
    await ws.send_bytes(SUBSCRIBED_FRAME)


async def _shell_frames(shell_id: str, subscribed: asyncio.Event, positions: bool) -> AsyncIterator[str]:
    async with aclosing(bus.subscribe_shell(shell_id, subscribed)) as chunks:
        async for text, end, stream in chunks:
            yield json.dumps({"data": text, "end": end, "stream": stream}) if positions else text


async def _forward(ws: WebSocket, frames: AsyncIterator[str], subscribed: asyncio.Event, announce: bool) -> None:
    told = asyncio.create_task(_announce(ws, subscribed)) if announce else None
    try:
        async with aclosing(frames):
            async for payload in frames:
                if told is not None:
                    await told
                await ws.send_text(payload)
    finally:
        if told is not None:
            told.cancel()
            await asyncio.gather(told, return_exceptions=True)


async def _drain(ws: WebSocket) -> None:
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        return


async def _pump(ws: WebSocket, channel: str, announce: bool = False) -> None:
    subscribed = asyncio.Event()
    recovered = getattr(bus, "recovery_event", None)
    await _relay(ws, bus.subscribe(channel, subscribed), subscribed, announce, recovered)


async def _pump_shell(ws: WebSocket, shell_id: str, announce: bool = False) -> None:
    subscribed = asyncio.Event()
    recovered = getattr(bus, "recovery_event", None)
    await _relay(ws, _shell_frames(shell_id, subscribed, announce), subscribed, announce, recovered)


async def _relay(
    ws: WebSocket,
    frames: AsyncIterator[str],
    subscribed: asyncio.Event,
    announce: bool,
    recovered: asyncio.Event | None = None,
) -> None:
    await _pump_stream(ws, _forward(ws, frames, subscribed, announce), recovered)


async def _pump_stream(ws: WebSocket, stream, recovered: asyncio.Event | None = None) -> None:
    forward = asyncio.create_task(stream)
    drain = asyncio.create_task(_drain(ws))
    tasks = {forward, drain}
    watch = asyncio.create_task(recovered.wait()) if recovered is not None else None
    if watch is not None:
        tasks.add(watch)
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for t in pending:
        t.cancel()
    for t in pending:
        try:
            await t
        except (asyncio.CancelledError, Exception):
            pass
    if watch is not None and watch in done:
        with contextlib.suppress(Exception):
            await ws.close(code=1012)


def _parse_browser_rev(payload: str) -> int | None:
    try:
        parsed = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    rev = parsed.get("rev")
    if isinstance(rev, bool) or not isinstance(rev, int):
        return None
    return rev


async def _forward_browser_control(ws: WebSocket, session_id: str) -> None:
    ready = asyncio.Event()
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def _collect() -> None:
        try:
            async for payload in bus.subscribe(browser_channel(session_id), ready=ready):
                queue.put_nowait(payload)
        finally:
            ready.set()
            queue.put_nowait(None)

    collector = asyncio.create_task(_collect())
    try:
        await ready.wait()
        if collector.done():
            await collector
            return
        snapshot = await steer.get_browser_state_snapshot(session_id)
        if snapshot is None:
            await ws.close(code=1011)
            return
        owner, claim, last_rev = snapshot
        await ws.send_text(json.dumps({"owner": owner, "claim": claim, "rev": last_rev}))
        while True:
            payload = await queue.get()
            if payload is None:
                await collector
                return
            msg_rev = _parse_browser_rev(payload)
            if msg_rev is not None:
                if msg_rev <= last_rev:
                    continue
                last_rev = msg_rev
            await ws.send_text(payload)
    finally:
        collector.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await collector


@router.websocket("/ws/events/{run_id}")
async def ws_events(ws: WebSocket, run_id: str, ready: bool = False) -> None:
    if not _authed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    await _pump(ws, events_channel(run_id), ready)


@router.websocket("/ws/agents/{run_id}")
async def ws_agents(ws: WebSocket, run_id: str, ready: bool = False) -> None:
    if not _authed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    await _pump(ws, agents_channel(run_id), ready)


@router.websocket("/ws/chat/{run_id}")
async def ws_chat(ws: WebSocket, run_id: str, ready: bool = False) -> None:
    if not _authed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    await _pump(ws, chat_channel(run_id), ready)


@router.websocket("/ws/notifications")
async def ws_notifications(ws: WebSocket, ready: bool = False) -> None:
    if not _authed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    await _pump(ws, notifications_channel(), ready)


@router.websocket("/ws/shell/{shell_id}")
async def ws_shell(ws: WebSocket, shell_id: str, ready: bool = False) -> None:
    if not _authed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    await _pump_shell(ws, shell_id, ready)


async def _bridge(ws: WebSocket, proc: asyncio.subprocess.Process) -> None:
    """Pump raw bytes both ways between the noVNC client and the container's VNC
    server (RFB over the WebSocket)."""
    async def to_ws() -> None:
        assert proc.stdout is not None
        while True:
            chunk = await proc.stdout.read(65536)
            if not chunk:
                break
            await ws.send_bytes(chunk)

    async def to_proc() -> None:
        assert proc.stdin is not None
        try:
            while True:
                data = await ws.receive_bytes()
                proc.stdin.write(data)
                await proc.stdin.drain()
        except WebSocketDisconnect:
            return
        except Exception:
            get_logger("api.ws").exception("noVNC bridge write error")
            return

    tasks = {asyncio.create_task(to_ws()), asyncio.create_task(to_proc())}
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        # Runs even if the bridge itself is cancelled, so the docker exec never leaks.
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            proc.kill()
        except Exception:
            pass
        try:
            await proc.wait()
        except Exception:
            pass


@router.websocket("/ws/browser/{session_id}/control")
async def ws_browser_control(ws: WebSocket, session_id: str) -> None:
    if not _authed(ws):
        await ws.close(code=4401)
        return
    async with session_scope() as s:
        session = await sessions_repo.get(s, session_id)
    if session is None:
        await ws.close(code=4404)
        return
    await ws.accept()
    await _pump_stream(ws, _forward_browser_control(ws, session_id))


@router.websocket("/ws/browser/{session_id}")
async def ws_browser(ws: WebSocket, session_id: str) -> None:
    """Bridge a noVNC client to the session container's x11vnc via `docker exec`.
    Local sessions only for now; remote-server sessions are a follow-up."""
    if not _authed(ws):
        await ws.close(code=4401)
        return
    async with session_scope() as s:
        session = await sessions_repo.get(s, session_id)
    if session is None:
        await ws.close(code=4404)
        return
    if session.server_id:
        await ws.close(code=4403)  # live view for remote servers not supported yet
        return
    container = f"redcell-exec-{session_id[:12]}"
    await ws.accept()
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "exec", "-i", container, "socat", "-", "TCP:127.0.0.1:5900",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except Exception:
        await ws.close(code=1011)
        return
    await _bridge(ws, proc)


_DEVICE_SERIAL = "127.0.0.1:5555"


async def _ssh_connect(host: str, user: str, secret: str | None):
    from redcell_core.engine import ssh
    return await ssh.connect(host, username=user or "root", secret=secret)


_MAX_COORDINATE = 32767
_MAX_INPUT_TEXT = 1000
_KEY_NAME = re.compile(r"[A-Z0-9_]{1,64}")


def _coordinates(action: dict, *names: str) -> str | None:
    values = [action.get(name) for name in names]
    if any(type(v) is not int or not 0 <= v <= _MAX_COORDINATE for v in values):
        return None
    return " ".join(str(v) for v in values)


def _device_input(action: object) -> str | None:
    if not isinstance(action, dict):
        return None
    kind = action.get("type")
    if kind == "tap":
        point = _coordinates(action, "x", "y")
        return f"input tap {point}" if point else None
    if kind == "swipe":
        points = _coordinates(action, "x1", "y1", "x2", "y2")
        return f"input swipe {points}" if points else None
    if kind == "text":
        text = action.get("text")
        if not isinstance(text, str) or not 0 < len(text) <= _MAX_INPUT_TEXT or not text.isprintable():
            return None
        return f"input text {shlex.quote(text)}"
    if kind == "key":
        key = action.get("key")
        if not isinstance(key, str) or not _KEY_NAME.fullmatch(key):
            return None
        return f"input keyevent {key}"
    return None


def _device_input_argv(container: str, action: object) -> list[str] | None:
    command = _device_input(action)
    if command is None:
        return None
    return ["docker", "exec", container, "adb", "-s", _DEVICE_SERIAL, "shell", command]


async def _local_run(argv: list[str]) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    assert proc.stdout is not None
    out = await proc.stdout.read()
    await proc.wait()
    return out


@router.websocket("/ws/device/{session_id}")
async def ws_device(ws: WebSocket, session_id: str) -> None:
    """Stream the Android device's screen (periodic screencap PNGs) and forward
    operator tap/text/key input. Works over SSH to an attached mobile device host,
    or against the local deployment host (local-first) when none is attached."""
    from redcell_core.capabilities import host_capabilities

    if not _authed(ws):
        await ws.close(code=4401)
        return
    async with session_scope() as s:
        session = await sessions_repo.get(s, session_id)
        if session is None:
            await ws.close(code=4404)
            return
        row = await session_servers_repo.get_by_role(s, session_id, "mobile")
        server = secret = None
        if row is not None:
            server = await servers_repo.get(s, row.server_id)
            secret = await servers_repo.get_secret(s, row.server_id)

    container = f"redcell-exec-{session_id[:12]}"
    cap = (f"adb connect {_DEVICE_SERIAL} >/dev/null 2>&1; "
           f"adb -s {_DEVICE_SERIAL} exec-out screencap -p")

    conn = None
    if server is not None:
        try:
            conn = await _ssh_connect(server.host, getattr(server, "username", None) or "root", secret)
        except Exception:
            await ws.close(code=1011)
            return
    else:
        caps = await host_capabilities()
        if not caps["features"]["dynamic_mobile"]["available"]:
            await ws.close(code=4403)  # no device host, and this host can't run one
            return

    async def capture() -> bytes:
        if conn is not None:
            r = await conn.run(f"docker exec {container} sh -c {json.dumps(cap)}", encoding=None, check=False)
            return r.stdout or b""
        return await _local_run(["docker", "exec", container, "sh", "-c", cap])

    async def send(argv: list[str]) -> None:
        if conn is not None:
            await conn.run(shlex.join(argv), check=False)
        else:
            await _local_run(argv)

    await ws.accept()

    async def stream() -> None:
        while True:
            frame = await capture()
            if frame[:8] == b"\x89PNG\r\n\x1a\n":
                await ws.send_bytes(frame)
            await asyncio.sleep(0.35)

    async def control() -> None:
        try:
            while True:
                msg = await ws.receive_text()
                try:
                    action = json.loads(msg)
                except json.JSONDecodeError:
                    continue
                argv = _device_input_argv(container, action)
                if argv:
                    await send(argv)
        except WebSocketDisconnect:
            return
        except Exception:
            return

    tasks = {asyncio.create_task(stream()), asyncio.create_task(control())}
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if conn is not None:
            conn.close()
