from sqlalchemy import CheckConstraint, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from . import Base


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("proxy_id IS NULL OR vpn_profile_id IS NULL", name="ck_sessions_proxy_or_vpn"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    client: Mapped[str] = mapped_column(String, default="")
    # "network" (web/host pentest) or "code" (source-code security scan).
    kind: Mapped[str] = mapped_column(String, default="network")
    # For a code scan: a public git repo URL or a local folder path to review.
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope: Mapped[list] = mapped_column(JSONB, default=list)
    targets: Mapped[list] = mapped_column(JSONB, default=list)
    exclusions: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    status: Mapped[str] = mapped_column(String, default="active")
    roe: Mapped[str | None] = mapped_column(Text, nullable=True)
    brief: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    # Where runs execute (a saved Server) and how they egress (a saved Proxy).
    # Null server_id => local execution; null proxy_id => direct (no proxy).
    server_id: Mapped[str | None] = mapped_column(String, nullable=True)
    proxy_id: Mapped[str | None] = mapped_column(String, nullable=True)
    vpn_profile_id: Mapped[str | None] = mapped_column(String, nullable=True)
    vpn_state: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Default model/provider for runs created in this session.
    provider: Mapped[str | None] = mapped_column(String, nullable=True)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    noise_profile: Mapped[str] = mapped_column(String, default="balanced")
    interception_mode: Mapped[str] = mapped_column(String, default="autonomous", nullable=True)
    created_at: Mapped[str] = mapped_column(String)
