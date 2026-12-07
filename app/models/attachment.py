"""Přílohy (fotky a PDF) k vozidlům, záznamům a pneumatikám - soubory jsou na disku serveru mimo web."""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import relationship

from .base import Base

# Druh nadřazeného objektu -> (popis, adresa detailu)
ATTACHMENT_PARENTS = {
    "vehicle": ("Vozidlo", "/vehicles/{id}?tab=detail"),
    "fuel": ("Tankování", "/fuel-records/{id}"),
    "service": ("Servis", "/services/{id}"),
    "expense": ("Výdaj", "/expenses/{id}"),
    "note": ("Poznámka", "/notes/{id}"),
    "rental": ("Půjčení", "/rentals/{id}"),
    "tire_swap": ("Přezutí", "/tire-swaps/{id}"),
    "tire_check": ("Kontrola dezénu", "/tire-checks/{id}"),
    "tire_defect": ("Poškození pneumatiky", "/tire-defects/{id}"),
    "tire": ("Pneumatika", "/tires/{id}"),
}


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_parent", "parent_type", "parent_id"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    parent_type = Column(String(20), nullable=False)
    parent_id = Column(Integer, nullable=False)
    # Vozidlo (přístup podle sdílení vozidla) nebo vlastník (pneumatiky) - podle toho se ověřuje přístup
    vehicle_id = Column(Integer, ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    uploaded_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    filename = Column(String(200), nullable=False)       # původní název souboru
    description = Column(String(200), nullable=True)
    stored_name = Column(String(80), nullable=False, unique=True)  # náhodný název na disku
    content_type = Column(String(50), nullable=False)
    size = Column(Integer, nullable=False)
    has_thumb = Column(Boolean, nullable=False, default=False, server_default="0")
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    vehicle = relationship("Vehicle")
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id])

    @property
    def is_image(self):
        return self.content_type.startswith("image/")

    @property
    def is_pdf(self):
        return self.content_type == "application/pdf"

    @property
    def parent_label(self):
        return ATTACHMENT_PARENTS.get(self.parent_type, ("Záznam", ""))[0]

    @property
    def parent_url(self):
        return ATTACHMENT_PARENTS.get(self.parent_type, ("", ""))[1].format(id=self.parent_id) or None

    @property
    def size_text(self):
        if self.size >= 1024 * 1024:
            return f"{self.size / 1024 / 1024:.1f} MB".replace(".", ",")
        return f"{max(round(self.size / 1024), 1)} kB"
