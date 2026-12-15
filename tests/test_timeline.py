from datetime import date, datetime

import pytest
import requests

from services import config, timeline
from test_web import register, post, add_vehicle, add_fuel, app, db  # noqa: F401

KEY = "tl_" + "a1B2c3D4" * 5


class FakeResponse:
    def __init__(self, status, payload=None, bad_json=False):
        self.status_code = status
        self._payload = payload
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("not json")
        return self._payload


@pytest.fixture
def timeline_api(monkeypatch):
    """Podvržené Timeline API; `calls` zaznamenává dotazy."""
    monkeypatch.setattr(config, "TIMELINE_URL", "http://timeline.test")
    state = {"response": FakeResponse(200, {"found": False}), "calls": []}

    def fake_get(url, params=None, headers=None, timeout=None, allow_redirects=True):
        state["calls"].append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        response = state["response"]
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(timeline.requests, "get", fake_get)
    return state


FOUND = {"found": True, "name": "MOL Štěrboholská spojka", "address": "Štěrboholská spojka, 102 00 Praha 10",
         "city": "Praha", "country": "CZ", "type": "Čerpací stanice", "place_id": "x", "lat": None, "lng": None,
         "arrive": "2026-11-20T14:28:00", "leave": "2026-11-20T14:41:00", "minutes_off": 0}


def test_client(timeline_api):
    at = datetime(2026, 11, 20, 14, 35)
    timeline_api["response"] = FakeResponse(200, FOUND)
    stop = timeline.find_fuel_stop(KEY, at)
    assert stop["name"] == "MOL Štěrboholská spojka" and stop["address"].startswith("Štěrboholská")
    call = timeline_api["calls"][0]
    assert call["url"] == "http://timeline.test/api/fuel-stop"
    assert call["params"]["at"] == "2026-11-20T14:35"
    assert call["headers"]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in call["url"] and call["timeout"] == 5

    timeline_api["response"] = FakeResponse(200, {"found": False})
    assert timeline.find_fuel_stop(KEY, at) is None

    # prázdná adresa -> město a země
    timeline_api["response"] = FakeResponse(200, {**FOUND, "address": ""})
    assert timeline.find_fuel_stop(KEY, at)["address"] == "Praha, CZ"

    for response, kind in [(FakeResponse(401, {"error": "x"}), "auth"), (FakeResponse(400, {"error": "x"}), "request"),
                           (FakeResponse(500), "unavailable"), (FakeResponse(200, bad_json=True), "unavailable"),
                           (requests.Timeout(), "unavailable"), (requests.ConnectionError(), "unavailable")]:
        timeline_api["response"] = response
        with pytest.raises(timeline.TimelineError) as e:
            timeline.find_fuel_stop(KEY, at)
        assert e.value.kind == kind


def test_disabled_without_url(app, monkeypatch):
    monkeypatch.setattr(config, "TIMELINE_URL", "")
    client = register(app, "t@example.com")
    add_vehicle(client)
    assert "Načíst pumpu" not in client.get("/fuel-records/add").text
    assert 'name="timeline_api_key"' not in client.get("/profile").text
    assert client.get("/fuel-records/timeline-stop?date=2026-11-20&time=14:35").json()["status"] == "error"


def test_profile_key_and_lookup(app, db, timeline_api):
    from models import User

    client = register(app, "t@example.com")
    vid = add_vehicle(client)

    # bez klíče: bez tlačítka
    form = client.get("/fuel-records/add").text
    assert "Načíst pumpu" not in form
    assert client.get("/fuel-records/timeline-stop?date=2026-11-20&time=14:35").json()["status"] == "no_key"

    # neplatný tvar klíče
    r = post(client, "/profile", {"action": "timeline", "timeline_api_key": "spatny"})
    assert r.status_code == 400

    assert post(client, "/profile", {"action": "timeline", "timeline_api_key": KEY}).status_code == 303
    assert db.query(User).filter_by(email="t@example.com").one().timeline_api_key == KEY
    profile = client.get("/profile").text
    assert KEY not in profile and KEY[:5] + "…" + KEY[-4:] in profile  # jen maskovaně

    form = client.get("/fuel-records/add").text
    assert "Načíst pumpu" in form and KEY not in form

    timeline_api["response"] = FakeResponse(200, FOUND)
    r = client.get("/fuel-records/timeline-stop?date=2026-11-20&time=14:35")
    data = r.json()
    assert data["status"] == "found" and data["name"] == "MOL Štěrboholská spojka"
    assert r.headers["cache-control"] == "no-store" and KEY not in r.text

    timeline_api["response"] = FakeResponse(200, {"found": False})
    assert client.get("/fuel-records/timeline-stop?date=2026-11-20&time=14:35").json()["status"] == "not_found"

    timeline_api["response"] = FakeResponse(401, {"error": "revoked"})
    data = client.get("/fuel-records/timeline-stop?date=2026-11-20&time=14:35").json()
    assert data["status"] == "no_key" and "profilu" in data["message"]

    assert client.get("/fuel-records/timeline-stop?date=&time=").json()["status"] == "error"

    # adresa stanice se uloží s tankováním
    r = add_fuel(client, vid, date.today(), 1000, "40", station_name="MOL", station_address="Praha 10")
    assert r.status_code == 303
    from models import FuelRecord
    assert db.query(FuelRecord).one().station_address == "Praha 10"

    # odebrání klíče
    assert post(client, "/profile", {"action": "timeline_remove"}).status_code == 303
    db.expire_all()
    assert db.query(User).filter_by(email="t@example.com").one().timeline_api_key is None


def test_daily_station_lookup(app, db, timeline_api):
    from datetime import timedelta
    from models import FuelRecord
    from services import station_lookup
    from services.data_check import check_vehicles
    from models import Vehicle

    client = register(app, "auto@example.com")
    car = add_vehicle(client)
    today = date.today()
    # bez klíče Timeline se nic neoznačí
    assert add_fuel(client, car, today - timedelta(days=3), 1000, "40").status_code == 303
    assert db.query(FuelRecord).one().station_lookup_since is None

    assert post(client, "/profile", {"action": "timeline", "timeline_api_key": KEY}).status_code == 303
    assert add_fuel(client, car, today - timedelta(days=2), 1500, "40").status_code == 303            # bez pumpy
    assert add_fuel(client, car, today - timedelta(days=1), 2000, "40", station_name="Shell",
                    station_address="Brno").status_code == 303                                          # s pumpou
    assert add_fuel(client, car, today, 2500, "40", station_name="OMV").status_code == 303            # bez adresy
    first, missing, full, partial = db.query(FuelRecord).order_by(FuelRecord.odometer).all()
    assert first.station_lookup_since is None and full.station_lookup_since is None
    assert missing.station_lookup_since is not None and partial.station_lookup_since is not None
    assert "dohledá se z Timeline" in client.get(f"/fuel-records/{missing.id}").text

    # Timeline zatím nic neví -> zůstává ke zkoušení
    timeline_api["response"] = FakeResponse(200, {"found": False})
    assert station_lookup.run(db) == {"filled": 0, "pending": 2, "skipped": 0}
    # Timeline nedostupná -> nic se nerozbije
    timeline_api["response"] = requests.ConnectionError()
    station_lookup.run(db)
    # nalezeno -> doplní se jen chybějící údaje
    timeline_api["response"] = FakeResponse(200, FOUND)
    assert station_lookup.run(db)["filled"] == 2
    db.expire_all()
    assert (missing.station_name, missing.station_lookup_since) == ("MOL Štěrboholská spojka", None)
    assert missing.station_address.startswith("Štěrboholská")
    assert partial.station_name == "OMV" and partial.station_address.startswith("Štěrboholská")
    calls = len(timeline_api["calls"])
    station_lookup.run(db)
    assert len(timeline_api["calls"]) == calls  # hotové se už nezkouší

    # po týdnu bez úspěchu: už se nezkouší a je v kontrole dat
    assert add_fuel(client, car, today, 2600, "10").status_code == 303
    late = db.query(FuelRecord).filter_by(odometer=2600).one()
    late.station_lookup_since = datetime.now() - timedelta(days=8)
    db.commit()
    station_lookup.run(db)
    assert len(timeline_api["calls"]) == calls
    issues = [i for i in check_vehicles(db, [db.get(Vehicle, car)]) if i.category == "Pumpa nedohledána"]
    assert len(issues) == 1 and issues[0].url == f"/fuel-records/{late.id}"
    assert "nepodařilo dohledat" in client.get(f"/fuel-records/{late.id}").text
    # ruční doplnění pumpy označení zruší
    r = post(client, f"/fuel-records/{late.id}/edit", {
        "vehicle_id": car, "refuel_date": today.isoformat(), "refuel_time": "12:00", "odometer": 2600,
        "fuel_type": "Benzín", "volume_liters": "10", "unit_price": "40", "currency_code": "CZK", "full_tank": "on",
        "station_name": "Benzina", "station_address": "Praha"})
    assert r.status_code == 303, r.text[:500]
    db.expire_all()
    assert db.get(FuelRecord, late.id).station_lookup_since is None
    assert not [i for i in check_vehicles(db, [db.get(Vehicle, car)]) if i.category == "Pumpa nedohledána"]

    # neplatný klíč -> přeskočí se, nic nespadne
    assert add_fuel(client, car, today, 2700, "10").status_code == 303
    timeline_api["response"] = FakeResponse(401, {"error": "x"})
    assert station_lookup.run(db)["skipped"] == 1


def test_station_picker(app, db, monkeypatch, timeline_api):
    from datetime import timedelta
    from models import FuelRecord
    from services import google_places, station_lookup
    monkeypatch.setattr(config, "GOOGLE_PLACES_API_KEY", "gk-test")
    monkeypatch.setattr(config, "GOOGLE_MAPS_BROWSER_KEY", "")
    sent = []

    class GoogleResponse:
        status_code = 200

        def json(self):
            return {"places": [
                {"id": "ChIJ_mol_sterboholska_1", "displayName": {"text": "MOL"},
                 "formattedAddress": "Štěrboholská spojka 1, 102 00 Praha 10, Česko",
                 "location": {"latitude": 50.0700, "longitude": 14.5300}},
                {"id": "ChIJ_shell_novy_000001", "displayName": {"text": "Shell"},
                 "formattedAddress": "Kutnohorská 5, 109 00 Praha 10, Česko",
                 "location": {"latitude": 50.0600, "longitude": 14.5400}},
            ]}

    def fake_post(url, json=None, timeout=None, allow_redirects=True, headers=None):
        sent.append({"url": url, "json": json, "headers": headers})
        return GoogleResponse()

    monkeypatch.setattr(google_places.requests, "post", fake_post)

    client = register(app, "picker@example.com")
    car = add_vehicle(client)
    today = date.today()
    form = client.get("/fuel-records/add").text
    assert 'id="station-pick"' in form and 'name="station_place_id"' in form and "data-maps-key" not in form

    # tankování vybrané ze seznamu - uloží se Place ID a poloha; vlastní název pumpy
    r = add_fuel(client, car, today - timedelta(days=10), 1000, "40", station_name="MOL Štěrboholská",
                 station_address="Štěrboholská spojka, Praha", station_place_id="ChIJ_mol_sterboholska_1",
                 station_lat="50.0700", station_lng="14.5300")
    assert r.status_code == 303
    # neplatné Place ID / poloha se tiše zahodí
    add_fuel(client, car, today - timedelta(days=5), 1500, "40", station_name="X", station_place_id="<script>",
             station_lat="999", station_lng="1")
    mine, bad = db.query(FuelRecord).order_by(FuelRecord.odometer).all()
    assert mine.station_place_id == "ChIJ_mol_sterboholska_1" and float(mine.station_lat) == 50.07
    assert bad.station_place_id is None and bad.station_lat is None

    data = client.get("/fuel-records/nearby-stations?lat=50.0650&lng=14.5350&fuel=Benzín").json()
    assert data["status"] == "ok" and len(data["stations"]) == 2
    mol = next(s for s in data["stations"] if s["place_id"] == "ChIJ_mol_sterboholska_1")
    shell = next(s for s in data["stations"] if s["place_id"] == "ChIJ_shell_novy_000001")
    # vlastní pumpa: název a adresa tak, jak je uživatel píše; nová pumpa: z Googlu bez země
    assert (mol["name"], mol["address"], mol["mine"]["count"]) == ("MOL Štěrboholská", "Štěrboholská spojka, Praha", 1)
    assert shell["mine"] is None and shell["address"] == "Kutnohorská 5, 109 00 Praha 10"
    call = sent[-1]
    assert call["headers"]["X-Goog-Api-Key"] == "gk-test" and "gk-test" not in call["url"]
    assert call["json"]["includedTypes"] == ["gas_station"]
    # elektřina -> nabíjecí stanice
    client.get("/fuel-records/nearby-stations?lat=50.06&lng=14.53&fuel=Elektřina")
    assert sent[-1]["json"]["includedTypes"] == ["electric_vehicle_charging_station"]
    assert client.get("/fuel-records/nearby-stations?lat=abc&lng=1").json()["status"] == "error"

    # cizí uživatel nevidí moje pumpy
    other = register(app, "picker2@example.com")
    data = other.get("/fuel-records/nearby-stations?lat=50.0650&lng=14.5350").json()
    assert all(s["mine"] is None for s in data["stations"])

    # Google nedostupné -> aspoň vlastní pumpy (podle uložené polohy)
    def broken_post(*a, **k):
        raise requests.ConnectionError()
    monkeypatch.setattr(google_places.requests, "post", broken_post)
    data = client.get("/fuel-records/nearby-stations?lat=50.0650&lng=14.5350").json()
    assert data["status"] == "ok" and [s["name"] for s in data["stations"]] == ["MOL Štěrboholská"]
    assert data["warning"]

    # Place ID a poloha z Timeline (denní doplnění)
    assert post(client, "/profile", {"action": "timeline", "timeline_api_key": KEY}).status_code == 303
    add_fuel(client, car, today, 2000, "40")
    timeline_api["response"] = FakeResponse(200, {**FOUND, "google_place_id": "ChIJ_from_timeline_01",
                                                  "lat": 50.07, "lng": 14.53})
    station_lookup.run(db)
    db.expire_all()
    rec = db.query(FuelRecord).filter_by(odometer=2000).one()
    assert rec.station_place_id == "ChIJ_from_timeline_01" and float(rec.station_lng) == 14.53
