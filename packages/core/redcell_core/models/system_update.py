from sqlalchemy import String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from . import Base


class SystemUpdate(Base):
    __tablename__ = "system_updates"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    from_version: Mapped[str] = mapped_column(String, default="")
    to_version: Mapped[str] = mapped_column(String, default="")
    started_by: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="running")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    steps: Mapped[list] = mapped_column(JSONB, default=list)
    started_at: Mapped[str] = mapped_column(String, index=True)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
