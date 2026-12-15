"""Google Places API (New) - čerpací / nabíjecí stanice v okolí (Nearby Search).

Klíč si uživatel uloží v Nastavení → Účet; zůstává na serveru a jde jen v hlavičce (nikdy v URL, nelogovat). Poloha uživatele je osobní údaj - neloguje se ani neukládá.
"""
import re

import requests

URL = "https://places.googleapis.com/v1/places:searchNearby"
TIMEOUT_SECONDS = 5
FIELDS = "places.id,places.displayName,places.formattedAddress,places.location"
TYPES = {"fuel": ["gas_station"], "ev": ["electric_vehicle_charging_station"]}
COUNTRY_SUFFIXES = (", Česko", ", Czechia", ", Česká republika", ", Czech Republic")


class PlacesError(Exception):
    pass


KEY_RE = re.compile(r"^AIza[0-9A-Za-z_\-]{35}$")


def is_valid_key(key):
    return bool(key) and bool(KEY_RE.match(key))


def short_address(address):
    """„Štěrboholská spojka 1, 102 00 Praha 10, Česko“ -> bez země (tak jako adresy z Timeline)."""
    address = (address or "").strip()
    for suffix in COUNTRY_SUFFIXES:
        if address.endswith(suffix):
            return address[: -len(suffix)].strip()
    return address


def nearby(api_key, lat, lng, kind="fuel", radius=3000, limit=20):
    """[{place_id, name, address, lat, lng}] seřazené podle vzdálenosti (klíč uživatele z Nastavení)."""
    if not api_key:
        raise PlacesError("Nemáte uložený klíč Google Places.")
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
            "X-Goog-Api-Key": api_key, "X-Goog-FieldMask": FIELDS,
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
