"""Kontrola dat: nesrovnalosti v záznamech vozidel, které stojí za opravu.

Hledá tachometr jdoucí v čase pozpátku (starší záznamy z doby před kontrolou při ukládání), velké skoky
tachometru, podezřelou spotřebu a cenu paliva (překlep v množství nebo ceně), duplicitní tankování,
záznamy v budoucnosti nebo mimo dobu vlastnictví, dlouho neukončený servis a půjčení, pneumatiky
na vozidle mimo provoz a vozidla v provozu dlouho bez záznamu.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import median

from models import (
    DataCheckDismissal, Expense, FuelRecord, ServiceRecord, TireMount, TireSwap, TireTreadCheck, VehicleNote, VehicleRental,
)
from services import station_lookup
from services.fuel_record_service import compute_consumption_segments
from services.maintenance_service import odometer_readings

LEVEL_ERROR = "danger"
LEVEL_WARNING = "warning"
LEVEL_INFO = "muted"

MAX_KM_PER_DAY = 1500          # víc za den je skoro jistě překlep v tachometru
CONSUMPTION_LOW, CONSUMPTION_HIGH = 0.5, 2.0   # násobek mediánu spotřeby vozidla
PRICE_DEVIATION = 0.4          # cena za jednotku o víc než 40 % mimo medián okolních tankování
FUEL_GAP_FACTOR = 3            # vzdálenost mezi tankováními víc než 3× medián - chybí tankování?
NO_RECORD_DAYS = 180
SERVICE_OPEN_DAYS = 30
RENTAL_OPEN_DAYS = 60

KIND_URLS = {"fuel": "/fuel-records/{}", "note": "/notes/{}", "tire_swap": "/tire-swaps/{}",
             "tread_check": "/tire-checks/{}", "tire_defect": "/tire-defects/{}", "expense": "/expenses/{}",
             "service": "/services/{}", "rental": "/rentals/{}"}


@dataclass
class Issue:
    vehicle: object
    level: str
    category: str
    text: str
    day: date = None
    url: str = None

    @property
    def key(self):
        """Stálý klíč hlášení (bez textu - ten obsahuje průměry, které se mění s dalšími záznamy)."""
        return f"{self.category}|{self.url or ''}|{self.day.isoformat() if self.day else ''}"[:255]

    @property
    def token(self):
        return f"{self.vehicle.id}:{self.key}"


def _url(key):
    kind, rid = key
    if kind == "vehicle" or rid is None:
        return None
    return KIND_URLS.get(kind, "").format(rid) or None


def _d(value):
    return value.date() if isinstance(value, datetime) else value


def _dt(value):
    return f"{value.day}. {value.month}. {value.year}"


def _km(value):
    return f"{int(value):,} km".replace(",", " ")


def _odometer_issues(session, vehicle):
    issues = []
    readings = sorted(odometer_readings(session, vehicle.id), key=lambda r: (r[0], r[1]))
    # pozpátku: pozdější záznam (jiný den nebo oba s časem) s nižším stavem než nejvyšší dosavadní
    best = None
    for at, km, label, has_time, key in readings:
        if best is not None and km < best[1]:
            same_day = at.date() == best[0].date()
            if not same_day or (has_time and best[3]):
                issues.append(Issue(vehicle, LEVEL_ERROR, "Tachometr jde pozpátku",
                                    f"{label.capitalize()} {_dt(at)}: {_km(km)} – dříve už bylo "
                                    f"{_km(best[1])} ({best[2]} {_dt(best[0])})", at.date(), _url(key) or _url(best[4])))
        if best is None or km >= best[1]:
            best = (at, km, label, has_time, key)
    # skoky: víc než MAX_KM_PER_DAY km za den mezi sousedními záznamy
    by_day, running = {}, None
    for at, km, label, _, key in readings:
        running = km if running is None else max(running, km)  # chyba pozpátku je hlášená zvlášť
        d = at.date()
        if d not in by_day or running > by_day[d][0]:
            by_day[d] = (running, label, key)
    days = sorted(by_day)
    for prev, cur in zip(days, days[1:]):
        delta_km = by_day[cur][0] - by_day[prev][0]
        span = (cur - prev).days
        if delta_km > MAX_KM_PER_DAY * span and delta_km > 2000:
            issues.append(Issue(vehicle, LEVEL_WARNING, "Velký skok tachometru",
                                f"{_km(delta_km)} za {span} {'den' if span == 1 else 'dní'} "
                                f"({_dt(prev)} → {_dt(cur)}, {by_day[cur][1]}) – překlep?",
                                cur, _url(by_day[cur][2])))
    return issues


def _fuel_issues(vehicle, fuel):
    issues = []
    segments = compute_consumption_segments(fuel)
    by_group = {}
    for seg in segments:
        by_group.setdefault(seg["record"].fuel_group, []).append(seg)
    for group, segs in by_group.items():
        if len(segs) < 4:
            continue
        typical = median(float(s["consumption"]) for s in segs)
        for s in segs:
            value = float(s["consumption"])
            if value < typical * CONSUMPTION_LOW or value > typical * CONSUMPTION_HIGH:
                r = s["record"]
                unit = r.unit
                issues.append(Issue(vehicle, LEVEL_WARNING, "Podezřelá spotřeba",
                                    f"{group}: {value:.1f} {unit}/100 km (obvykle {typical:.1f}) – zkontrolujte "
                                    f"množství, tachometr nebo zda tankování nechybí".replace(".", ","),
                                    _d(r.refuel_datetime), f"/fuel-records/{r.id}"))
    # cena za jednotku - porovnání s mediánem stejného druhu paliva ±90 dní
    priced = [f for f in fuel if f.unit_price_local]
    for f in priced:
        day = _d(f.refuel_datetime)
        near = [float(o.unit_price_local) for o in priced if o is not f and o.fuel_group == f.fuel_group
                and abs((_d(o.refuel_datetime) - day).days) <= 90]
        if len(near) < 3:
            continue
        typical = median(near)
        value = float(f.unit_price_local)
        if typical and abs(value - typical) / typical > PRICE_DEVIATION:
            issues.append(Issue(vehicle, LEVEL_WARNING, "Podezřelá cena paliva",
                                f"{f.fuel_type}: {value:.2f} Kč/{f.unit} (okolní tankování kolem {typical:.2f}) – "
                                f"překlep v ceně nebo množství?".replace(".", ","), day, f"/fuel-records/{f.id}"))
    # duplicity: stejný den, tachometr a množství
    seen = {}
    for f in sorted(fuel, key=lambda r: r.id):
        key = (_d(f.refuel_datetime), f.odometer, Decimal(str(f.volume_liters)), f.fuel_group)
        if key in seen:
            issues.append(Issue(vehicle, LEVEL_WARNING, "Možná duplicita",
                                f"Dvě tankování {_dt(key[0])} se stejným tachometrem {_km(f.odometer)} "
                                f"a množstvím {f.volume_liters} {f.unit}", key[0], f"/fuel-records/{f.id}"))
        seen.setdefault(key, f)
    # dlouhý úsek mezi tankováními - chybí tankování?
    ordered = sorted(fuel, key=lambda r: (r.refuel_datetime, r.odometer))
    gaps, best = [], None
    for prev, b in zip(ordered, ordered[1:]):
        best = prev if best is None or prev.odometer >= best.odometer else best
        if b.odometer > best.odometer:
            gaps.append((b.odometer - best.odometer, best, b))
    if len(gaps) >= 5:
        typical = median(g for g, _, _ in gaps)
        for gap, a, b in gaps:
            if typical and gap > typical * FUEL_GAP_FACTOR and gap > 1500 and not b.skipped_refuel:
                issues.append(Issue(vehicle, LEVEL_INFO, "Chybí tankování?",
                                    f"Mezi tankováními {_dt(_d(a.refuel_datetime))} a {_dt(_d(b.refuel_datetime))} "
                                    f"je {_km(gap)} (obvykle {_km(typical)}) – pokud tankování chybí, označte "
                                    f"„vynechané tankování“, ať nekazí spotřebu", _d(b.refuel_datetime),
                                    f"/fuel-records/{b.id}"))
    for f in fuel:
        if station_lookup.is_overdue(f):
            issues.append(Issue(vehicle, LEVEL_INFO, "Pumpa nedohledána",
                                f"Pumpu tankování {_dt(_d(f.refuel_datetime))} se ani za týden nepodařilo načíst "
                                "z Timeline – doplňte název a adresu ručně", _d(f.refuel_datetime),
                                f"/fuel-records/{f.id}"))
    if ordered and not ordered[-1].full_tank and (date.today() - _d(ordered[-1].refuel_datetime)).days > 60:
        last = ordered[-1]
        issues.append(Issue(vehicle, LEVEL_INFO, "Poslední tankování není do plna",
                            "Spotřeba posledního úseku se dopočítá až po tankování do plna", _d(last.refuel_datetime),
                            f"/fuel-records/{last.id}"))
    return issues


def _date_issues(session, vehicle, today):
    issues = []
    rows = []
    q = session.query
    rows += [("Tankování", _d(d), f"/fuel-records/{rid}") for d, rid in
             q(FuelRecord.refuel_datetime, FuelRecord.id).filter(FuelRecord.vehicle_id == vehicle.id)]
    rows += [("Servis", d, f"/services/{rid}") for d, rid in
             q(ServiceRecord.service_date, ServiceRecord.id).filter(ServiceRecord.vehicle_id == vehicle.id)]
    rows += [("Výdaj", d, f"/expenses/{rid}") for d, rid in
             q(Expense.expense_date, Expense.id).filter(Expense.vehicle_id == vehicle.id)]
    rows += [("Poznámka", _d(d), f"/notes/{rid}") for d, rid in
             q(VehicleNote.note_datetime, VehicleNote.id).filter(VehicleNote.vehicle_id == vehicle.id)]
    rows += [("Přezutí", d, f"/tire-swaps/{rid}") for d, rid in
             q(TireSwap.swap_date, TireSwap.id).filter(TireSwap.vehicle_id == vehicle.id)]
    rows += [("Kontrola dezénu", d, f"/tire-checks/{rid}") for d, rid in
             q(TireTreadCheck.check_date, TireTreadCheck.id).filter(TireTreadCheck.vehicle_id == vehicle.id)]
    for label, day, url in rows:
        if day > today:
            issues.append(Issue(vehicle, LEVEL_WARNING, "Záznam v budoucnosti",
                                f"{label} s datem {_dt(day)} – překlep v datu?", day, url))
        elif vehicle.purchase_date and day < vehicle.purchase_date and not vehicle.is_rental:
            issues.append(Issue(vehicle, LEVEL_WARNING, "Záznam před nákupem",
                                f"{label} {_dt(day)} je před nákupem vozidla {_dt(vehicle.purchase_date)}",
                                day, url))
        elif vehicle.sale_date and day > vehicle.sale_date:
            issues.append(Issue(vehicle, LEVEL_WARNING, "Záznam po prodeji",
                                f"{label} {_dt(day)} je po prodeji vozidla {_dt(vehicle.sale_date)}",
                                day, url))
    return issues


def _state_issues(session, vehicle, today, last_record):
    issues = []
    for s in session.query(ServiceRecord).filter(ServiceRecord.vehicle_id == vehicle.id,
                                                 ServiceRecord.in_progress.is_(True)):
        if (today - s.service_date).days > SERVICE_OPEN_DAYS:
            issues.append(Issue(vehicle, LEVEL_WARNING, "Servis bez vyzvednutí",
                                f"{s.service_type}: v servisu od {_dt(s.service_date)} – zapište vyzvednutí",
                                s.service_date, f"/services/{s.id}"))
    for r in session.query(VehicleRental).filter(VehicleRental.vehicle_id == vehicle.id,
                                                 VehicleRental.date_to.is_(None)):
        if (today - r.date_from).days > RENTAL_OPEN_DAYS:
            issues.append(Issue(vehicle, LEVEL_INFO, "Půjčení bez vrácení",
                                f"Půjčeno od {_dt(r.date_from)} a vrácení není zapsané", r.date_from,
                                f"/rentals/{r.id}"))
    if not vehicle.in_use:
        mounted = (session.query(TireMount).filter(TireMount.vehicle_id == vehicle.id,
                                                   TireMount.removed_date.is_(None)).count())
        if mounted:
            issues.append(Issue(vehicle, LEVEL_INFO, "Pneumatiky na vozidle mimo provoz",
                                f"Na vozidle je nasazeno {mounted}× pneumatik, i když je prodané / neaktivní – "
                                "sundejte je (přezutím) nebo vyřaďte", None, f"/vehicles/{vehicle.id}?tab=tires"))
    elif last_record and (today - last_record).days > NO_RECORD_DAYS and not vehicle.out_of_order:
        issues.append(Issue(vehicle, LEVEL_INFO, "Dlouho bez záznamu",
                            f"Poslední záznam {_dt(last_record)} – vozidlo je v provozu? Případně ho "
                            "deaktivujte", last_record, f"/vehicles/{vehicle.id}"))
    return issues


CATEGORY_ORDER = ["Tachometr jde pozpátku", "Záznam v budoucnosti", "Velký skok tachometru", "Podezřelá spotřeba",
                  "Podezřelá cena paliva", "Možná duplicita", "Záznam před nákupem", "Záznam po prodeji",
                  "Servis bez vyzvednutí", "Chybí tankování?", "Pumpa nedohledána", "Půjčení bez vrácení",
                  "Pneumatiky na vozidle mimo provoz", "Poslední tankování není do plna", "Dlouho bez záznamu"]


def check_vehicles(session, vehicles, today=None):
    """Nesrovnalosti po vozidlech: [Issue] seřazené podle závažnosti, vozidla a data."""
    from services.vehicle_service import VehicleService
    today = today or date.today()
    last_records = VehicleService(session).last_record_dates(vehicles)
    issues = []
    for vehicle in vehicles:
        fuel = session.query(FuelRecord).filter(FuelRecord.vehicle_id == vehicle.id).all()
        if vehicle.has_odometer:
            issues += _odometer_issues(session, vehicle)
        issues += _fuel_issues(vehicle, fuel)
        issues += _date_issues(session, vehicle, today)
        issues += _state_issues(session, vehicle, today, last_records.get(vehicle.id))
    level_order = {LEVEL_ERROR: 0, LEVEL_WARNING: 1, LEVEL_INFO: 2}
    order = {name: i for i, name in enumerate(CATEGORY_ORDER)}
    return sorted(issues, key=lambda i: (level_order[i.level], order.get(i.category, 99),
                                         i.vehicle.short_name.lower(), i.day or date.min))


def dismissed_keys(session, vehicle_ids):
    """{(vehicle_id, klíč): DataCheckDismissal} hlášení označených jako „není chyba“."""
    if not vehicle_ids:
        return {}
    return {(d.vehicle_id, d.issue_key): d for d in session.query(DataCheckDismissal)
            .filter(DataCheckDismissal.vehicle_id.in_(list(vehicle_ids)))}


def split_dismissed(session, issues):
    """(zobrazená hlášení, skrytá hlášení [(Issue, DataCheckDismissal)])."""
    dismissed = dismissed_keys(session, {i.vehicle.id for i in issues})
    shown, hidden = [], []
    for issue in issues:
        d = dismissed.get((issue.vehicle.id, issue.key))
        if d is None:
            shown.append(issue)
        else:
            hidden.append((issue, d))
    return shown, hidden


def parse_token(token):
    """„<vehicle_id>:<klíč>“ → (vehicle_id, klíč) nebo None."""
    vid, sep, key = (token or "").partition(":")
    if not sep or not vid.isdigit() or not key or len(key) > 255:
        return None
    return int(vid), key


def dismiss(session, user, tokens, editable_ids):
    """Označí hlášení jako „není chyba“ (jen u vozidel, kam uživatel smí zapisovat). Vrací počet nových."""
    pairs = {p for p in map(parse_token, tokens) if p and p[0] in editable_ids}
    existing = dismissed_keys(session, {vid for vid, _ in pairs})
    added = 0
    for vid, key in pairs:
        if (vid, key) not in existing:
            session.add(DataCheckDismissal(vehicle_id=vid, issue_key=key, user_id=user.id))
            added += 1
    session.commit()
    return added


def restore(session, tokens, editable_ids):
    """Zruší označení „není chyba“ - hlášení se znovu zobrazí."""
    removed = 0
    for vid, key in {p for p in map(parse_token, tokens) if p and p[0] in editable_ids}:
        removed += (session.query(DataCheckDismissal)
                    .filter(DataCheckDismissal.vehicle_id == vid, DataCheckDismissal.issue_key == key)
                    .delete(synchronize_session=False))
    session.commit()
    return removed
