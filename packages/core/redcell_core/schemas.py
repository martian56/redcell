"""API I/O models. Serialized camelCase to match the frontend ApiClient
contract (packages/api-client/src/types.ts). `from_attributes=True` lets these
validate straight from SQLAlchemy ORM rows."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from . import cvss as cvss_utils


class Camel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


# ---- auth ----
class User(Camel):
    id: str
    username: str
    role: str = "admin"


class LoginInput(Camel):
    username: str
    password: str


class FirstRun(Camel):
    needs_setup: bool = False
    admin_password_hint: str | None = None


# ---- sessions / runs / agents ----
class IntelEntity(Camel):
    id: str
    type: str
    value: str
    label: str = ""
    source: str = ""
    meta: dict = {}
    created_at: str


class IntelRelation(Camel):
    from_id: str
    to_id: str
    label: str = "related"


class IntelGraph(Camel):
    entities: list[IntelEntity] = []
    relations: list[IntelRelation] = []


class SessionServer(Camel):
    server_id: str
    role: str = "execution"


class AttachServerInput(Camel):
    server_id: str
    role: str = "execution"


class VpnState(Camel):
    status: str = "disconnected"
    profile_id: str | None = None
    kind: str | None = None
    interface: str | None = None
    tunnel_ip: str | None = None
    routes: list[str] = []
    error: str | None = None
    run_id: str | None = None
    kept: bool = False
    updated_at: str | None = None


class Session(Camel):
    id: str
    name: str
    client: str
    kind: str = "network"
    source: str | None = None
    scope: list[str] = []
    targets: list[str] = []
    exclusions: list[str] = []
    status: str = "active"
    roe: str | None = None
    brief: str | None = None
    created_at: str
    active_run_id: str | None = None
    server_id: str | None = None
    proxy_id: str | None = None
    vpn_profile_id: str | None = None
    vpn_state: VpnState | None = None
    provider: str | None = None
    model: str | None = None
    noise_profile: str = "balanced"
    interception_mode: str = "autonomous"
    last_active_at: str | None = None
    findings_count: int = 0
    severity_counts: dict[str, int] = {}
    servers: list[SessionServer] = []
    run_status: str | None = None
    waiting_run_id: str | None = None
    waiting_for_operator: OperatorWait | None = None


class UpdateSessionInput(Camel):
    name: str | None = None
    client: str | None = None
    kind: str | None = None
    source: str | None = None
    scope: list[str] | None = None
    targets: list[str] | None = None
    exclusions: list[str] | None = None
    roe: str | None = None
    brief: str | None = None
    status: str | None = None
    noise_profile: str | None = None
    interception_mode: str | None = None
    server_id: str | None = None
    proxy_id: str | None = None
    vpn_profile_id: str | None = None
    provider: str | None = None
    model: str | None = None
    servers: list[AttachServerInput] | None = None


class CreateSessionInput(Camel):
    name: str
    client: str
    kind: str = "network"
    source: str | None = None
    scope: list[str] = []
    targets: list[str] = []
    exclusions: list[str] = []
    roe: str | None = None
    brief: str | None = None
    server_id: str | None = None
    proxy_id: str | None = None
    vpn_profile_id: str | None = None
    provider: str | None = None
    model: str | None = None
    interception_mode: str = "autonomous"
    noise_profile: str = "balanced"
    servers: list[AttachServerInput] = []


class PlanTask(Camel):
    id: str
    title: str
    status: Literal["pending", "in_progress", "done", "dropped"] = "pending"
    note: str = ""


class OperatorWait(Camel):
    kind: Literal["question", "approval"] = "question"
    message_id: str | None = None
    asked_at: str | None = None
    question: str = ""
    event_id: str | None = None
    tool_name: str | None = None
    pending_count: int = 0


class Run(Camel):
    id: str
    session_id: str
    name: str
    kind: str = "engagement"
    instruction: str | None = None
    status: str
    phase: str
    started_at: str
    elapsed_sec: int = 0
    active_since: str | None = None
    tokens: int = 0
    cost_usd: float = 0.0
    model: str
    provider: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    budget_tokens: int | None = None
    failure_reason: str | None = None
    plan: list[PlanTask] = []
    finding_count: int = 0
    message_count: int = 0
    waiting_for_operator: OperatorWait | None = None

    @field_validator("plan", mode="before")
    @classmethod
    def _plan_or_empty(cls, v):
        return v or []


class StartSessionOutput(Camel):
    session: Session
    run: Run


class RecentRun(Run):
    session_name: str
    last_activity_at: str


class SetActiveRunInput(Camel):
    run_id: str


class CreateRunInput(Camel):
    name: str | None = None
    model: str | None = None
    provider: str | None = None
    instruction: str | None = None


class Agent(Camel):
    id: str
    run_id: str
    name: str
    role: str
    status: str
    parent_id: str | None = None
    action: str = ""
    calls: int = 0
    objective_id: str | None = None
    objective: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    outcome: str | None = None
    findings_count: int | None = None
    model: str | None = None
    context_tokens: int | None = None
    context_window: int | None = None
    context_estimated: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    compactions: int = 0

    @field_validator("context_estimated", "input_tokens", "output_tokens", "cost_usd", "compactions", mode="before")
    @classmethod
    def _missing_as_zero(cls, v: object) -> object:
        return 0 if v is None else v


class AgentEdge(Camel):
    from_: str = Field(alias="from")
    to: str


class AgentGraph(Camel):
    nodes: list[Agent] = []
    edges: list[AgentEdge] = []


class ContextCompaction(Camel):
    id: str
    run_id: str
    agent_id: str | None = None
    agent: str
    trigger: str
    method: str
    focus: str | None = None
    model: str | None = None
    tokens_before: int = 0
    tokens_after: int = 0
    window: int | None = None
    messages_dropped: int = 0
    summary: str = ""
    facts: str = ""
    note: str | None = None
    cost_usd: float = 0.0
    ts: str


class RunContext(Camel):
    """How the run's main agent uses its context, and when it is compacted next."""
    run_id: str
    agent: Agent | None = None
    auto_compact: bool = True
    compact_at_tokens: int | None = None
    pending: bool = False


class CompactInput(Camel):
    focus: str | None = Field(default=None, max_length=1000)


class CompactOutput(Camel):
    status: str


# ---- findings ----
FindingSeverity = Literal["critical", "high", "medium", "low", "info"]
FindingStatus = Literal["candidate", "verified", "dismissed", "inconclusive", "fixed", "accepted_risk"]


class Finding(Camel):
    id: str
    session_id: str
    run_id: str | None = None
    title: str
    severity: str
    cvss: float = 0.0
    cvss_vector: str | None = None
    cwe: str | None = None
    references: list[str] = []
    location: str = ""
    status: str = "candidate"
    description: str | None = None
    evidence_request: str | None = None
    evidence_response: str | None = None
    remediation: str | None = None
    verification_method: str | None = None
    retest_status: str | None = None
    retest_at: str | None = None
    retest_evidence: str | None = None
    decision_id: str | None = None
    created_by: str | None = None
    updated_at: str | None = None
    created_at: str


class CreateFindingInput(Camel):
    title: str
    severity: FindingSeverity
    cvss: float | None = None
    cvss_vector: str | None = None
    cwe: str | None = None
    references: list[str] = []
    location: str = ""
    description: str | None = None
    remediation: str | None = None
    status: FindingStatus = "candidate"

    @field_validator("title")
    @classmethod
    def _validate_title(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("title must not be empty")
        return stripped

    @field_validator("severity", mode="before")
    @classmethod
    def _validate_severity(cls, v: Any) -> str:
        return cvss_utils.validate_severity(v)

    @field_validator("cvss", mode="before")
    @classmethod
    def _validate_cvss(cls, v: Any) -> float | None:
        if v is None:
            return None
        return cvss_utils.validate_cvss(v)

    @field_validator("cvss_vector", mode="before")
    @classmethod
    def _validate_vector(cls, v: Any) -> str | None:
        return cvss_utils.normalize_vector(v)


class UpdateFindingInput(Camel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    severity: FindingSeverity | None = None
    cvss: float | None = None
    cvss_vector: str | None = None
    cwe: str | None = None
    references: list[str] | None = None
    location: str | None = None
    description: str | None = None
    remediation: str | None = None

    @field_validator("title", mode="before")
    @classmethod
    def _validate_title(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("title must not be empty")
        return v.strip()

    @field_validator("severity", mode="before")
    @classmethod
    def _validate_severity(cls, v: Any) -> str:
        return cvss_utils.validate_severity(v)

    @field_validator("cvss", mode="before")
    @classmethod
    def _validate_cvss(cls, v: Any) -> float:
        return cvss_utils.validate_cvss(v)

    @field_validator("cvss_vector", mode="before")
    @classmethod
    def _validate_vector(cls, v: Any) -> str | None:
        return cvss_utils.normalize_vector(v)

    @field_validator("location", mode="before")
    @classmethod
    def _validate_location(cls, v: Any) -> str:
        if not isinstance(v, str):
            raise ValueError("location must be a string")
        return v.strip()


class FindingHistoryEntry(Camel):
    id: str
    finding_id: str
    session_id: str
    action: str
    actor: str
    changes: dict[str, dict[str, Any]] = {}
    created_at: str


class SetFindingStatusInput(Camel):
    status: str


class MergeFindingsInput(Camel):
    duplicate_ids: list[str] = []


class RetestInput(Camel):
    finding_id: str


# ---- shells ----
class Shell(Camel):
    id: str
    session_id: str
    kind: str
    label: str
    status: str
    host: str | None = None
    remote_addr: str | None = None
    pty: bool = False
    buffer: str = ""
    buffer_end: int | None = None
    buffer_stream: str | None = None


class OpenShellInput(Camel):
    kind: str
    label: str | None = None


class ShellWriteInput(Camel):
    data: str


# ---- listeners / proxy history / hosts / loot ----
class Listener(Camel):
    id: str
    session_id: str
    kind: str
    bind: str
    status: str
    sessions: int = 0


class ProxyEntry(Camel):
    id: str
    method: str
    url: str
    status: int
    length: str
    ts: str
    request_headers: str | None = None
    request_body: str | None = None
    response_headers: str | None = None
    response_body: str | None = None
    content_type: str | None = None
    finding_id: str | None = None


class EvidenceEntry(Camel):
    id: str
    method: str
    url: str
    status: int
    content_type: str | None = None
    request_headers: str | None = None
    request_body: str | None = None
    response_headers: str | None = None
    response_body: str | None = None
    finding_id: str | None = None
    finding_title: str | None = None
    ts: str


class BindEvidenceInput(Camel):
    entry_ids: list[str] = []


class HostPort(Camel):
    port: int
    service: str
    version: str | None = None


class Host(Camel):
    id: str
    session_id: str
    host: str
    ip: str | None = None
    ports: list[HostPort] = []
    tech: list[str] = []
    source: str = ""


class LootItem(Camel):
    id: str
    session_id: str
    kind: str
    label: str
    value: str
    source: str = ""
    ts: str


# ---- events / chat ----
class EventMsg(Camel):
    id: str
    ts: str
    run_id: str
    source: str
    agent_id: str | None = None
    type: str
    text: str


class Decision(Camel):
    id: str
    run_id: str
    session_id: str
    parent_id: str | None = None
    agent: str
    agent_id: str | None = None
    intent: str = ""
    tool: str
    args: str = ""
    result_summary: str = ""
    outcome: str = "pending"
    rationale: str = ""
    tokens: int = 0
    ts: str


AttachmentKind = Literal["image", "file", "audio", "video"]


class ChatAttachment(Camel):
    file_id: str
    filename: str
    content_type: str = "application/octet-stream"
    size: int = 0
    kind: AttachmentKind | None = None
    inline: bool = False
    voice: bool = False
    duration_ms: int | None = None
    transcript: str | None = None
    transcribed_by: str | None = None
    derived_text: str | None = None
    derived_by: str | None = None
    unreadable: str | None = None


class TranscribeInput(Camel):
    file_id: str


class Transcription(Camel):
    text: str
    model: str
    cost_usd: float = 0.0


class ChatMessage(Camel):
    id: str
    run_id: str
    role: str
    text: str
    options: list[str] | None = None
    attachments: list[ChatAttachment] | None = None
    priority: bool = False
    playbooks: list[str] | None = None
    card: dict | None = None
    ts: str
    queued: bool = False


class ChatSendInput(Camel):
    text: str = ""
    attachments: list[ChatAttachment] | None = None
    priority: bool = False
    playbooks: list[str] | None = Field(default=None, max_length=8)


class StopReplyInput(Camel):
    message_id: str | None = None


class ReplyInProgress(Camel):
    message_id: str | None = None


class CreateDraftSessionInput(Camel):
    text: str = Field(default="", max_length=20000)
    attachments: list[ChatAttachment] | None = None



class BrowserControlInput(Camel):
    owner: Literal["operator", "agent"]  # "operator" to take control, "agent" to release
    claim: str | None = Field(default=None, min_length=1, max_length=64)
    if_held: bool = False


# ---- settings / providers ----
class LlmFallback(Camel):
    provider: str
    model: str


class AvailableModel(Camel):
    provider: str
    provider_label: str
    model: str
    input_price: float | None = None
    output_price: float | None = None
    price_note: str | None = None
    context: int | None = None
    max_output: int | None = None
    input: list[str] | None = None
    output: list[str] | None = None


class HelperModelRef(Camel):
    provider: str = ""
    model: str = ""
    main: bool = False


HelperTask = Literal["see_image", "read_file", "hear_audio", "watch_video", "speak", "draw"]


class EmbeddingChoice(Camel):
    mode: Literal["automatic", "local", "provider"] = "automatic"
    provider: str = ""
    model: str = ""

    @property
    def uses_provider(self) -> bool:
        return self.mode == "provider" and bool(self.provider and self.model)


class LlmSettings(Camel):
    provider: str = "moonshot"
    model: str = "kimi-k3"
    api_key: str = ""
    api_base: str | None = ""
    reasoning_effort: str = "high"
    fallbacks: list[LlmFallback] = []
    rotation: Literal["off", "executors"] = "off"
    helpers: dict[HelperTask, HelperModelRef] = {}
    embedding: EmbeddingChoice = EmbeddingChoice()


class HelperStatus(Camel):
    task: HelperTask
    label: str
    configured: HelperModelRef | None = None
    effective: HelperModelRef | None = None
    native: bool = False
    available: bool = False
    main_unknown: bool = False
    reason: str = ""
    enable_with: list[str] = []
    options: list[AvailableModel] = []


class EmbeddingOption(AvailableModel):
    dimension: int | None = None


class EmbeddingStatus(Camel):
    """The embedding choice, the model that embeds now, and what else the operator could pick."""
    configured: EmbeddingChoice
    effective: EmbeddingOption
    local: EmbeddingOption
    available: bool
    reason: str = ""
    options: list[EmbeddingOption] = []


DEFAULT_KALI_IMAGE = "ghcr.io/martian56/redcell-kali:latest"
DEFAULT_MOBILE_IMAGE = "ghcr.io/martian56/redcell-mobile:latest"


class ExecutionSettings(Camel):
    backend: str = "local-docker"
    docker_image: str = DEFAULT_KALI_IMAGE
    mobile_docker_image: str = DEFAULT_MOBILE_IMAGE
    redroid_image: str = "redroid/redroid:13.0.0_64only-latest"
    redroid_screen: str = "720x1280"
    ssh_host: str | None = ""
    ssh_user: str | None = "root"
    learn_from_runs: bool = True
    auto_compact: bool = True
    compact_at_percent: int = Field(default=80, ge=40, le=95)
    agent_token_cap: int = Field(default=0, ge=0)


class ScopeSettings(Camel):
    allow_private_targets: bool = False
    requests_per_second: int = 10


class ProxySettings(Camel):
    enabled: bool = False
    url: str | None = ""
    rotation: str = "off"


class ReportSettings(Camel):
    company_name: str = "REDCELL"
    classification: str = "CONFIDENTIAL"
    contact: str | None = ""
    # Optional logo as a data URL (data:image/png;base64,...) shown on the cover.
    logo_data_url: str | None = None


class NotificationSettings(Camel):
    run_finished: bool = True
    run_failed: bool = True
    critical_findings: bool = True
    report_ready: bool = True
    infra: bool = False
    operator_questions: bool = True
    updates: bool = True


class Settings(Camel):
    llm: LlmSettings = LlmSettings()
    execution: ExecutionSettings = ExecutionSettings()
    scope: ScopeSettings = ScopeSettings()
    proxy: ProxySettings = ProxySettings()
    report: ReportSettings = ReportSettings()
    notifications: NotificationSettings = NotificationSettings()


class Notification(Camel):
    id: str
    kind: str
    title: str
    body: str = ""
    link: str | None = None
    read: bool = False
    created_at: str


class NotificationFeed(Camel):
    items: list[Notification] = []
    unread: int = 0


class ProviderCatalogEntry(Camel):
    id: str
    label: str
    models: list[str] = []
    needs_key: bool = True


# ---- servers / proxies (dashboard entities) ----
class Server(Camel):
    id: str
    name: str
    host: str
    username: str | None = None
    ip: str | None = None
    region: str | None = None
    status: str = "unchecked"
    cpu: int | None = None
    ram_gb: int | None = None
    running_sessions: int = 0
    os: str | None = None
    latency_ms: int | None = None
    last_check: str | None = None
    last_error: str | None = None
    vpn_ready: bool | None = None
    created_at: str


class CreateServerInput(Camel):
    name: str
    host: str
    region: str | None = None
    username: str | None = None
    auth_method: str | None = None
    password: str | None = None
    private_key: str | None = None


class UpdateServerInput(Camel):
    name: str | None = None
    host: str | None = None
    region: str | None = None
    username: str | None = None
    auth_method: str | None = None
    password: str | None = None
    private_key: str | None = None


class ServerTestResult(Camel):
    ok: bool
    status: str
    latency_ms: int | None = None
    hostname: str | None = None
    os: str | None = None
    cpu: int | None = None
    ram_gb: int | None = None
    ip: str | None = None
    vpn_ready: bool | None = None
    output: str = ""
    error: str | None = None


class Proxy(Camel):
    id: str
    label: str
    url: str
    kind: str
    status: str = "unchecked"
    auth: str | None = None
    username: str | None = None
    latency_ms: int | None = None
    last_check: str | None = None
    last_error: str | None = None
    egress_ip: str | None = None


class CreateProxyInput(Camel):
    label: str
    url: str
    kind: str
    auth: str = "open"
    username: str | None = None
    password: str | None = None


class UpdateProxyInput(Camel):
    label: str | None = None
    url: str | None = None
    kind: str | None = None
    auth: str | None = None
    username: str | None = None
    password: str | None = None


class ProxyTestResult(Camel):
    ok: bool
    status: str
    latency_ms: int | None = None
    egress_ip: str | None = None
    output: str = ""
    error: str | None = None


class VpnSummary(Camel):
    remote_host: str | None = None
    remote_port: int | None = None
    protocol: str | None = None
    remotes: int | None = None
    peers: int | None = None
    inline: list[str] = []
    has_inline_certs: bool = False
    needs_credentials: bool = False
    redirect_gateway: bool = False
    full_tunnel: bool = False
    routes: list[str] = []
    addresses: list[str] = []
    allowed_ips: list[str] = []
    dns: list[str] = []
    has_preshared_key: bool = False
    keepalive: bool = False
    warnings: list[str] = []


class VpnConnectedSession(Camel):
    id: str
    name: str
    tunnel_ip: str | None = None
    routes: list[str] = []


class VpnProfile(Camel):
    id: str
    name: str
    kind: str
    username: str | None = None
    has_password: bool = False
    summary: VpnSummary = VpnSummary()
    status: str = "unchecked"
    last_check: str | None = None
    last_error: str | None = None
    tunnel_ip: str | None = None
    routes: list[str] = []
    sessions: int = 0
    connected_sessions: list[VpnConnectedSession] = []
    created_at: str

    @field_validator("routes", mode="before")
    @classmethod
    def _routes_or_empty(cls, v):
        return v or []

    @field_validator("summary", mode="before")
    @classmethod
    def _summary_or_empty(cls, v):
        return v or {}


class CreateVpnProfileInput(Camel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["openvpn", "wireguard"] | None = None
    config: str = Field(min_length=1)
    username: str | None = None
    password: str | None = None


class UpdateVpnProfileInput(Camel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: str | None = None
    username: str | None = None
    password: str | None = None


class VpnTestInput(Camel):
    server_id: str | None = None


class VpnTestResult(Camel):
    ok: bool
    status: str
    interface: str | None = None
    tunnel_ip: str | None = None
    routes: list[str] = []
    output: str = ""
    error: str | None = None


# ---- files / reports ----
class FileMeta(Camel):
    id: str
    session_id: str | None = None
    filename: str
    kind: str = "upload"
    content_type: str = "application/octet-stream"
    size: int = 0
    visibility: str = "private"
    source: str = ""
    finding_id: str | None = None
    created_at: str


class Report(Camel):
    id: str
    session_id: str
    title: str
    status: str = "draft"
    format: str = "pdf"
    file_id: str | None = None
    formats: list[str] = []
    artifacts: dict[str, str] = {}
    summary: str | None = None
    error: str | None = None
    created_at: str


ReportFormat = Literal["pdf", "json", "sarif"]


class CreateReportInput(Camel):
    title: str
    formats: list[ReportFormat] = ["pdf", "json", "sarif"]


# ---- provider keys / available models ----
class ProviderKeyStatus(Camel):
    provider_id: str
    has_key: bool = False
    unreadable: bool = False
    api_base: str | None = None


class ProviderKeyInput(Camel):
    provider_id: str
    api_key: str = ""
    api_base: str | None = None


class NgrokStatus(Camel):
    configured: bool = False


class NgrokTokenInput(Camel):
    token: str


class SetupStatus(Camel):
    has_ai_key: bool = False
    has_ngrok: bool = False
    dismissed: list[str] = []


class DismissActionInput(Camel):
    action: str


# ---- session planning ----
class SessionProposal(Camel):
    name: str | None = None
    client: str | None = None
    kind: str | None = None
    source: str | None = None
    scope: list[str] = []
    targets: list[str] = []
    roe: str | None = None
    brief: str | None = None



class CoverageEntry(Camel):
    id: str
    session_id: str
    host_id: str
    tool: str
    hits: int = 1
    last_tested: str


class CoverageHostEntry(Camel):
    host_id: str
    host: str
    ip: str | None = None
    tools: list[str] = []
    hits: int = 0
    last_tested: str | None = None
    tested: bool = False


class CoverageStats(Camel):
    total_hosts: int = 0
    tested_hosts: int = 0
    coverage_pct: float = 0.0
    total_hits: int = 0


class InterceptionRule(Camel):
    id: str
    session_id: str
    pattern: str
    pattern_type: str = "literal"
    tool_filter: str | None = None
    action: str = "pause"
    created_at: str


class InterceptionEvent(Camel):
    id: str
    run_id: str
    session_id: str
    agent_id: str | None = None
    tool_name: str
    arguments: dict = {}
    rule_id: str | None = None
    status: str = "pending"
    decided_by: str | None = None
    decided_at: str | None = None
    created_at: str


class CreateInterceptionRuleInput(Camel):
    pattern: str
    pattern_type: str = "literal"
    tool_filter: str | None = None
    action: str = "pause"

    @model_validator(mode="after")
    def _regex_compiles(self):
        if self.pattern_type == "regex":
            try:
                re.compile(self.pattern)
            except (re.error, OverflowError) as e:
                raise ValueError(f"invalid regex: {e}") from e
        return self


class DecideInterceptionEventInput(Camel):
    status: str
    approve_tool_for_run: bool = False


# ---- engagement memory / knowledge ----
class EngagementMemory(Camel):
    id: str
    session_id: str
    run_id: str
    summary: str
    category: str = "general"
    tags: list[str] = []
    created_at: str

    @field_validator("tags")
    @classmethod
    def _each_tag_once(cls, tags: list[str]) -> list[str]:
        return list(dict.fromkeys(tags))


class KnowledgeEntry(Camel):
    id: str
    content: str
    category: str = "technique"
    tags: list[str] = []
    source_sessions: list[str] = []
    confidence: float = 1.0
    source: str | None = None
    external_id: str | None = None
    license: str | None = None
    url: str | None = None
    created_at: str
    updated_at: str


class KnowledgeInput(Camel):
    @field_validator("content", check_fields=False)
    @classmethod
    def _validate_content(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("content must not be empty")
        return v


class CreateKnowledgeInput(KnowledgeInput):
    content: str
    category: str = "technique"
    tags: list[str] = []
    confidence: float = Field(default=1.0, ge=0, le=1)


class UpdateKnowledgeInput(KnowledgeInput):
    content: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class MemoryCount(Camel):
    total: int


class EmbeddingIndex(Camel):
    """How many knowledge entries and run summaries have a vector from the model in use."""
    model: str
    total: int = 0
    indexed: int = 0
    running: bool = False
    available: bool = True
    reason: str = ""


class MemorySearchInput(Camel):
    query: str
    limit: int = Field(default=5, ge=1, le=500)
    category: str | None = None


# ---- skills ----
class SkillSummary(Camel):
    name: str
    description: str
    kinds: list[str] = []
    keywords: list[str] = []
    source: str = "builtin"
    enabled: bool = True
    overrides_builtin: bool = False
    customized: bool = False
    plugin_id: str | None = None
    plugin_name: str | None = None
    plugin_enabled: bool = True


class SkillDetail(SkillSummary):
    tools: list[str] = []
    public_targets_only: bool = False
    body: str = ""


class SkillSaveInput(Camel):
    body: str


class SkillEnabledInput(Camel):
    enabled: bool


# ---- plugins ----
class PluginOut(Camel):
    id: str
    name: str
    description: str = ""
    version: str = ""
    source: str
    entry: str = ""
    commit: str
    author: str = ""
    license: str = ""
    homepage: str = ""
    enabled: bool = False
    updatable: bool = True
    skill_count: int = 0
    installed_at: str
    updated_at: str


class PluginSkillRow(Camel):
    name: str
    description: str = ""
    enabled: bool = True
    edited: bool = False


class PluginDetail(PluginOut):
    skills: list[PluginSkillRow] = []


class PluginEnabledInput(Camel):
    enabled: bool


class PluginSkillPreview(Camel):
    name: str
    path: str
    kind: str = "skill"
    description: str = ""
    size: int = 0
    valid: bool = True
    collides: bool = False
    reason: str | None = None
    extra_files: int = 0
    body: str = ""


class PluginEntry(Camel):
    name: str
    description: str = ""
    source: str = ""
    folder: str = ""
    note: str = ""


class PluginLeftOut(Camel):
    kind: str
    count: int


class PluginPreview(Camel):
    name: str
    description: str = ""
    version: str = ""
    author: str = ""
    license: str = ""
    homepage: str = ""
    source: str
    commit: str
    installed_id: str | None = None
    format: str = ""
    entry: str = ""
    entries: list[PluginEntry] = []
    left_out: list[PluginLeftOut] = []
    skills: list[PluginSkillPreview] = []


class PluginSkillNote(Camel):
    name: str
    reason: str


class PluginInstallResult(Camel):
    plugin: PluginDetail
    installed: list[str] = []
    skipped: list[PluginSkillNote] = []


class PluginUpdateInput(Camel):
    apply: bool = False
    commit: str | None = None
    skills: list[str] | None = None


class PluginSkillChange(Camel):
    name: str
    description: str = ""
    enabled: bool = True
    body: str = ""
    current_body: str = ""


class PluginUpdateResult(Camel):
    applied: bool = False
    current_commit: str
    commit: str
    version: str = ""
    added: list[PluginSkillPreview] = []
    available: list[PluginSkillPreview] = []
    changed: list[PluginSkillChange] = []
    removed: list[str] = []
    kept: list[PluginSkillNote] = []
    skipped: list[PluginSkillNote] = []
    plugin: PluginDetail
