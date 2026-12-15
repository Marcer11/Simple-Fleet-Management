"""Automatické doplnění pumpy u tankování z aplikace Timeline.

Nové tankování bez názvu nebo adresy pumpy (zapsané uživatelem s klíčem Timeline) se označí
(`station_lookup_since`). Jednou denně se pro označená tankování zkusí pumpu v Timeline dohledat
a doplní se chybějící název / adresa. Co se nepodaří do týdne, už se nezkouší a ukáže se v kontrole dat.

Klíč i odpověď Timeline jsou osobní údaje (poloha) - neloguje se nic kromě počtů.
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import and_, or_

from models import FuelRecord, User, Vehicle
from services import timeline
from services.places import place_key
from services.stations import station_brand

log = logging.getLogger(__name__)

LOOKUP_DAYS = 7          # jak dlouho se pumpa zkouší dohledat
RUN_HOUR = 4             # denní běh ve 4:xx (místní čas serveru)


def needs_station(record):
    return not (record.station_name or "").strip() or not (record.station_address or "").strip()


def mark_if_needed(session, record, user_id, now=None):
    """Při zápisu nového tankování: označí ho k dohledání, pokud pumpa chybí a zapisující má klíč Timeline."""
    if not timeline.is_enabled() or not user_id or not needs_station(record):
        return
    user = session.get(User, user_id)
    if user is not None and user.timeline_api_key:
        record.station_lookup_since = now or datetime.now()


def clear_if_complete(record):
    """Po ruční úpravě: s vyplněnou pumpou už není co dohledávat."""
    if record.station_lookup_since is not None and not needs_station(record):
        record.station_lookup_since = None


def is_overdue(record, now=None):
    """Pumpa se ani za týden nedohledala (pro kontrolu dat)."""
    return (record.station_lookup_since is not None and needs_station(record)
            and (now or datetime.now()) - record.station_lookup_since >= timedelta(days=LOOKUP_DAYS))


def run(session, now=None):
    """Jeden průchod: {'filled': n, 'pending': n, 'skipped': n}. Chyby Timeline nic nerozbijí - zkusí se zítra."""
    now = now or datetime.now()
    stats = {"filled": 0, "pending": 0, "skipped": 0}
    if not timeline.is_enabled():
        return stats
    records = (session.query(FuelRecord)
               .filter(FuelRecord.station_lookup_since.isnot(None),
                       FuelRecord.station_lookup_since > now - timedelta(days=LOOKUP_DAYS))
               .order_by(FuelRecord.created_by_id, FuelRecord.refuel_datetime).all())
    bad_keys = set()
    for record in records:
        if not needs_station(record):
            record.station_lookup_since = None
            continue
        user = record.created_by
        key = user.timeline_api_key if user is not None and user.is_active else None
        if not key or key in bad_keys:
            stats["skipped"] += 1
            continue
        try:
            stop = timeline.find_fuel_stop(key, record.refuel_datetime)
        except timeline.TimelineError as e:
            if e.kind == "unavailable":
                break  # Timeline neběží - zkusí se zítra
            bad_keys.add(key)  # neplatný klíč / dotaz - další tankování uživatele dnes nezkoušet
            stats["skipped"] += 1
            continue
        if not stop:
            stats["pending"] += 1
            continue
        if not (record.station_name or "").strip():
            record.station_name = stop["name"]
        if not (record.station_address or "").strip() and stop.get("address"):
            record.station_address = stop["address"]
        if not record.station_place_id:
            from services.fuel_record_service import clean_place
            place_id, lat, lng = clean_place(stop.get("place_id"), stop.get("lat"), stop.get("lng"))
            record.station_place_id = place_id
            if lat is not None and record.station_lat is None:
                record.station_lat, record.station_lng = lat, lng
        record.station_lookup_since = None  # co Timeline zná, je doplněné
        stats["filled"] += 1
    session.commit()
    return stats


# ----------------------------------------------------------------------
# Doplnění Google Place ID ke starším tankováním (tlačítko v Nastavení, po dávkách)
# ----------------------------------------------------------------------

BACKFILL_SECONDS = 20     # jedna dávka (jedno kliknutí) - aby požadavek nevypršel
BACKFILL_LIMIT = 300


def backfill_query(session, user):
    """Tankování s pumpou bez Place ID, která zapsal uživatel (u starých bez autora: jeho vozidla) a ještě
    se nezkoušela. Klíč Timeline zná jen polohu svého majitele - cizí tankování se nezkouší."""
    return (session.query(FuelRecord).join(Vehicle, Vehicle.id == FuelRecord.vehicle_id)
            .filter(FuelRecord.station_name.isnot(None), FuelRecord.station_place_id.is_(None),
                    FuelRecord.station_place_checked_at.is_(None),
                    or_(FuelRecord.created_by_id == user.id,
                        and_(FuelRecord.created_by_id.is_(None), Vehicle.owner_id == user.id))))


def names_match(ours, theirs):
    """Pumpa z Timeline je ta zapsaná: názvy se překrývají nebo mají stejnou značku."""
    a, b = place_key(ours), place_key(theirs)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    return station_brand(ours).lower() == station_brand(theirs).lower()


def backfill_place_ids(session, user, seconds=BACKFILL_SECONDS, limit=BACKFILL_LIMIT):
    """Jedna dávka: {'filled', 'no_google', 'other', 'not_found', 'remaining', 'error'}.

    Spáruje se jen pumpa se shodným názvem / značkou; ostatní se označí jako prověřené (už se nezkouší).
    """
    stats = {"filled": 0, "no_google": 0, "other": 0, "not_found": 0, "remaining": 0, "error": None}
    key = user.timeline_api_key
    if not timeline.is_enabled() or not key:
        stats["error"] = "Nejdřív si uložte API klíč Timeline."
        return stats
    deadline = time.monotonic() + seconds
    now = datetime.now()
    for record in backfill_query(session, user).order_by(FuelRecord.refuel_datetime.desc()).limit(limit).all():
        if time.monotonic() > deadline:
            break
        try:
            stop = timeline.find_fuel_stop(key, record.refuel_datetime)
        except timeline.TimelineError as e:
            stats["error"] = str(e)
            break
        if stop and not stop.get("google_field"):
            stats["error"] = "Timeline zatím nevrací Google Place ID (pole google_place_id) – nic se neoznačilo."
            break
        if stop is None:
            stats["not_found"] += 1
        elif names_match(record.station_name, stop["name"]):
            from services.fuel_record_service import clean_place
            place_id, lat, lng = clean_place(stop["place_id"], stop.get("lat"), stop.get("lng"))
            if lat is not None and record.station_lat is None:
                record.station_lat, record.station_lng = lat, lng
            if place_id:
                record.station_place_id = place_id
                stats["filled"] += 1
            else:
                stats["no_google"] += 1  # místo bez Google ID (ručně založené apod.) - aspoň souřadnice
        else:
            stats["other"] += 1  # v tu dobu u jiné pumpy - radši nepárovat
        record.station_place_checked_at = now
        if (stats["filled"] + stats["no_google"] + stats["other"] + stats["not_found"]) % 20 == 0:
            session.commit()
    session.commit()
    stats["remaining"] = backfill_query(session, user).count()
    return stats


def _seconds_until_next_run(now):
    target = now.replace(hour=RUN_HOUR, minute=15, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def _run_once():
    from services.db import SessionLocal
    session = SessionLocal()
    try:
        stats = run(session)
        log.info("Dohledání pump z Timeline: doplněno %d, čeká %d, přeskočeno %d",
                 stats["filled"], stats["pending"], stats["skipped"])
    except Exception as e:  # noqa: BLE001 - denní úloha nesmí shodit aplikaci
        session.rollback()
        log.error("Dohledání pump z Timeline selhalo (%s)", type(e).__name__)  # bez podrobností - osobní údaje
    finally:
        session.close()


async def daily_loop():
    """Úloha na pozadí webové aplikace - jednou denně ve 4:15."""
    while True:
        await asyncio.sleep(_seconds_until_next_run(datetime.now()))
        await asyncio.get_running_loop().run_in_executor(None, _run_once)
