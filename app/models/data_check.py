"""Hlášení kontroly dat označená jako „není chyba“ - příště se už nezobrazí (platí pro vozidlo)."""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import relationship

from .base import Base


class DataCheckDismissal(Base):
    __tablename__ = "data_check_dismissals"
    __table_args__ = (UniqueConstraint("vehicle_id", "issue_key", name="uq_data_check_dismissal"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False)
    # druh hlášení | odkaz na záznam | datum - změnou záznamu (datum) se hlášení může objevit znovu
    issue_key = Column(String(255), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)  # kdo skryl
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    user = relationship("User")
