from sqlalchemy import Boolean, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from . import Base


class Plugin(Base):
    """An imported bundle of skills, off until the operator turns it on."""

    __tablename__ = "plugins"
    __table_args__ = (UniqueConstraint("name", name="uq_plugins_name"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    version: Mapped[str] = mapped_column(String, default="", server_default="")
    source: Mapped[str] = mapped_column(String)
    entry: Mapped[str] = mapped_column(String, default="", server_default="")
    commit: Mapped[str] = mapped_column(String)
    author: Mapped[str] = mapped_column(String, default="", server_default="")
    license: Mapped[str] = mapped_column(String, default="", server_default="")
    homepage: Mapped[str] = mapped_column(String, default="", server_default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    known_skills: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    installed_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)
