from sqlalchemy import Column, Integer, String, Boolean, DateTime, func
from sqlalchemy.orm import relationship
from .base import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), nullable=False, unique=True)
    name = Column(String(100), nullable=False)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    # Osobní API klíč aplikace Timeline (dohledání pumpy podle polohy) - citlivý údaj,
    # nikdy se nezobrazuje celý ani neloguje
    timeline_api_key = Column(String(100), nullable=True)
    # Google Places API (výběr pumpy v okolí) - jen na serveru, citlivý údaj (nezobrazovat celý, nelogovat)
    google_places_api_key = Column(String(100), nullable=True)
    # Google Maps JavaScript API (mapa ve výběru pumpy) - posílá se do prohlížeče, má být omezený na doménu
    google_maps_key = Column(String(100), nullable=True)
    # Klíč, kterým se do evidence přihlašuje Timeline (/api/refuels) - ukládá se jen SHA-256
    api_key_hash = Column(String(64), nullable=True, unique=True, index=True)
    api_key_created_at = Column(DateTime, nullable=True)
    # Tajná adresa kalendáře (iCal) s termíny vozidel - kdo ji zná, vidí termíny; jde vygenerovat znovu
    calendar_token = Column(String(64), nullable=True, unique=True, index=True)
    # Pravidla bodového konta (prázdné = výchozí podle zákona, viz models.points)
    points_max = Column(Integer, nullable=True)
    points_deduct_months = Column(Integer, nullable=True)
    points_deduct_amount = Column(Integer, nullable=True)
    points_training = Column(Integer, nullable=True)

    # Vozidla, která uživatel vlastní
    vehicles = relationship("Vehicle", back_populates="owner")
    # Vozidla, která jsou s uživatelem sdílena
    shares = relationship("VehicleShare", back_populates="user", cascade="all, delete-orphan")

    @staticmethod
    def mask_key(key):
        return f"{key[:5]}…{key[-4:]}" if key else ""

    @property
    def timeline_key_masked(self):
        return self.mask_key(self.timeline_api_key)

    @property
    def google_places_key_masked(self):
        return self.mask_key(self.google_places_api_key)

    @property
    def google_maps_key_masked(self):
        return self.mask_key(self.google_maps_key)

    def __repr__(self):
        return f"User id={self.id} email={self.email}"
