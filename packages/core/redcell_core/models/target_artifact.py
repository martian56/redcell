from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from . import Base


class TargetArtifact(Base):
    __tablename__ = "target_artifacts"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    kind: Mapped[str] = mapped_column(String, default="file")
    host: Mapped[str] = mapped_column(String, default="")
    location: Mapped[str] = mapped_column(String, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    cleanup: Mapped[str | None] = mapped_column(Text, nullable=True)
    check_url: Mapped[str | None] = mapped_column(String, nullable=True)
    source: Mapped[str] = mapped_column(String, default="agent")
    status: Mapped[str] = mapped_column(String, default="present")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    removed_at: Mapped[str | None] = mapped_column(String, nullable=True)
