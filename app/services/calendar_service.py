"""Kalendář termínů (iCalendar / .ics) pro odběr v Google, Apple nebo Outlook kalendáři.

Každý uživatel má vlastní tajnou adresu (/calendar/<klíč>.ics) se všemi vozidly, která v evidenci vidí
(vlastní i sdílená, jen v provozu). Obsahuje jen pevné termíny - žádné odhady podle km:
servisní intervaly podle času, upomínky s datem, konce platností (dálniční známka, pojištění…) a vrácení
půjčeného vozidla. Klíč se ukládá kvůli opakovanému zobrazení adresy; novým vygenerováním přestane
stará adresa platit.
"""
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from models import Expense, User, VehicleRental
from services.maintenance_service import ExpenseService, ReminderService, ServiceIntervalService
from services.vehicle_service import VehicleService

TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{30,64}$")
PAST_DAYS = 90  # starší termíny už v kalendáři nejsou


def generate_token(session, user):
    user.calendar_token = secrets.token_urlsafe(32)
    session.commit()
    return user.calendar_token


def revoke_token(session, user):
    user.calendar_token = None
    session.commit()


def user_for_token(session, token):
    if not token or not TOKEN_RE.match(token):
        return None
    user = session.query(User).filter(User.calendar_token == token).first()
    return user if user is not None and user.is_active else None


def _dt(value):
    return f"{value.day}. {value.month}. {value.year}"


def _escape(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line):
    """Řádky delší než 75 bajtů se zalomí (RFC 5545), bez rozdělení znaku UTF-8."""
    out, current = [], ""
    for ch in line:
        if len((current + ch).encode("utf-8")) > (75 if not out else 74):
            out.append(current)
            current = ch
        else:
            current += ch
    out.append(current)
    return "\r\n ".join(out)


def collect_events(session, user, today=None):
    """[(uid, den, název, popis, upozornit dní předem)] - jen pevné termíny vozidel uživatele."""
    today = today or date.today()
    since = today - timedelta(days=PAST_DAYS)
    vehicles = [v for v in VehicleService(session).get_vehicles_for_user(user) if v.in_use]
    ids = [v.id for v in vehicles]
    events = []

    intervals = ServiceIntervalService(session)
    for interval in intervals.effective_for_vehicles(vehicles):
        if not interval.interval_months:
            continue
        status = intervals.get_status(interval, None, today)  # jen čas - km by byl odhad
        if status.due_date and status.due_date >= since:
            v = interval.vehicle
            key = f"{v.id}-{interval.service_type.lower()}"
            text = f"Pravidelný servis každých {interval.interval_months} měsíců"
            if interval.interval_km:
                text += f" nebo {interval.interval_km:,} km (podle km může přijít dřív)".replace(",", " ")
            if status.last_date:
                text += f". Naposledy {_dt(status.last_date)}."
            events.append((f"interval-{key}", status.due_date, f"{interval.service_type} – {v.short_name}",
                           text, 7))

    expense_reminders = {r for (r,) in session.query(Expense.reminder_id)
                         .filter(Expense.vehicle_id.in_(ids), Expense.reminder_id.isnot(None))} if ids else set()
    for r in ReminderService(session).list_for_vehicles(ids):
        if r.id in expense_reminders or not r.due_date or r.due_date < since:
            continue  # konec platnosti výdaje je v kalendáři zvlášť
        text = r.note or ""
        if r.due_odometer is not None:
            text = (f"Nebo při {r.due_odometer:,} km. ".replace(",", " ") + text).strip()
        events.append((f"reminder-{r.id}", r.due_date, f"{r.title} – {r.vehicle.short_name}", text,
                       r.notify_days_before))

    expenses = ExpenseService(session)
    for v in vehicles:
        for category, expense, _, _ in expenses.current_validities(v.id, today):
            if expense.valid_until < since:
                continue
            length = (expense.valid_until - (expense.valid_from or expense.expense_date)).days + 1
            notify = 14 if length > 60 else (3 if length > 7 else 0)
            events.append((f"validity-{expense.id}", expense.valid_until,
                           f"{category} – konec platnosti – {v.short_name}",
                           f"Platí do {_dt(expense.valid_until)} včetně.", notify))

    if ids:
        for rental in (session.query(VehicleRental)
                       .filter(VehicleRental.vehicle_id.in_(ids), VehicleRental.date_to.isnot(None),
                               VehicleRental.date_to >= today)):
            events.append((f"rental-{rental.id}", rental.date_to, f"Vrácení – {rental.vehicle.short_name}",
                           f"Vrácení půjčeného vozidla{' v ' + rental.time_to.strftime('%H:%M') if rental.time_to else ''}.",
                           1))
    return sorted(events, key=lambda e: (e[1], e[2]))


def build_ics(session, user, base_url="", today=None):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Simple Fleet Manager//CS", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{_escape('Vozidla – termíny')}",
             "X-WR-TIMEZONE:Europe/Prague", "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
             "X-PUBLISHED-TTL:PT6H"]
    for uid, day, title, text, notify in collect_events(session, user, today):
        lines += ["BEGIN:VEVENT", f"UID:{uid}-u{user.id}@fleet", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_escape(title)}", "TRANSP:TRANSPARENT"]
        if text:
            lines.append(f"DESCRIPTION:{_escape(text)}")
        if base_url:
            lines.append(f"URL:{base_url}")
        # upozornění v 9:00 tolik dní předem, kolik má upomínka (den termínu začíná o půlnoci)
        hours = (notify or 0) * 24 - 9
        trigger = f"-PT{hours}H" if hours > 0 else f"PT{-hours}H"
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(title)}", f"TRIGGER:{trigger}",
                  "END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
