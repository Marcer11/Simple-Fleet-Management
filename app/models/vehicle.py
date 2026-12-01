from datetime import date, datetime

from sqlalchemy import (
    Column, Integer, String, Boolean, Date, DateTime, Text, CHAR, DECIMAL, ForeignKey, UniqueConstraint, func
)
from sqlalchemy.orm import object_session, relationship
from .base import Base


# Úrovně přístupu k vozidlu (vyšší číslo = více práv)
ROLE_VIEWER = "viewer"
ROLE_EDITOR = "editor"
ROLE_OWNER = "owner"
ROLE_LEVELS = {ROLE_VIEWER: 1, ROLE_EDITOR: 2, ROLE_OWNER: 3}
SHARE_ROLES = {ROLE_VIEWER: "Jen náhled", ROLE_EDITOR: "Úpravy"}

# Druh vozidla - podle něj nákres a pozice pneumatik (motorka má jen přední a zadní kolo)
KIND_CAR = "car"
KIND_MOTO = "moto"
KIND_TRAILER = "trailer"  # přívěs: bez motoru, paliva a tachometru
VEHICLE_KINDS = {KIND_CAR: "Auto", KIND_MOTO: "Motorka", KIND_TRAILER: "Přívěs"}
TRAILER_TYPES = ["Nákladní", "Skříňový", "Karavan", "Na motorku", "Na auto", "Na loď", "Jiný"]
TRAILER_AXLES = {1: "Jedna náprava", 2: "Dvě nápravy (tandem)"}


class Vehicle(Base):
    __tablename__ = "vehicles"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    brand = Column(String(50), nullable=False)
    model = Column(String(50), nullable=False)
    kind = Column(String(10), nullable=False, default=KIND_CAR, server_default=KIND_CAR)
    production_year = Column(Integer, nullable=True)
    engine_volume = Column(Integer, nullable=True)          # objem motoru v cm³
    engine_power = Column(Integer, nullable=True)           # výkon v kW
    fuel = Column(String(15), nullable=True)                # druh paliva (Benzín, Nafta, LPG, CNG, Elektřina)
    alt_fuel = Column(String(15), nullable=True)            # alternativní palivo (např. LPG u benzínu)
    color = Column(String(30))
    color_hex = Column(CHAR(7), nullable=False, default="#FFFFFF")
    license_plate = Column(String(10), index=True)
    vin = Column(CHAR(17), nullable=True, index=True)
    note = Column(Text, nullable=True)
    purchase_date = Column(Date, nullable=True)
    sale_date = Column(Date, nullable=True)
    purchase_price = Column(DECIMAL(12, 2), nullable=True)  # Kč
    sale_price = Column(DECIMAL(12, 2), nullable=True)      # Kč
    purchase_odometer = Column(Integer, nullable=True)      # km při nákupu
    sale_odometer = Column(Integer, nullable=True)          # km při prodeji
    is_active = Column(Boolean, nullable=False, default=True)
    # Půjčené vozidlo (z půjčovny nebo od známých) - k němu se evidují jednotlivá půjčení
    is_rental = Column(Boolean, nullable=False, default=False, server_default="0")
    lender = Column(String(100), nullable=True)             # koho je půjčené auto (půjčovna / od koho)
    # Povolené rozměry pneumatik dle technického průkazu - jeden na řádek ("205/55 R16 91V")
    tire_sizes = Column(String(500), nullable=True)
    # Jen přívěs: typ (nákladní, karavan…) a počet náprav (nákres a pozice pneumatik)
    trailer_type = Column(String(20), nullable=True)
    axles = Column(Integer, nullable=True)

    owner = relationship("User", back_populates="vehicles")
    shares = relationship("VehicleShare", back_populates="vehicle", cascade="all, delete-orphan")
    fuel_records = relationship("FuelRecord", back_populates="vehicle", cascade="all, delete-orphan")
    service_records = relationship("ServiceRecord", back_populates="vehicle", cascade="all, delete-orphan")
    service_intervals = relationship("ServiceInterval", back_populates="vehicle", cascade="all, delete-orphan")
    reminders = relationship("Reminder", back_populates="vehicle", cascade="all, delete-orphan")
    expenses = relationship("Expense", back_populates="vehicle", cascade="all, delete-orphan")
    notes = relationship("VehicleNote", back_populates="vehicle", cascade="all, delete-orphan")
    rentals = relationship("VehicleRental", back_populates="vehicle", cascade="all, delete-orphan",
                           order_by="VehicleRental.date_from.desc()")

    @property
    def display_name(self):
        name = f"{self.brand} {self.model}"
        return f"{name} ({self.license_plate})" if self.license_plate else name

    @property
    def short_name(self):
        """Název pro tabulky a časovou osu: značka a model; rok nebo SPZ jen když je potřeba rozlišit
        vozidla uživatele (viz vehicle_names). Bez přihlášeného uživatele jen značka a model."""
        session = object_session(self)
        info = session.info if session is not None else {}
        names = info.get("vehicle_names")
        if (names is None or self.id not in names) and info.get("vehicles_loader") and not info.get("vehicle_names_busy"):
            info["vehicle_names_busy"] = True
            try:
                names = info["vehicle_names"] = vehicle_names(info["vehicles_loader"]())
            finally:
                info["vehicle_names_busy"] = False
        return (names or {}).get(self.id) or f"{self.brand} {self.model}"

    @property
    def is_sold(self):
        return self.sale_date is not None and self.sale_date <= date.today()

    @property
    def last_rental(self):
        return max(self.rentals, key=lambda r: (r.date_from, r.id or 0)) if self.rentals else None

    @property
    def is_returned(self):
        """Půjčené vozidlo, jehož poslední půjčení už skončilo (vráceno)."""
        last = self.last_rental if self.is_rental else None
        if last is None or last.date_to is None:
            return False
        today = date.today()
        if last.date_to != today or last.time_to is None:
            return last.date_to <= today
        return last.time_to <= datetime.now().time()

    @property
    def in_use(self):
        """Aktivní, neprodané a nevrácené vozidlo."""
        return bool(self.is_active) and not self.is_sold and not self.is_returned

    @property
    def is_moto(self):
        return self.kind == KIND_MOTO

    @property
    def is_trailer(self):
        return self.kind == KIND_TRAILER

    @property
    def has_odometer(self):
        """Přívěs nemá tachometr - u jeho záznamů se km nezadávají."""
        return not self.is_trailer

    @property
    def uses_fuel(self):
        return not self.is_trailer

    @property
    def tire_layout(self):
        """Rozložení kol pro pneumatiky: "moto" (přední / zadní kolo), "axle" (přívěs s jednou nápravou),
        jinak "car" (dvě nápravy - auto i tandemový přívěs)."""
        if self.kind == KIND_MOTO:
            return "moto"
        if self.is_trailer and (self.axles or 1) == 1:
            return "axle"
        return "car"

    @property
    def kind_label(self):
        return VEHICLE_KINDS.get(self.kind or KIND_CAR, "")

    @property
    def kind_text(self):
        """Druh pro údaje o vozidle: „Přívěs · nákladní, jedna náprava“."""
        if not self.is_trailer:
            return self.kind_label
        extra = [x for x in ((self.trailer_type or "").lower(), TRAILER_AXLES.get(self.axles or 1, "").lower()) if x]
        return self.kind_label + (" · " + ", ".join(extra) if extra else "")

    @property
    def tire_size_list(self):
        return [line.strip() for line in (self.tire_sizes or "").splitlines() if line.strip()]

    @property
    def out_of_order_periods(self):
        """Období nepojízdnosti podle poznámek: [OutOfOrderPeriod] od nejstaršího, poslední může trvat."""
        from models.out_of_order import out_of_order_periods
        return out_of_order_periods(self)

    @property
    def out_of_order_note(self):
        """Poznámka "Nepojízdné", která zatím neskončila, jinak None."""
        periods = self.out_of_order_periods
        return periods[-1].start if periods and periods[-1].end is None else None

    @property
    def out_of_order(self):
        return self.out_of_order_note is not None

    @property
    def out_of_order_since(self):
        note = self.out_of_order_note
        return note.note_datetime if note else None

    @property
    def out_of_order_reason(self):
        note = self.out_of_order_note
        return (note.text or "").strip() or None if note else None

    @property
    def out_of_order_text(self):
        note = self.out_of_order_note
        if note is None:
            return ""
        return f"Nepojízdné od {note.note_datetime:%d.%m.%Y %H:%M}".replace(" 00:00", "") + (
            f" – {self.out_of_order_reason}" if self.out_of_order_reason else "")

    @property
    def active_service(self):
        """Servis, ve kterém vozidlo právě je (zatím nevyzvednuto), jinak None."""
        return max((r for r in self.service_records if r.in_progress),
                   key=lambda r: (r.service_date, r.id), default=None)

    @property
    def fuels(self):
        """Druhy paliva vozidla (hlavní, alternativní); prázdné = neuvedeno."""
        return [f for f in (self.fuel, self.alt_fuel) if f]

    @property
    def engine_power_hp(self):
        """Výkon v koních (1 kW = 1,36 k)."""
        return round(self.engine_power * 1.35962) if self.engine_power is not None else None

    @property
    def owned_km(self):
        """Najeto za dobu vlastnictví (prodej - nákup), pokud známe oba stavy."""
        if self.purchase_odometer is None or self.sale_odometer is None:
            return None
        return self.sale_odometer - self.purchase_odometer

    @property
    def value_loss(self):
        """Ztráta hodnoty (nákup - prodej), pokud známe obě ceny."""
        if self.purchase_price is None or self.sale_price is None:
            return None
        return self.purchase_price - self.sale_price

    def __repr__(self):
        return f"{self.id}: {self.brand} {self.model} ({self.license_plate})"


class VehicleShare(Base):
    """Sdílení vozidla s dalším uživatelem."""
    __tablename__ = "vehicle_shares"
    __table_args__ = (UniqueConstraint("vehicle_id", "user_id", name="uq_vehicle_shares_vehicle_user"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(10), nullable=False, default=ROLE_VIEWER)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    vehicle = relationship("Vehicle", back_populates="shares")
    user = relationship("User", back_populates="shares")


def vehicle_names(vehicles):
    """{id: název} - značka a model; má-li uživatel další vozidlo v provozu stejné značky a modelu, přidá se
    rok výroby, a shoduje-li se i rok, SPZ (bez roku také SPZ)."""
    def key(v):
        return (v.brand or "").strip().lower(), (v.model or "").strip().lower()
    groups = {}
    for v in vehicles:
        if v.in_use:
            groups.setdefault(key(v), []).append(v)
    names = {}
    for v in vehicles:
        base = f"{v.brand} {v.model}"
        others = [o for o in groups.get(key(v), []) if o.id != v.id]
        if not others:
            names[v.id] = base
        elif v.production_year and not any(o.production_year == v.production_year for o in others):
            names[v.id] = f"{base} ({v.production_year})"
        elif v.license_plate:
            names[v.id] = f"{base} ({v.license_plate})"
        else:
            names[v.id] = f"{base} ({v.production_year})" if v.production_year else base
    return names
