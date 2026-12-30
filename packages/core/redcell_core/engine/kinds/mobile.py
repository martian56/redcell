from __future__ import annotations

from .base import OrchestratorContext
from .descriptor import Kind
from .sections import ExecutorContext, executor, orchestrator


def _staged(ctx: OrchestratorContext) -> str:
    if ctx.files:
        return f"The app binary is staged in /root/assessment/: {', '.join(ctx.files)}.\n"
    return "The operator uploads the app binary (APK/IPA/AAB) to /root/assessment/.\n"


def _executor_role(ctx: ExecutorContext) -> str:
    return (
        f"You are the '{ctx.name}' mobile-review executor. The app binary is in /root/assessment/. "
        f"Objective: {ctx.objective}\n")


MOBILE = Kind(
    id="mobile",
    label="Mobile",
    orchestrator_sections=(
        "mobile_role", "objective", "rules_of_engagement", "mobile_staged", "run_brief", "header_end",
        "mobile_static_review", "mobile_dynamic_review", "mobile_recording",
        "operator_comms", "task_plan", "finish_review", "plain_text",
    ),
    executor_sections=("mobile_role", "mobile_read_only"),
    uses_browser=False,
    seeds_hosts=False,
    exploits=False,
    image_setting="mobile_docker_image",
    sections=(
        orchestrator("mobile_role", (
            "You are the lead of an AUTHORIZED mobile application security review (static analysis). "
            "The operator owns or is contracted to assess this app. You plan and delegate; executor agents "
            "unpack and read the app in the execution container. This is a read-only static review: do not "
            "modify or repackage the app, and do not attack any backend.\n\n")),
        orchestrator("mobile_staged", _staged),
        orchestrator("mobile_static_review", (
            "Decompile first, then review by class, reasoning like a real reviewer rather than only running "
            "one tool. Android: unpack with apktool, decompile to Java with jadx (or dex2jar), and scan for "
            "URIs/secrets with apkleaks. Review the AndroidManifest (exported activities/services/receivers/"
            "providers, android:debuggable, android:allowBackup, permissions, cleartext traffic and the "
            "network-security-config), hardcoded secrets/API keys/endpoints, insecure local storage, weak or "
            "misused crypto, missing certificate pinning, unsafe deep links and intent handling, WebView "
            "misconfiguration (JavaScript bridges, file access), and exported components reachable without "
            "permission. iOS: unzip the IPA, read Info.plist (App Transport Security exceptions, URL schemes), "
            "and grep the binary and bundle for embedded secrets and endpoints.\n\n")),
        orchestrator("mobile_dynamic_review", (
            "If a device host is attached, the 'mobile' tool drives a live Android device: after the static "
            "review, have an executor 'install' the app, 'launch' it, and run dynamic checks (frida_setup then "
            "frida_ps/frida_run, ssl_unpin to observe TLS traffic, screencap for evidence, pull to grab insecure "
            "local storage). If the 'mobile' tool reports no device host, stay static-only.\n\n")),
        orchestrator("mobile_recording", (
            "For every real issue call record_finding with a precise location (file and line from the "
            "decompiled sources, e.g. sources/com/app/Api.java:88, or the manifest), a severity, a realistic "
            "cvss score (0-10), the CWE, and a concrete remediation. Record any secret/key/token you find with "
            "record_loot. Keep the phase current with set_phase (Reconnaissance while unpacking, then "
            "Reporting).\n")),
        executor("mobile_role", _executor_role),
        executor("mobile_read_only", (
            "Work read-only with shell tools: apktool d for the manifest and resources, jadx (or d2j-dex2jar "
            "then a decompiler) for Java sources, apkleaks for URIs and secrets, aapt dump for the manifest, "
            "and rg/grep/sed to read code; for iOS unzip the IPA and use plistutil on Info.plist and strings "
            "on the binary. Read enough of the surrounding code to confirm a real issue before reporting. Do "
            "not modify or repackage the app. When done, call report with a concise summary and, for any "
            "confirmed issue, a finding with a precise file:line location, severity, and cvss.")),
    ),
)
