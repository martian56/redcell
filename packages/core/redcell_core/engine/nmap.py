"""Build a safe nmap command and parse its XML output into structured hosts.
Pure and unit-testable; the runner runs the command in the container and records
the parsed hosts onto the attack surface."""

from __future__ import annotations

import ipaddress
import shlex
import xml.etree.ElementTree as ET
from typing import Any


def _is_ipv6(target: str) -> bool:
    try:
        return ipaddress.ip_network(target, strict=False).version == 6
    except ValueError:
        return False


def build_nmap_command(target: str, ports: str | None = None,
                       service_detection: bool = False, scripts: bool = False,
                       connect_scan: bool = False) -> str:
    """`nmap -oX -` (XML to stdout) with a curated, shell-quoted flag set. Every
    argument is quoted so a garbled or hostile target cannot inject shell.

    connect_scan forces a TCP connect scan (-sT), required when the scan is
    tunneled through a SOCKS proxy (proxychains), which cannot carry raw SYN
    packets."""
    parts = ["nmap", "-oX", "-", "-T4", "-Pn", "--max-retries", "2", "--host-timeout", "10m"]
    if _is_ipv6(target):
        parts.append("-6")
    if connect_scan:
        parts.append("-sT")
    if service_detection:
        parts.append("-sV")
    if scripts:
        parts.append("-sC")
    if ports:
        parts += ["-p", ports]
    parts.append(target)
    return " ".join(shlex.quote(p) for p in parts)


def _report(output: str) -> ET.Element | None:
    start = output.find("<?xml")
    if start < 0:
        start = output.find("<nmaprun")
    end = output.rfind("</nmaprun>")
    if start < 0 or end < start:
        return None
    try:
        return ET.fromstring(output[start:end + len("</nmaprun>")])
    except ET.ParseError:
        return None


def _is_down(host: ET.Element) -> bool:
    status = host.find("status")
    return status is not None and status.get("state") == "down"


def _is_assumed_up(host: ET.Element) -> bool:
    status = host.find("status")
    return status is not None and status.get("reason") == "user-set"


def _timed_out(host: ET.Element) -> bool:
    return host.get("timedout") == "true"


def scan_problem(output: str) -> str | None:
    """Why the output does not show a finished scan, or None when it does."""
    root = _report(output)
    if root is None:
        return "nmap wrote no readable report"
    total = root.find("./runstats/hosts")
    if total is not None and total.get("total") == "0":
        return "nmap scanned no host, so the target did not resolve or is not valid"
    up = [h for h in root.findall("host") if not _is_down(h)]
    if up and all(_timed_out(h) for h in up):
        return "nmap ran out of time on every host, so their open ports are incomplete or unknown"
    return None


MAX_SCRIPT_OUTPUT = 500


def _scripts(parent: ET.Element | None) -> list[dict[str, str]]:
    """The NSE scripts reported directly under a port or a hostscript element, with their output."""
    out: list[dict[str, str]] = []
    for script in parent.findall("script") if parent is not None else []:
        text = script.get("output", "").strip()
        if len(text) > MAX_SCRIPT_OUTPUT:
            text = f"{text[:MAX_SCRIPT_OUTPUT]}\n[shortened, {len(text) - MAX_SCRIPT_OUTPUT} more characters]"
        out.append({"id": script.get("id", ""), "output": text})
    return out


def _service_name(service: ET.Element) -> str:
    name = service.get("name", "")
    if service.get("tunnel") != "ssl":
        return name
    return "https" if name in ("http", "https") else f"ssl/{name}"


def parse_nmap_xml(xml: str) -> list[dict[str, Any]]:
    """Return up hosts with their open ports/services from nmap -oX output. Lines around the XML are ignored.

    With -Pn nmap marks every address as up for the reason "user-set". In a scan of several addresses, such a
    host counts only when it has an open port or ran out of time. A port or host has "scripts" only when NSE
    scripts reported something for it."""
    hosts: list[dict[str, Any]] = []
    root = _report(xml)
    if root is None:
        return hosts
    scanned = root.findall("host")
    for host in scanned:
        if _is_down(host):
            continue
        addr = ""
        for a in host.findall("address"):
            if a.get("addrtype") in ("ipv4", "ipv6"):
                addr = a.get("addr", "")
                break
        hostnames = [hn.get("name", "") for hn in host.findall("./hostnames/hostname") if hn.get("name")]
        ports: list[dict[str, Any]] = []
        for p in host.findall("./ports/port"):
            st = p.find("state")
            if st is None or st.get("state") not in ("open", "open|filtered"):
                continue
            svc = p.find("service")
            service = _service_name(svc) if svc is not None else ""
            product = svc.get("product", "") if svc is not None else ""
            version = svc.get("version", "") if svc is not None else ""
            ver = " ".join(x for x in (product, version) if x)
            port = {
                "port": int(p.get("portid", 0) or 0),
                "protocol": p.get("protocol", "tcp"),
                "service": service,
                "version": ver,
            }
            if scripts := _scripts(p):
                port["scripts"] = scripts
            ports.append(port)
        if len(scanned) > 1 and not ports and _is_assumed_up(host) and not _timed_out(host):
            continue
        if addr or hostnames or ports:
            found = {"ip": addr, "hostnames": hostnames, "ports": ports, "timed_out": _timed_out(host)}
            if scripts := _scripts(host.find("hostscript")):
                found["scripts"] = scripts
            hosts.append(found)
    return hosts
