"""Browser and Android device glue for executor tool calls."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from ... import steer
from ...bus import browser_channel
from ...config import settings
from ...repositories import ids
from ...storage import storage
from .. import mobile as mobkit
from .. import scope
from ..browser import page_origin


def _opt_int(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


class BrowserMobileMixin:
    async def _dispatch_browser(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if self._browser is None:
            return {"error": "browser not available for this session"}
        await self._hint_panel("browser", "the agent opened the browser")
        # Authoritative ownership: read the durable value before every action, so a
        # take/release is honored even if the live subscription missed it.
        self._browser.set_owner(await steer.get_browser_owner(self.session_id))
        exclusions = await self._current_exclusions()
        sync_exclusions = getattr(self._browser, "sync_exclusions", None)
        if sync_exclusions is not None:
            sync_res = await sync_exclusions(exclusions)
            if sync_res is not None and not sync_res.get("ok") and exclusions:
                err = str(sync_res.get("error") or "failed to apply browser exclusions")
                await self._event("orchestrator", "steer", f"blocked {name}: {err}")
                return {"ok": False, "error": err}
        if name == "browser_open":
            url = str(args.get("url", ""))
            if (blocked := await self._browser_open_block(url, exclusions)) is not None:
                return blocked
            return await self._leave_excluded(await self._browser.open(url))
        if name == "browser_click":
            return await self._leave_excluded(await self._browser.click(args.get("selector", "")))
        if name == "browser_type":
            return await self._leave_excluded(await self._browser.type(
                args.get("selector", ""), args.get("text", ""), bool(args.get("submit"))))
        if name == "browser_read":
            return await self._browser.read()
        if name == "browser_cookies":
            return await self._browser.cookies()
        if name == "browser_storage":
            return await self._browser.storage()
        if name == "browser_network":
            return await self._browser.network(
                method=str(args.get("method") or "") or None,
                url_contains=str(args.get("url_contains") or "") or None,
                status_min=_opt_int(args.get("status_min")),
                only_xhr=bool(args.get("only_xhr")))
        if name == "browser_eval":
            expression = str(args.get("expression") or "").strip()
            if not expression:
                return {"ok": False, "error": "browser_eval needs a JavaScript expression"}
            loc = await self._browser.location()
            if not loc.get("ok"):
                return loc
            url = str(loc.get("url") or "")
            if (blocked := await self._eval_gate(url)) is not None:
                return blocked
            if (blocked := await self._exclusion_block(expression)) is not None:
                return {"ok": False, **blocked}
            return await self._browser.evaluate(expression, page_origin(url))
        if name == "browser_screenshot":
            res = await self._browser.screenshot()
            if res.get("ok") and res.get("b64"):
                # Persist the PNG to the loot bucket and record it as evidence; keep the
                # blob out of the agent's context and hand back a stable artifact key.
                key = f"browser/{self.run_id}/{ids.new_id('shot')}.png"
                try:
                    await storage.put(settings.bucket_loot, key, base64.b64decode(res["b64"]), "image/png")
                    await self._record_loot({"kind": "file", "label": "browser screenshot",
                                             "value": key, "source": "browser"})
                except Exception as exc:
                    return {"ok": False, "error": f"screenshot capture ok but store failed: {exc}"[:200]}
                return {"ok": True, "captured": True, "artifact": key, "url": res.get("url"),
                        "note": "Pass this artifact to show_to_operator to show the operator the screenshot."}
            return res
        return {"error": f"unknown browser tool {name}"}

    async def _browser_open_block(self, url: str, exclusions: list[str]) -> dict[str, Any] | None:
        if not scope.is_excluded(url, exclusions):
            return None
        await self._event("orchestrator", "steer", f"blocked browser_open on excluded URL: {url[:200]}")
        return {"ok": False, "error": f"browser_open refused: {url[:200]!r} is excluded "
                                      f"({', '.join(exclusions)}); do not touch excluded hosts"}

    async def _leave_excluded(self, res: dict[str, Any]) -> dict[str, Any]:
        if isinstance(res, dict) and res.get("blocked_exclusion"):
            target = str(res.get("excluded_url") or res.get("excluded_host") or "")
            await self._event("orchestrator", "steer", f"blocked browser request to excluded host: {target[:200]}")
            return res
        exclusions = await self._current_exclusions()
        visited = [res.get("url"), *(hop.get("url") for hop in res.get("redirects") or [])]
        excluded = next((str(u) for u in visited if u and scope.is_excluded(str(u), exclusions)), None)
        if excluded is None:
            return res
        await self._browser.open("about:blank")
        await self._event("orchestrator", "steer", f"left an excluded page the browser was sent to: {excluded[:200]}")
        return {"ok": False, "error": f"the browser was sent to {excluded[:200]!r}, which is excluded "
                                      f"({', '.join(exclusions)}); the page was closed. Do not follow that path again"}

    async def _eval_page_block(self) -> dict[str, Any] | None:
        if getattr(self, "_browser", None) is None:
            return None
        self._browser.set_owner(await steer.get_browser_owner(self.session_id))
        loc = await self._browser.location()
        if not loc.get("ok"):
            return None
        return await self._eval_gate(str(loc.get("url") or ""))

    async def _eval_gate(self, url: str) -> dict[str, Any] | None:
        if getattr(self, "_engagement_mode", "full") == "read_only":
            return {"ok": False, "error": await self._engagement_refuse(
                "orchestrator", "browser_eval", "running scripts in the page")}
        if not page_origin(url):
            return {"ok": False, "error": f"browser_eval refused: the current page {url[:200]!r} is not an "
                                          "http(s) page; browser_open an in-scope URL first"}
        exclusions = await self._current_exclusions()
        if scope.is_excluded(url, exclusions):
            await self._event("orchestrator", "steer", f"blocked browser_eval on excluded page: {url[:200]}")
            return {"ok": False, "error": f"browser_eval refused: the current page {url[:200]!r} is excluded "
                                          f"({', '.join(exclusions)}); scripts do not run on excluded hosts"}
        if not scope.in_scope(url, self.scope, exclusions):
            await self._event("orchestrator", "steer", f"blocked browser_eval on out-of-scope page: {url[:200]}")
            return {"ok": False, "error": f"browser_eval refused: the current page {url[:200]!r} is outside the "
                                          f"session scope ({', '.join(self.scope)}); scripts only run on "
                                          "in-scope pages"}
        return None

    async def _mobile_block(self, args: dict[str, Any]) -> dict[str, Any] | None:
        sent = {"shell": str(args.get("command") or ""),
                "frida_run": str(args.get("script") or "")}.get(str(args.get("action", "")))
        if sent and (blocked := await self._exclusion_block(sent)):
            return {"ok": False, **blocked}
        return None

    async def _mobile(self, args: dict[str, Any]) -> dict[str, Any]:
        if getattr(self.backend, "kind", "") not in ("device-host", "local-device-host"):
            return {"ok": False, "error": "no Android device is available for this session; this is a "
                    "static-only mobile review (run on a Linux host that can run redroid, or attach a "
                    "device host, to enable dynamic checks)"}
        await self._hint_panel("device", "the agent is driving the Android device")
        action = str(args.get("action", ""))
        pkg = str(args.get("package") or "")
        command = str(args.get("command") or "")
        timeout = max(1, min(int(args.get("timeout") or 30), 300))
        if (blocked := await self._mobile_block(args)):
            return blocked

        async def run(cmd: str) -> tuple[int, str]:
            res = await self.backend.run(cmd)
            return res.exit_code, res.output

        if action == "install":
            code, out = await run(
                f"{mobkit.pick_apk('/root/assessment')}; "
                f"{mobkit.connect()}; adb -s {mobkit.DEVICE_SERIAL} install -r -g \"$apk\" 2>&1")
            return {"ok": code == 0, "output": out[-2000:]}
        if action in ("packages", "launch", "shell", "input", "frida_ps"):
            builders = {
                "packages": lambda: mobkit.packages(True),
                "launch": lambda: mobkit.launch(pkg),
                "shell": lambda: mobkit.device_shell(command),
                "frida_ps": mobkit.frida_ps,
            }
            if action == "input":
                parts = command.split(" ", 1)
                cmd = mobkit.input_action(parts[0], parts[1] if len(parts) > 1 else "")
            else:
                cmd = builders[action]()
            code, out = await run(f"{mobkit.connect()}; {cmd} 2>&1")
            return {"ok": code == 0, "output": out[-3000:]}
        if action == "screencap":
            code, out = await run(f"{mobkit.connect()}; {mobkit.screencap_b64()}")
            if code != 0:
                detail = out.strip()[-500:] or f"adb exited {code}"
                return {"ok": False, "error": f"screencap failed: {detail}"}
            b64 = out.strip().splitlines()[-1] if out.strip() else ""
            try:
                data = base64.b64decode(b64, validate=True)
            except Exception as exc:
                return {"ok": False, "error": f"screencap failed: {exc}"[:200]}
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                return {"ok": False, "error": "screencap failed: device did not return PNG image data"}
            try:
                key = f"mobile/{self.run_id}/{ids.new_id('shot')}.png"
                await storage.put(settings.bucket_loot, key, data, "image/png")
                await self._record_loot({"kind": "file", "label": "device screenshot",
                                         "value": key, "source": "mobile"})
            except Exception as exc:
                return {"ok": False, "error": f"screencap ok but store failed: {exc}"[:200]}
            return {"ok": True, "captured": True, "artifact": key}
        if action == "pull":
            code, out = await run(f"{mobkit.connect()}; {mobkit.pull_b64(command)}")
            if code != 0:
                detail = out.strip()[-500:] or f"adb exited {code}"
                return {"ok": False, "error": f"pull failed: {detail}"}
            b64 = out.strip().splitlines()[-1] if out.strip() else ""
            try:
                data = base64.b64decode(b64, validate=True)
            except Exception as exc:
                return {"ok": False, "error": f"pull failed: {exc}"[:200]}
            if not data:
                return {"ok": False, "error": "pull failed: no data returned for the file"}
            try:
                key = f"mobile/{self.run_id}/{ids.new_id('pull')}"
                await storage.put(settings.bucket_loot, key, data, "application/octet-stream")
                await self._record_loot({"kind": "file", "label": f"device file {command}",
                                         "value": key, "source": "mobile"})
            except Exception as exc:
                return {"ok": False, "error": f"pull failed: {exc}"[:200]}
            return {"ok": True, "artifact": key, "bytes": len(data)}
        if action == "frida_setup":
            _, ver = await run("frida --version")
            _, abi = await run(f"{mobkit.connect()}; {mobkit.adb('shell getprop ro.product.cpu.abi')}")
            version = ver.strip().splitlines()[-1].strip() if ver.strip() else ""
            abi_v = abi.strip().splitlines()[-1].strip() if abi.strip() else ""
            if not version or not abi_v:
                return {"ok": False, "error": "could not detect frida version or device abi"}
            code, out = await run(mobkit.frida_setup_script(version, abi_v))
            return {"ok": "started" in out, "output": out[-1500:]}
        if action == "frida_run":
            script = str(args.get("script") or "")
            if not pkg or not script:
                return {"ok": False, "error": "frida_run needs both package and script"}
            path = f"/tmp/hook_{ids.new_id('fr')}.js"
            await self.backend.stage_file(path, script.encode())
            code, out = await run(f"{mobkit.connect()}; {mobkit.frida_run_script(pkg, path, timeout)} 2>&1")
            return {"ok": code == 0, "timed_out": code == 124, "output": out[-3000:]}
        if action == "ssl_unpin":
            if not pkg:
                return {"ok": False, "error": "ssl_unpin needs a package"}
            code, out = await run(
                f"{mobkit.connect()}; {mobkit.objection_startup(pkg, mobkit.SSL_UNPIN_STARTUP, timeout)} 2>&1")
            return {"ok": mobkit.objection_exit_ok(code), "timed_out": code == 124, "output": out[-3000:]}
        return {"ok": False, "error": f"unknown mobile action: {action}"}

    async def _watch_browser_control(self) -> None:
        """Flip the browser's control owner when the operator takes or releases it.
        Loads the persisted owner first so a take-control that landed before this
        subscription is not lost, then follows live updates on the channel."""
        if self._browser is not None:
            self._browser.set_owner(await steer.get_browser_owner(self.session_id))
        try:
            async for payload in self.bus.subscribe(browser_channel(self.session_id)):
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if self._browser is not None and "owner" in data:
                    self._browser.set_owner(data["owner"])
                if "exclusions" in data and isinstance(data["exclusions"], list):
                    self.exclusions = list(data["exclusions"])
                    sync_exclusions = getattr(self._browser, "sync_exclusions", None)
                    if sync_exclusions is not None:
                        try:
                            await sync_exclusions(self.exclusions)
                        except Exception:
                            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._event("orchestrator", "steer", f"browser control watch ended: {exc}")
