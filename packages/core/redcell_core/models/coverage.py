from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from . import Base


class CoverageEntry(Base):
    __tablename__ = "coverage"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    host_id: Mapped[str] = mapped_column(String, index=True)
    tool: Mapped[str] = mapped_column(String)
    hits: Mapped[int] = mapped_column(Integer, default=1)
    last_tested: Mapped[str] = mapped_column(String)
