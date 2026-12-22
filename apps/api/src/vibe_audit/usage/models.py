from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric
from sqlalchemy.orm import Mapped, mapped_column

from vibe_audit.core.database import Base


class UsageDay(Base):
    """What a workspace used on one day (UTC). Kept apart from audits and projects, so deleting
    those does not give the quota back."""

    __tablename__ = "usage_days"
    __table_args__ = (CheckConstraint("audits >= 0 and model_usd >= 0", name="not_negative"),)

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    audits: Mapped[int] = mapped_column(default=0)
    model_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
