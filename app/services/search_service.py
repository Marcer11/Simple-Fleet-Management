"""Hledání napříč evidencí: vozidla (i SPZ a VIN), tankování, servis, výdaje, poznámky, upomínky, půjčení,
pneumatiky, přílohy a bodové konto. Jen v tom, co uživatel vidí (vlastní a sdílená vozidla, své pneumatiky
a body). Nezáleží na velikosti písmen; v MySQL ani na diakritice (podle řazení databáze)."""
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, or_

from models import (
    Attachment, Expense, FuelRecord, PointEntry, Reminder, ServiceRecord, Tire, TireDefect, VehicleNote,
    VehicleRental,
)
from services.vehicle_service import VehicleService, normalize_plate

LIMIT = 30
MIN_LENGTH = 2


@dataclass
class Hit:
    title: str
    detail: str
    url: str
    day: date = None
    vehicle: object = None
    matched: str = None   # text, ve kterém se našlo (u poznámky výňatek)


def _pattern(q):
    escaped = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _match(columns, pattern):
    return or_(*(func.lower(c).like(pattern, escape="\\") for c in columns))


def _excerpt(text, q, width=80):
    if not text:
        return None
    text = " ".join(str(text).split())
    pos = text.lower().find(q.lower())
    if pos < 0:
        return text[:width] + ("…" if len(text) > width else "")
    start = max(pos - width // 3, 0)
    piece = text[start:start + width]
    return ("…" if start else "") + piece + ("…" if start + width < len(text) else "")


def _first_match(q, *values):
    for value in values:
        if value and q.lower() in str(value).lower():
            return _excerpt(value, q)
    return None


def _d(value):
    return value.date() if isinstance(value, datetime) else value


def search(session, user, q):
    """{skupina: [Hit]} - jen neprázdné skupiny, v každé nejvýše LIMIT výsledků (nejnovější první)."""
    q = " ".join((q or "").split())
    groups = {}
    if len(q) < MIN_LENGTH:
        return groups
    pattern = _pattern(q)
    vehicles = VehicleService(session).get_vehicles_for_user(user)
    ids = [v.id for v in vehicles]

    # vozidla - v Pythonu, aby SPZ našla i bez mezer („1AB 2345“ = „1AB2345“)
    plate_q = normalize_plate(q) or ""
    hits = []
    for v in vehicles:
        texts = (v.brand, v.model, f"{v.brand} {v.model}", v.license_plate, v.vin, v.note, v.lender, v.color,
                 v.trailer_type)
        plate_hit = plate_q and len(plate_q) >= 2 and plate_q in (normalize_plate(v.license_plate) or "")
        if plate_hit or any(t and q.lower() in t.lower() for t in texts):
            detail = " · ".join(x for x in (v.license_plate, v.kind_text, str(v.production_year or "")) if x)
            hits.append(Hit(v.short_name, detail, f"/vehicles/{v.id}", vehicle=v,
                            matched=_first_match(q, v.vin, v.note, v.lender)))
    if hits:
        groups["Vozidla"] = hits
    if not ids:
        ids = [-1]

    def query(model, columns, date_column):
        return (session.query(model).filter(model.vehicle_id.in_(ids), _match(columns, pattern))
                .order_by(date_column.desc()).limit(LIMIT).all())

    rows = query(FuelRecord, (FuelRecord.station_name, FuelRecord.station_address, FuelRecord.note,
                              FuelRecord.fuel_type, FuelRecord.payment_method), FuelRecord.refuel_datetime)
    if rows:
        groups["Tankování"] = [Hit(f"{r.fuel_type} · {r.volume_liters} {r.unit}",
                                   " · ".join(x for x in (r.station_name, r.station_address) if x),
                                   f"/fuel-records/{r.id}", _d(r.refuel_datetime), r.vehicle,
                                   _first_match(q, r.note)) for r in rows]

    service_cols = (ServiceRecord.service_type, ServiceRecord.place, ServiceRecord.note, ServiceRecord.insurer,
                    ServiceRecord.policy_number, ServiceRecord.claim_number)
    rows = query(ServiceRecord, service_cols, ServiceRecord.service_date)
    if rows:
        groups["Servis"] = [Hit(r.service_type, r.place or "", f"/services/{r.id}", r.service_date, r.vehicle,
                                _first_match(q, r.note, r.claim_number, r.policy_number, r.insurer)) for r in rows]

    rows = query(Expense, (Expense.category, Expense.description, Expense.place, Expense.note, Expense.insurer,
                           Expense.policy_number, Expense.claim_number), Expense.expense_date)
    if rows:
        groups["Výdaje"] = [Hit(r.category, " · ".join(x for x in (r.description, r.place) if x),
                                f"/expenses/{r.id}", r.expense_date, r.vehicle,
                                _first_match(q, r.note, r.claim_number, r.policy_number, r.insurer)) for r in rows]

    rows = query(VehicleNote, (VehicleNote.category, VehicleNote.text), VehicleNote.note_datetime)
    if rows:
        groups["Poznámky"] = [Hit(r.title, "", f"/notes/{r.id}", _d(r.note_datetime), r.vehicle,
                                  _first_match(q, r.text)) for r in rows]

    rows = (session.query(Reminder).filter(Reminder.vehicle_id.in_(ids),
                                           _match((Reminder.title, Reminder.note), pattern))
            .order_by(Reminder.is_done, Reminder.due_date.desc()).limit(LIMIT).all())
    if rows:
        groups["Upomínky"] = [Hit(r.title, "vyřízeno" if r.is_done else "", f"/reminders/{r.id}/edit", r.due_date,
                                  r.vehicle, _first_match(q, r.note)) for r in rows]

    rows = query(VehicleRental, (VehicleRental.provider, VehicleRental.note), VehicleRental.date_from)
    if rows:
        groups["Půjčení"] = [Hit("Půjčení", r.provider or "", f"/rentals/{r.id}", r.date_from, r.vehicle,
                                 _first_match(q, r.note)) for r in rows]

    rows = (session.query(Tire).filter(Tire.owner_id == user.id,
                                       _match((Tire.manufacturer, Tire.model, Tire.size, Tire.dot,
                                               Tire.storage_location, Tire.note, Tire.retired_reason), pattern))
            .order_by(Tire.id.desc()).limit(LIMIT).all())
    defects = (session.query(TireDefect).join(Tire).filter(Tire.owner_id == user.id,
                                                           _match((TireDefect.description,), pattern))
               .order_by(TireDefect.defect_date.desc()).limit(LIMIT).all())
    if rows or defects:
        groups["Pneumatiky"] = [Hit(t.name, " · ".join(x for x in (t.size, t.storage_location) if x),
                                    f"/tires/{t.id}", t.purchase_date, None,
                                    _first_match(q, t.note, t.dot, t.retired_reason)) for t in rows] + \
                               [Hit(f"Poškození – {d.tire.name}", d.description, f"/tire-defects/{d.id}",
                                    d.defect_date, d.vehicle) for d in defects]

    rows = (session.query(Attachment)
            .filter(or_(Attachment.vehicle_id.in_(ids), Attachment.owner_id == user.id),
                    _match((Attachment.filename, Attachment.description), pattern))
            .order_by(Attachment.created_at.desc()).limit(LIMIT).all())
    if rows:
        groups["Přílohy"] = [Hit(a.filename, " · ".join(x for x in (a.parent_label, a.description) if x),
                                 f"/attachments/{a.id}", _d(a.created_at), a.vehicle) for a in rows]

    rows = (session.query(PointEntry).filter(PointEntry.user_id == user.id,
                                             _match((PointEntry.description, PointEntry.note), pattern))
            .order_by(PointEntry.record_date.desc()).limit(LIMIT).all())
    if rows:
        groups["Bodové konto"] = [Hit(r.description or "Body", f"{r.points:+d} b.", "/points", r.record_date,
                                      None, _first_match(q, r.note)) for r in rows]
    return groups
