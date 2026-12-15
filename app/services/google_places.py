"""Google Places API (New) - čerpací / nabíjecí stanice v okolí (Nearby Search).

Klíč je jen na serveru a jde v hlavičce. Poloha uživatele je osobní údaj - neloguje se ani neukládá.
"""
import requests

from services import config

URL = "https://places.googleapis.com/v1/places:searchNearby"
TIMEOUT_SECONDS = 5
FIELDS = "places.id,places.displayName,places.formattedAddress,places.location"
TYPES = {"fuel": ["gas_station"], "ev": ["electric_vehicle_charging_station"]}
COUNTRY_SUFFIXES = (", Česko", ", Czechia", ", Česká republika", ", Czech Republic")


class PlacesError(Exception):
    pass


def is_enabled():
    return bool(config.GOOGLE_PLACES_API_KEY)


def short_address(address):
    """„Štěrboholská spojka 1, 102 00 Praha 10, Česko“ -> bez země (tak jako adresy z Timeline)."""
    address = (address or "").strip()
    for suffix in COUNTRY_SUFFIXES:
        if address.endswith(suffix):
            return address[: -len(suffix)].strip()
    return address


def nearby(lat, lng, kind="fuel", radius=3000, limit=20):
    """[{place_id, name, address, lat, lng}] seřazené podle vzdálenosti."""
    if not is_enabled():
        raise PlacesError("Google Places není nastavené.")
    body = {
        "includedTypes": TYPES.get(kind, TYPES["fuel"]),
        "maxResultCount": max(1, min(int(limit), 20)),
        "rankPreference": "DISTANCE",
        "languageCode": "cs",
        "regionCode": "CZ",
        "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": float(radius)}},
    }
    try:
        response = requests.post(URL, json=body, timeout=TIMEOUT_SECONDS, allow_redirects=False, headers={
            "X-Goog-Api-Key": config.GOOGLE_PLACES_API_KEY, "X-Goog-FieldMask": FIELDS,
            "Accept": "application/json"})
    except requests.RequestException:
        raise PlacesError("Google Places teď není dostupné.") from None
    if response.status_code in (401, 403):
        raise PlacesError("Google Places odmítlo klíč (zkontrolujte API klíč a povolené API).")
    if response.status_code != 200:
        raise PlacesError("Google Places teď není dostupné.")
    try:
        places = response.json().get("places") or []
    except (ValueError, AttributeError):
        raise PlacesError("Google Places vrátilo neplatnou odpověď.") from None
    result = []
    for p in places:
        if not isinstance(p, dict):
            continue
        loc = p.get("location") or {}
        name = ((p.get("displayName") or {}).get("text") or "").strip()
        if not p.get("id") or not name or "latitude" not in loc or "longitude" not in loc:
            continue
        result.append({"place_id": str(p["id"])[:255], "name": name[:100],
                       "address": short_address(p.get("formattedAddress"))[:200],
                       "lat": float(loc["latitude"]), "lng": float(loc["longitude"])})
    return result
