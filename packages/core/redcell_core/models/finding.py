from sqlalchemy import Float, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from . import Base


class Finding(Base):
    __tablename__ = "findings"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str] = mapped_column(String)
    severity: Mapped[str] = mapped_column(String)
    cvss: Mapped[float] = mapped_column(Float, default=0.0)
    cwe: Mapped[str | None] = mapped_column(String, nullable=True)
    cvss_vector: Mapped[str | None] = mapped_column(String, nullable=True)
    references: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    location: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="candidate")
    evidence_request: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    remediation: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_method: Mapped[str | None] = mapped_column(String, nullable=True)
    retest_status: Mapped[str | None] = mapped_column(String, nullable=True)
    retest_at: Mapped[str | None] = mapped_column(String, nullable=True)
    retest_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_id: Mapped[str | None] = mapped_column(String, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
