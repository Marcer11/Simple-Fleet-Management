"""Bodové konto řidiče: zápisy bodů, ruční odečty a automatické odečty podle pravidel uživatele.

Pravidla (výchozí podle zákona, u uživatele měnitelná): po N měsících od posledního zápisu bodů bez dalšího
zápisu se odečte D bodů, a dál vždy po N měsících, dokud nějaké body zbývají; dosažením maxima řidič přichází
o řidičské oprávnění. Školení bezpečné jízdy (odečet na žádost) se zapisuje jako ruční odečet.
"""
from dataclasses import dataclass
from datetime import date

from models import Expense, PointEntry
from models.points import (
    DEFAULT_DEDUCT_MONTHS, DEFAULT_DEDUCT_POINTS, DEFAULT_POINTS_MAX, DEFAULT_TRAINING_POINTS,
)
from services.errors import NotFoundError, ValidationError
from services.maintenance_service import add_months

FINE_CATEGORY = "Pokuta"
TRAINING_TEXT = "Školení bezpečné jízdy"


def is_fine(category):
    return (category or "").strip().lower() == FINE_CATEGORY.lower()


@dataclass
class PointRules:
    max_points: int = DEFAULT_POINTS_MAX
    deduct_months: int = DEFAULT_DEDUCT_MONTHS
    deduct_points: int = DEFAULT_DEDUCT_POINTS
    training_points: int = DEFAULT_TRAINING_POINTS

    @property
    def is_default(self):
        return self == PointRules()


def rules_for(user):
    def pick(value, default):
        return default if value is None else value
    return PointRules(pick(user.points_max, DEFAULT_POINTS_MAX),
                      pick(user.points_deduct_months, DEFAULT_DEDUCT_MONTHS),
                      pick(user.points_deduct_amount, DEFAULT_DEDUCT_POINTS),
                      pick(user.points_training, DEFAULT_TRAINING_POINTS))


@dataclass
class HistoryRow:
    day: date
    points: int            # změna (+ zápis, - odečet)
    balance: int           # stav po změně
    text: str
    entry: PointEntry = None  # None = automatický odečet


def compute(entries, rules, today=None):
    """Průběh konta: (řádky od nejstaršího, stav dnes, datum dalšího automatického odečtu nebo None)."""
    today = today or date.today()
    rows, balance, anchor = [], 0, None

    def auto_until(limit, inclusive):
        nonlocal balance, anchor
        while anchor is not None and balance > 0 and rules.deduct_months > 0 and rules.deduct_points > 0:
            due = add_months(anchor, rules.deduct_months)
            if due > limit or (due == limit and not inclusive):
                break
            change = min(rules.deduct_points, balance)
            balance -= change
            rows.append(HistoryRow(due, -change, balance,
                                   f"Automatický odečet – {rules.deduct_months} měsíců bez nových bodů"))
            anchor = due

    for entry in sorted(entries, key=lambda e: (e.record_date, e.id or 0)):
        auto_until(entry.record_date, inclusive=False)
        if entry.points > 0:
            balance += entry.points
            anchor = entry.record_date
            rows.append(HistoryRow(entry.record_date, entry.points, balance, entry.description or "Zápis bodů",
                                   entry))
        else:
            change = min(-entry.points, balance)
            balance -= change
            rows.append(HistoryRow(entry.record_date, -change, balance, entry.description or "Odečet bodů", entry))
    auto_until(today, inclusive=True)
    next_deduction = None
    if anchor is not None and balance > 0 and rules.deduct_months > 0 and rules.deduct_points > 0:
        next_deduction = add_months(anchor, rules.deduct_months)
    return rows, balance, next_deduction


class PointsService:
    def __init__(self, session):
        self.session = session

    def list_for_user(self, user):
        return (self.session.query(PointEntry).filter(PointEntry.user_id == user.id)
                .order_by(PointEntry.record_date, PointEntry.id).all())

    def get(self, user, entry_id):
        entry = self.session.get(PointEntry, entry_id)
        if entry is None or entry.user_id != user.id:
            raise NotFoundError("Záznam bodového konta nenalezen.")
        return entry

    def for_expense(self, user, expense_id):
        if not expense_id:
            return None
        return (self.session.query(PointEntry)
                .filter(PointEntry.user_id == user.id, PointEntry.expense_id == expense_id).first())

    def summary(self, user, today=None):
        rules = rules_for(user)
        entries = self.list_for_user(user)
        rows, balance, next_deduction = compute(entries, rules, today)
        today = today or date.today()
        trained_this_year = any(e.points < 0 and e.record_date.year == today.year
                                and (e.description or "").startswith(TRAINING_TEXT) for e in entries)
        has_six = any(e.points >= 6 for e in entries)
        return {
            "rules": rules, "rows": list(reversed(rows)), "balance": balance, "next_deduction": next_deduction,
            "remaining": max(rules.max_points - balance, 0), "reached_max": balance >= rules.max_points,
            "warning": rules.max_points - balance <= rules.deduct_points and balance > 0,
            "training_possible": 0 < balance <= rules.max_points - 2 and not trained_this_year and not has_six,
            "trained_this_year": trained_this_year,
        }

    def fine_expenses(self, user, vehicle_ids):
        """Pokuty (výdaje) z vozidel uživatele - k propojení se zápisem bodů."""
        if not vehicle_ids:
            return []
        return (self.session.query(Expense)
                .filter(Expense.vehicle_id.in_(vehicle_ids), Expense.category == FINE_CATEGORY)
                .order_by(Expense.expense_date.desc()).all())

    def _validate(self, user, data, vehicle_ids):
        if not data.get("record_date"):
            raise ValidationError("Datum zápisu je povinné.")
        points = data.get("points")
        if not points:
            raise ValidationError("Zadejte počet bodů.")
        if abs(points) > 50:
            raise ValidationError("Počet bodů je mimo rozsah.")
        offense = data.get("offense_date") or None
        if offense and offense > data["record_date"]:
            raise ValidationError("Přestupek nemůže být až po zápisu bodů.")
        expense_id = data.get("expense_id") or None
        if expense_id is not None:
            expense = self.session.get(Expense, expense_id)
            if expense is None or expense.vehicle_id not in vehicle_ids:
                raise ValidationError("Vybraná pokuta neexistuje.")
            other = self.for_expense(user, expense_id)
            if other is not None and other.id != data.get("_id"):
                raise ValidationError("K této pokutě už body zapsané máte.")
        description = (data.get("description") or "").strip() or None
        if description and len(description) > 200:
            raise ValidationError("Popis může mít nejvýše 200 znaků.")
        return {"record_date": data["record_date"], "offense_date": offense, "points": points,
                "description": description, "note": (data.get("note") or "").strip() or None,
                "expense_id": expense_id}

    def create(self, user, data, vehicle_ids=()):
        entry = PointEntry(user_id=user.id, **self._validate(user, data, set(vehicle_ids)))
        self.session.add(entry)
        self.session.commit()
        return entry

    def update(self, user, entry, data, vehicle_ids=()):
        for key, value in self._validate(user, {**data, "_id": entry.id}, set(vehicle_ids)).items():
            setattr(entry, key, value)
        self.session.commit()
        return entry

    def delete(self, entry):
        self.session.delete(entry)
        self.session.commit()

    def sync_fine(self, user, expense, points):
        """Body zadané přímo u výdaje „Pokuta“: vytvoří / upraví / smaže zápis uživatele u této pokuty."""
        entry = self.for_expense(user, expense.id)
        if not points or not is_fine(expense.category):
            if entry is not None:
                self.session.delete(entry)
                self.session.commit()
            return None
        if points < 0 or points > 50:
            raise ValidationError("Body: zadejte kladné číslo.")
        description = expense.description or f"Pokuta – {expense.vehicle.short_name}"
        if entry is None:
            entry = PointEntry(user_id=user.id, expense_id=expense.id, record_date=expense.expense_date,
                               offense_date=expense.expense_date, points=points, description=description[:200])
            self.session.add(entry)
        else:
            entry.points = points
        self.session.commit()
        return entry

    def save_rules(self, user, data):
        values = {}
        for key, label, low, high in (("points_max", "Hranice bodů", 1, 100),
                                      ("points_deduct_months", "Odečet po měsících", 0, 120),
                                      ("points_deduct_amount", "Automatický odečet bodů", 0, 50),
                                      ("points_training", "Odečet za školení", 0, 50)):
            value = data.get(key)
            if value is None:
                raise ValidationError(f"{label}: povinná položka.")
            if not low <= value <= high:
                raise ValidationError(f"{label}: hodnota musí být {low}–{high}.")
            values[key] = value
        defaults = {"points_max": DEFAULT_POINTS_MAX, "points_deduct_months": DEFAULT_DEDUCT_MONTHS,
                    "points_deduct_amount": DEFAULT_DEDUCT_POINTS, "points_training": DEFAULT_TRAINING_POINTS}
        for key, value in values.items():
            setattr(user, key, None if value == defaults[key] else value)
        self.session.commit()
