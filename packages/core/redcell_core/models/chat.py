from sqlalchemy import String, Text, false
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from . import Base


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    role: Mapped[str] = mapped_column(String)
    text: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    attachments: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    priority: Mapped[bool] = mapped_column(default=False)
    playbooks: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    card: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ts: Mapped[str] = mapped_column(String)


class QueuedMessage(Base):
    __tablename__ = "queued_messages"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    attachments: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    priority: Mapped[bool] = mapped_column(default=False)
    playbooks: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    ts: Mapped[str] = mapped_column(String)
    delivered: Mapped[bool] = mapped_column(default=False, server_default=false())
