"""Výběr pumpy v okolí: vlastní pumpy (kde už se tankovalo) + stanice z Google Places.

Vlastní pumpa se s Googlem páruje jen přes Google Place ID (adresy se v různých zdrojích liší). U vlastní
pumpy se při výběru vyplní název a adresa tak, jak je uživatel zapisuje (aby se v Místech nerozdělila).
"""
import math

from models import FuelRecord
from models.fuel_record import guess_fuel_category
from services import google_places
from services.places import station_key

RADIUS_M = 3000
OWN_LIMIT = 20


def distance_m(lat1, lng1, lat2, lng2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def kind_for_fuel(fuel_name, fuel_types=()):
    """Elektřina -> nabíjecí stanice, jinak čerpací."""
    category = next((t.category for t in fuel_types if t.name == fuel_name and t.category), None)
    return "ev" if (category or guess_fuel_category(fuel_name)) == "Elektřina" else "fuel"


def own_stations(session, vehicle_ids, lat, lng, radius=RADIUS_M):
    """Pumpy z vlastních tankování se známou polohou v okruhu: {klíč: souhrn} (klíč = Place ID nebo adresa)."""
    if not vehicle_ids:
        return {}
    dlat = radius / 111000
    dlng = radius / (111000 * max(math.cos(math.radians(lat)), 0.01))
    rows = (session.query(FuelRecord)
            .filter(FuelRecord.vehicle_id.in_(list(vehicle_ids)), FuelRecord.station_lat.isnot(None),
                    FuelRecord.station_name.isnot(None),
                    FuelRecord.station_lat.between(lat - dlat, lat + dlat),
                    FuelRecord.station_lng.between(lng - dlng, lng + dlng))
            .order_by(FuelRecord.refuel_datetime).all())
    result = {}
    for r in rows:
        d = distance_m(lat, lng, float(r.station_lat), float(r.station_lng))
        if d > radius:
            continue
        key = r.station_place_id or station_key(r.station_name, r.station_address)
        s = result.setdefault(key, {"place_id": r.station_place_id, "count": 0})
        # nejnovější zápis určuje název a adresu (tak je uživatel píše teď)
        s.update(name=r.station_name, address=r.station_address or "", lat=float(r.station_lat),
                 lng=float(r.station_lng), distance=d, last_date=r.refuel_datetime.date(),
                 last_price=float(r.unit_price_local) if r.unit_price_local is not None else None, unit=r.unit)
        s["count"] += 1
    return result


def own_by_place_ids(session, vehicle_ids, place_ids):
    """Vlastní tankování u pump z Googlu (i bez uložené polohy): {Place ID: souhrn}."""
    if not vehicle_ids or not place_ids:
        return {}
    result = {}
    for r in (session.query(FuelRecord)
              .filter(FuelRecord.vehicle_id.in_(list(vehicle_ids)), FuelRecord.station_place_id.in_(list(place_ids)),
                      FuelRecord.station_name.isnot(None))
              .order_by(FuelRecord.refuel_datetime)):
        s = result.setdefault(r.station_place_id, {"count": 0})
        s.update(name=r.station_name, address=r.station_address or "", last_date=r.refuel_datetime.date(),
                 last_price=float(r.unit_price_local) if r.unit_price_local is not None else None, unit=r.unit)
        s["count"] += 1
    return result


def nearby(session, vehicle_ids, lat, lng, kind="fuel", api_key=None):
    """(seznam stanic seřazený podle vzdálenosti, chybová hláška Googlu nebo None).

    Položka: {place_id, name, address, lat, lng, distance, mine: {count, last_date, last_price, unit} | None}.
    """
    error = None
    google = []
    if api_key:
        try:
            google = google_places.nearby(api_key, lat, lng, kind, RADIUS_M)
        except google_places.PlacesError as e:
            error = str(e)
    own = own_stations(session, vehicle_ids, lat, lng)
    by_place = own_by_place_ids(session, vehicle_ids, [g["place_id"] for g in google])
    items, seen = [], set()
    for g in google:
        mine = by_place.get(g["place_id"])
        item = {**g, "distance": distance_m(lat, lng, g["lat"], g["lng"]), "mine": None}
        if mine:
            # vlastní pumpa: název a adresa tak, jak je uživatel zapisuje
            item.update(name=mine["name"], address=mine["address"] or g["address"], google_name=g["name"])
            item["mine"] = {k: mine[k] for k in ("count", "last_date", "last_price", "unit")}
        items.append(item)
        seen.add(g["place_id"])
    for key, s in own.items():
        if s["place_id"] and s["place_id"] in seen:
            continue
        items.append({"place_id": s["place_id"], "name": s["name"], "address": s["address"], "lat": s["lat"],
                      "lng": s["lng"], "distance": s["distance"],
                      "mine": {k: s[k] for k in ("count", "last_date", "last_price", "unit")}})
    items.sort(key=lambda i: i["distance"])  # u stojanu je nejbližší pumpa ta pravá; vlastní mají štítek
    return items[:OWN_LIMIT + 20], error


def to_json(items):
    out = []
    for i in items:
        mine = i.get("mine")
        out.append({
            "place_id": i.get("place_id"), "name": i["name"], "address": i.get("address") or "",
            "lat": round(i["lat"], 6), "lng": round(i["lng"], 6), "distance": int(round(i["distance"])),
            "google_name": i.get("google_name"),
            "mine": None if not mine else {
                "count": mine["count"], "last_date": mine["last_date"].isoformat(),
                "last_price": mine["last_price"], "unit": mine["unit"]},
        })
    return out
