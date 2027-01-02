from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


from .agent import Agent, AgentEdge  # noqa: E402
from .chat import ChatMessage, QueuedMessage  # noqa: E402
from .compaction import ContextCompaction  # noqa: E402
from .coverage import CoverageEntry  # noqa: E402
from .decision import Decision  # noqa: E402
from .event import Event  # noqa: E402
from .file import File  # noqa: E402
from .finding import Finding  # noqa: E402
from .finding_history import FindingHistory  # noqa: E402
from .host import Host  # noqa: E402
from .intel import IntelEntity, IntelRelation  # noqa: E402
from .interception import InterceptionEvent, InterceptionRule  # noqa: E402
from .listener import Listener  # noqa: E402
from .loot import Loot  # noqa: E402
from .memory import EngagementMemory, KnowledgeEntry  # noqa: E402
from .notification import Notification  # noqa: E402
from .plugin import Plugin  # noqa: E402
from .provider import Provider  # noqa: E402
from .provider_credential import ProviderCredential  # noqa: E402
from .proxy import Proxy  # noqa: E402
from .proxy_entry import ProxyEntry  # noqa: E402
from .report import Report  # noqa: E402
from .run import Run  # noqa: E402
from .secret import Secret  # noqa: E402
from .server import Server  # noqa: E402
from .session import Session  # noqa: E402
from .session_server import SessionServer  # noqa: E402
from .settings import AppSettings  # noqa: E402
from .shell import Shell  # noqa: E402
from .skill import SkillRecord  # noqa: E402
from .system_update import SystemUpdate  # noqa: E402
from .target_artifact import TargetArtifact  # noqa: E402
from .user import User  # noqa: E402
from .vpn_profile import VpnProfile  # noqa: E402

__all__ = [
    "Base", "User", "Provider", "AppSettings", "Session", "Run", "Agent",
    "AgentEdge", "Finding", "FindingHistory", "Shell", "Listener", "ProxyEntry", "Host", "Loot",
    "ChatMessage", "QueuedMessage", "CoverageEntry", "Event", "Server", "Proxy", "File", "Report",
    "ProviderCredential", "Notification", "Secret", "SessionServer", "IntelEntity",
    "IntelRelation", "InterceptionRule", "InterceptionEvent",
    "EngagementMemory", "KnowledgeEntry", "Decision", "SkillRecord", "VpnProfile", "TargetArtifact",
    "SystemUpdate", "Plugin", "ContextCompaction",
]
