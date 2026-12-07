"""Výhled na 12 měsíců: odhad termínů (servis podle času i km, upomínky, obnova platností, konec vzorku
pneumatik) a nákladů po měsících (palivo podle nájezdu, servis podle dřívějších cen, obnovy podle poslední ceny).

Všechno jsou odhady - počítají se z historie vozidla: nájezd z posledních 12 měsíců (jinak z celé historie),
palivo z nákladů na km, cena servisu z průměru posledních servisů stejného typu.
Výhled je jen na vlastní stránce, statistiky ani přehledy ho nepoužívají.
"""
import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from models import Expense, FuelRecord, Reminder, ServiceRecord
from models.maintenance import REPEAT_NONE, split_service_types
from services.maintenance_service import (
    ExpenseService, ReminderService, ServiceIntervalService, add_months, shift_by_repeat,
)
from services.stats_service import StatsService
from services.vehicle_service import VehicleService

ZERO = Decimal("0")
HORIZON_MONTHS = 12
RECENT_DAYS = 365          # nájezd a palivo z posledního roku ...
MIN_RECENT_DAYS = 60       # ... pokud pokrývá aspoň tolik dní, jinak z celé historie
MIN_VALIDITY_DAYS = 150    # obnovu předpovídat jen u dlouhých platností (roční známka, pojištění), ne 10denní
STALE_VALIDITY_DAYS = 60   # platnost skončila dávno a nebyla obnovena - asi se už nekupuje
SERVICE_PRICE_SAMPLES = 3  # cena servisu = průměr posledních tolika servisů daného typu

MONTH_NAMES = ["leden", "únor", "březen", "duben", "květen", "červen", "červenec", "srpen", "září", "říjen",
               "listopad", "prosinec"]
GROUPS = {"fuel": "Palivo", "service": "Servis", "expense": "Výdaje"}  # pneumatiky se počítají do výdajů


@dataclass
class ForecastItem:
    vehicle: object
    day: date
    title: str
    group: str             # service | expense | tires (palivo je po měsících zvlášť)
    basis: str             # popis, z čeho termín vychází
    estimated: bool        # termín je odhad (podle km / opotřebení), ne pevné datum
    cost: Decimal = None
    cost_note: str = None
    overdue: bool = False
    url: str = None


def month_end(d):
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def _km(value):
    return f"{int(value):,} km".replace(",", " ")


class ForecastService:
    def __init__(self, session):
        self.session = session
        self.stats = StatsService(session)
        self._price_cache = {}

    # ------------------------------------------------------------------
    # Nájezd a palivo
    # ------------------------------------------------------------------

    def usage(self, vehicle, today):
        """Nájezd (km/den) a náklady na palivo (Kč/km, případně Kč/měsíc) z historie vozidla."""
        result = {"km_per_day": None, "fuel_per_km": None, "fuel_per_month": None, "source": None,
                  "odometer": None}
        if not vehicle.has_odometer:
            return result
        readings = self.stats.odometer_readings(vehicle.id)
        result["odometer"] = VehicleService(self.session).get_current_odometer(vehicle.id)
        since = today - timedelta(days=RECENT_DAYS)
        recent = [r for r in readings if r[0] >= since]
        window = None
        if len(recent) >= 2 and (recent[-1][0] - recent[0][0]).days >= MIN_RECENT_DAYS \
                and recent[-1][1] > recent[0][1]:
            window, result["source"] = recent, "poslední rok"
        elif len(readings) >= 2 and (readings[-1][0] - readings[0][0]).days >= 30 and readings[-1][1] > readings[0][1]:
            window, result["source"] = readings, "celá historie"
        fuel = (self.session.query(FuelRecord).filter(FuelRecord.vehicle_id == vehicle.id).all()
                if vehicle.uses_fuel else [])
        if window:
            start, end = window[0][0], window[-1][0]
            km = window[-1][1] - window[0][1]
            result["km_per_day"] = km / max((end - start).days, 1)
            # palivo spotřebované na úseku start..end = tankování po začátku úseku (první plná nádrž se nepočítá)
            cost = sum((f.price_local or ZERO for f in fuel if start < f.refuel_datetime.date() <= end), ZERO)
            if cost > 0:
                result["fuel_per_km"] = cost / Decimal(km)
        if result["fuel_per_km"] is None and fuel:
            recent_fuel = [f for f in fuel if f.refuel_datetime.date() >= since]
            if recent_fuel:
                first = min(f.refuel_datetime.date() for f in recent_fuel)
                months = max(min((today - first).days / 30.44, 12), 1)
                result["fuel_per_month"] = sum((f.price_local or ZERO for f in recent_fuel), ZERO) / Decimal(str(months))
        return result

    # ------------------------------------------------------------------
    # Ceny
    # ------------------------------------------------------------------

    def service_price(self, vehicle, service_type, all_ids):
        """Průměrná cena posledních servisů daného typu (u servisu s více položkami rovným dílem):
        nejdřív u vozidla, jinak u všech vozidel uživatele."""
        wanted = service_type.strip().lower()
        for scope, ids in (("vozidlo", (vehicle.id,)), ("ostatní vozidla", tuple(all_ids))):
            key = (ids, wanted)
            if key not in self._price_cache:
                shares = []
                records = (self.session.query(ServiceRecord)
                           .filter(ServiceRecord.vehicle_id.in_(ids), ServiceRecord.price_local.isnot(None))
                           .order_by(ServiceRecord.service_date.desc()))
                for r in records:
                    types = [t.lower() for t in r.types]
                    if wanted in types and r.own_cost is not None:
                        shares.append(r.own_cost / len(types))
                        if len(shares) >= SERVICE_PRICE_SAMPLES:
                            break
                self._price_cache[key] = (sum(shares, ZERO) / len(shares)) if shares else None
            if self._price_cache[key] is not None:
                note = None if scope == "vozidlo" else "podle ostatních vozidel"
                return self._price_cache[key], note
        return None, None

    # ------------------------------------------------------------------
    # Termíny
    # ------------------------------------------------------------------

    @staticmethod
    def _date_for_km(target_km, usage, today):
        if target_km is None or usage["odometer"] is None or not usage["km_per_day"]:
            return None
        return today + timedelta(days=max((target_km - usage["odometer"]) / usage["km_per_day"], 0))

    @staticmethod
    def _km_on(day, usage, today):
        if usage["odometer"] is None or not usage["km_per_day"]:
            return None
        return usage["odometer"] + usage["km_per_day"] * max((day - today).days, 0)

    def _interval_items(self, vehicles, usages, all_ids, today, end):
        service = ServiceIntervalService(self.session)
        items = []
        for interval in service.effective_for_vehicles(vehicles):
            vehicle = next(v for v in vehicles if v.id == interval.vehicle_id)
            usage = usages[vehicle.id]
            status = service.get_status(interval, usage["odometer"], today)
            months = interval.interval_months
            km_step = interval.interval_km if vehicle.has_odometer else None
            by_date = status.due_date if months else None
            by_km = self._date_for_km(status.due_km, usage, today) if km_step else None
            if status.km_left is not None and status.km_left < 0:
                by_km = today
            price, price_note = self.service_price(vehicle, interval.service_type, all_ids)
            url = f"/vehicles/{vehicle.id}?tab=service"
            due_km, first = status.due_km, True
            for _ in range(24):
                candidates = [(d, "km") for d in (by_km,) if d] + [(d, "date") for d in (by_date,) if d]
                if not candidates:
                    break
                day, basis = min(candidates)
                if day > end:
                    break
                overdue = first and (day < today or (basis == "km" and status.km_left is not None
                                                     and status.km_left < 0))
                first = False
                if basis == "km":
                    text = f"po {_km(due_km)} (odhad podle nájezdu)" if due_km else "podle km"
                else:
                    text = f"{months} měs. od posledního servisu"
                items.append(ForecastItem(vehicle, max(day, today), interval.service_type, "service", text,
                                          basis == "km", price, price_note if price is not None else "cena neznámá",
                                          overdue, url))
                # další opakování v horizontu
                at_km = self._km_on(max(day, today), usage, today)
                by_date = add_months(max(day, today), months) if months else None
                if km_step and at_km is not None:
                    due_km = int(max(at_km, due_km or 0) + km_step) if basis == "km" else int(at_km + km_step)
                    by_km = self._date_for_km(due_km, usage, today)
                else:
                    by_km = None
        return items

    def _reminder_items(self, vehicles, usages, today, end):
        ids = [v.id for v in vehicles]
        by_id = {v.id: v for v in vehicles}
        linked = {rid for (rid,) in self.session.query(Expense.reminder_id)
                  .filter(Expense.vehicle_id.in_(ids), Expense.reminder_id.isnot(None))} if ids else set()
        items = []
        for r in ReminderService(self.session).list_for_vehicles(ids):
            if r.id in linked:
                continue  # konec platnosti výdaje - počítá se u obnovy platností (s cenou)
            vehicle, usage = by_id[r.vehicle_id], usages[r.vehicle_id]
            due_date, due_km = r.due_date, r.due_odometer if vehicle.has_odometer else None
            for _ in range(24):
                by_km = self._date_for_km(due_km, usage, today) if due_km is not None else None
                candidates = [(d, "date") for d in (due_date,) if d] + [(d, "km") for d in (by_km,) if d]
                if not candidates:
                    break
                day, basis = min(candidates)
                if day > end:
                    break
                text = "upomínka" if basis == "date" else f"upomínka – {_km(due_km)} (odhad podle nájezdu)"
                items.append(ForecastItem(vehicle, max(day, today), r.title, "service", text, basis == "km",
                                          None, "bez ceny", day < today, f"/reminders/{r.id}/edit"))
                if r.repeat in ("monthly", "yearly") and due_date:
                    due_date = shift_by_repeat(due_date, r.repeat)
                    while due_date <= today:
                        due_date = shift_by_repeat(due_date, r.repeat)
                elif r.repeat != REPEAT_NONE:
                    break  # denní / týdenní opakování by výhled zahltilo
                else:
                    due_date = None
                due_km = due_km + r.repeat_km if (r.repeat_km and due_km is not None) else None
                if due_date is None and due_km is None:
                    break
        return items

    def _validity_items(self, vehicles, today, end):
        service = ExpenseService(self.session)
        items = []
        for vehicle in vehicles:
            for category, expense, days_left, _ in service.current_validities(vehicle.id, today):
                start = expense.valid_from or expense.expense_date
                length = (expense.valid_until - start).days + 1
                if length < MIN_VALIDITY_DAYS or expense.valid_until < today - timedelta(days=STALE_VALIDITY_DAYS):
                    continue
                step = max(round(length / 30.44), 1)
                day = expense.valid_until + timedelta(days=1)
                cost = expense.own_cost
                for _ in range(12):
                    if day > end:
                        break
                    items.append(ForecastItem(vehicle, max(day, today), f"{category} – obnova", "expense",
                                              f"platnost do {expense.valid_until.day}. {expense.valid_until.month}. {expense.valid_until.year}" if day == expense.valid_until + timedelta(days=1)
                                              else f"každých {step} měs.", False, cost,
                                              "podle poslední ceny" if cost is not None else "cena neznámá",
                                              day < today, f"/expenses/{expense.id}"))
                    day = add_months(max(day, today), step)
        return items

    def _tire_items(self, user, vehicles, today, end):
        from services.tire_service import TireService, tire_stats
        ids = {v.id for v in vehicles}
        tires = [t for t in TireService(self.session).list_for_user(user, include_retired=False)
                 if t.open_mount is not None and t.open_mount.vehicle_id in ids]
        items = []
        for s in tire_stats(self.session, tires, today):
            months = s["remaining_months"]
            if s["remaining_km"] == 0:
                day = today
            elif months is not None:
                day = today + timedelta(days=round(months * 30.44))
            else:
                continue
            if day > end:
                continue
            tire = s["tire"]
            items.append(ForecastItem(s["mount"].vehicle, day, f"Pneumatiky {tire.name}", "tires",
                                      "konec vzorku (odhad podle opotřebení)", True, tire.price_local,
                                      "podle ceny současných" if tire.price_local is not None else "cena neznámá",
                                      s["remaining_km"] == 0, f"/tires/{tire.id}"))
        return items

    # ------------------------------------------------------------------
    # Celek
    # ------------------------------------------------------------------

    def forecast(self, user, vehicles, all_vehicle_ids=None, today=None):
        today = today or date.today()
        end = month_end(add_months(date(today.year, today.month, 1), HORIZON_MONTHS - 1))
        vehicles = [v for v in vehicles if v.in_use]
        usages = {v.id: self.usage(v, today) for v in vehicles}
        all_ids = all_vehicle_ids or [v.id for v in vehicles]

        items = (self._interval_items(vehicles, usages, all_ids, today, end)
                 + self._reminder_items(vehicles, usages, today, end)
                 + self._validity_items(vehicles, today, end)
                 + self._tire_items(user, vehicles, today, end))
        items.sort(key=lambda i: (i.day, not i.overdue, i.vehicle.short_name.lower(), i.title.lower()))

        months, index = [], {}
        current = date(today.year, today.month, 1)
        for _ in range(HORIZON_MONTHS):
            index[(current.year, current.month)] = len(months)
            months.append({"start": current, "label": f"{MONTH_NAMES[current.month - 1]} {current.year}",
                           "short": f"{current.month}/{current.year % 100:02d}",
                           "key": f"{current.year}-{current.month:02d}",
                           "fuel": ZERO, "km": 0, "service": ZERO, "expense": ZERO,
                           "unknown": 0, "items": []})
            current = add_months(current, 1)
        for month in months:
            first = max(month["start"], today)
            days = (month_end(month["start"]) - first).days + 1
            for vehicle in vehicles:
                u = usages[vehicle.id]
                if u["km_per_day"]:
                    km = u["km_per_day"] * days
                    month["km"] += km
                    if u["fuel_per_km"] is not None:
                        month["fuel"] += u["fuel_per_km"] * Decimal(str(km))
                if u["fuel_per_km"] is None and u["fuel_per_month"] is not None:
                    month["fuel"] += u["fuel_per_month"] * Decimal(days) / Decimal(calendar.monthrange(
                        month["start"].year, month["start"].month)[1])
        for item in items:
            month = months[index[(item.day.year, item.day.month)]]
            month["items"].append(item)
            if item.cost is None:
                month["unknown"] += 1
            else:
                month["expense" if item.group == "tires" else item.group] += item.cost
        for month in months:
            month["km"] = round(month["km"])
            month["total"] = month["fuel"] + month["service"] + month["expense"]

        totals = {key: sum((m[key] for m in months), ZERO) for key in ("fuel", "service", "expense", "total")}
        totals["km"] = sum(m["km"] for m in months)
        vehicle_rows = []
        for vehicle in vehicles:
            u = usages[vehicle.id]
            own = [i for i in items if i.vehicle.id == vehicle.id]
            fuel_year = ZERO
            if u["km_per_day"] and u["fuel_per_km"] is not None:
                fuel_year = u["fuel_per_km"] * Decimal(str(u["km_per_day"] * ((end - today).days + 1)))
            elif u["fuel_per_month"] is not None:
                fuel_year = u["fuel_per_month"] * Decimal(str(((end - today).days + 1) / 30.44))
            other = sum((i.cost for i in own if i.cost is not None), ZERO)
            vehicle_rows.append({
                "vehicle": vehicle, "km_per_month": round(u["km_per_day"] * 30.44) if u["km_per_day"] else None,
                "fuel_per_km": u["fuel_per_km"], "fuel_per_month": u["fuel_per_month"], "source": u["source"],
                "fuel": fuel_year, "other": other, "total": fuel_year + other, "count": len(own),
            })
        return {"today": today, "end": end, "months": months, "items": items, "totals": totals,
                "vehicles": vehicle_rows, "groups": GROUPS,
                "unknown": sum(1 for i in items if i.cost is None),
                "chart": {"monthly_labels": [m["key"] for m in months],
                          **{f"monthly_{key}": [float(round(m[key])) for m in months] for key in GROUPS},
                          "monthly_rental": []}}
