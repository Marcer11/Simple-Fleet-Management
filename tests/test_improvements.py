"""Kalendář, výhled na 12 měsíců, kontrola dat, hledání, přílohy a bodové konto."""
import io
import os
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from models import Attachment, DataCheckDismissal, Expense, FuelRecord, PointEntry, ServiceRecord, User, Vehicle
from services.data_check import check_vehicles
from services import config
from services.points_service import PointRules, compute
from test_tires import add_tire
from test_web import register, post, add_vehicle, add_fuel, csrf, app, db  # noqa: F401


@pytest.fixture(autouse=True)
def attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", str(tmp_path / "att"))
    return tmp_path / "att"


def _jpeg(width=4000, height=3000, gps=True):
    from PIL import Image
    img = Image.new("RGB", (width, height), (200, 120, 40))
    exif = Image.Exif()
    exif[0x010F] = "Telefon"  # výrobce
    if gps:
        exif[0x8825] = {1: "N", 2: (50.0, 5.0, 0.0), 3: "E", 4: (14.0, 25.0, 0.0)}
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif, quality=90)
    return out.getvalue()


def upload(client, parent_type, parent_id, files, description="", back="/"):
    return client.post("/attachments/upload", data={"csrf_token": csrf(client, "/profile"), "parent_type": parent_type,
                                                    "parent_id": str(parent_id), "description": description,
                                                    "back": back},
                       files=[("attachments", f) for f in files], follow_redirects=False)


# ----------------------------------------------------------------------
# Přílohy
# ----------------------------------------------------------------------

def test_attachments_resize_strip_exif_and_access(app, db, attachments_dir):
    from PIL import Image
    owner = register(app, "att@example.com")
    car = add_vehicle(owner, license_plate="1AB2345")
    add_fuel(owner, car, date.today() - timedelta(days=2), 1000, "40")
    fuel = db.query(FuelRecord).one()

    r = upload(owner, "fuel", fuel.id, [("uctenka.jpg", _jpeg(), "image/jpeg"),
                                        ("faktura.pdf", b"%PDF-1.4\n%test\n", "application/pdf")],
               "Účtenka", f"/fuel-records/{fuel.id}")
    assert r.status_code == 303 and r.headers["location"] == f"/fuel-records/{fuel.id}#attachments"
    photo, pdf = db.query(Attachment).order_by(Attachment.id).all()
    assert (photo.parent_type, photo.vehicle_id, photo.description) == ("fuel", car, "Účtenka")
    assert photo.has_thumb and not pdf.has_thumb and pdf.content_type == "application/pdf"
    with Image.open(os.path.join(attachments_dir, photo.stored_name[:2], photo.stored_name)) as stored:
        assert max(stored.size) == 2560 and not stored.getexif()  # zmenšeno a bez EXIF / polohy

    detail = owner.get(f"/fuel-records/{fuel.id}").text
    assert "Přílohy" in detail and f"/attachments/{photo.id}/thumb" in detail
    r = owner.get(f"/attachments/{photo.id}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and "private" in r.headers["cache-control"]
    assert owner.get(f"/attachments/{pdf.id}?download=1").headers["content-disposition"].startswith("attachment;")

    # cizí uživatel přílohu neuvidí, nepřihlášený je přesměrován na přihlášení
    stranger = register(app, "cizi@example.com")
    assert stranger.get(f"/attachments/{photo.id}").status_code == 404
    assert upload(stranger, "fuel", fuel.id, [("x.pdf", b"%PDF-1.4", "application/pdf")]).status_code == 404
    assert TestClient(app).get(f"/attachments/{photo.id}", follow_redirects=False).status_code == 303

    # sdílení jen pro čtení: vidí, ale nesmaže
    assert post(owner, f"/vehicles/{car}/sharing", {"email": "cizi@example.com", "role": "viewer"}).status_code == 303
    assert stranger.get(f"/attachments/{photo.id}/thumb").status_code == 200
    r = post(stranger, f"/attachments/{photo.id}/delete", {"back": "/"})
    assert r.status_code == 403

    # nepodporované formáty
    r = upload(owner, "fuel", fuel.id, [("foto.heic", b"\x00\x00\x00\x18ftypheic" + b"\x00" * 50, "image/heic")])
    assert r.status_code == 303
    assert "HEIC" in owner.get(f"/fuel-records/{fuel.id}").text
    r = upload(owner, "fuel", fuel.id, [("virus.exe", b"MZ\x90\x00" * 20, "application/octet-stream")])
    assert db.query(Attachment).count() == 2

    # smazáním záznamu zmizí přílohy i soubory
    paths = [os.path.join(attachments_dir, a.stored_name[:2], a.stored_name) for a in (photo, pdf)]
    assert all(os.path.exists(p) for p in paths)
    assert post(owner, f"/fuel-records/{fuel.id}/delete", {}).status_code == 303
    db.expire_all()
    assert db.query(Attachment).count() == 0
    assert not any(os.path.exists(p) for p in paths)


def test_attachments_in_forms_vehicle_and_tires(app, db, attachments_dir):
    client = register(app, "form-att@example.com")
    car = add_vehicle(client)
    # rovnou ve formuláři výdaje
    r = client.post("/expenses/add", data={"csrf_token": csrf(client, "/profile"), "vehicle_id": str(car),
                                           "expense_date": date.today().isoformat(), "category": "Mytí",
                                           "price_paid": "200", "currency_code": "CZK"},
                    files=[("attachments", ("myti.png", _png(), "image/png"))], follow_redirects=False)
    assert r.status_code == 303, r.text
    a = db.query(Attachment).one()
    assert a.parent_type == "expense" and a.content_type == "image/png"
    assert 'enctype="multipart/form-data"' in client.get("/expenses/add").text

    # vozidlo (TP, pojistka) a pneumatika
    assert upload(client, "vehicle", car, [("tp.pdf", b"%PDF-1.7 tp", "application/pdf")]).status_code == 303
    assert "tp.pdf" in client.get(f"/vehicles/{car}?tab=detail").text
    tire_id = add_tire(client, db).id
    assert upload(client, "tire", tire_id, [("dot.jpg", _jpeg(800, 600, gps=False), "image/jpeg")]).status_code == 303
    assert "dot.jpg" in client.get(f"/tires/{tire_id}").text
    other = register(app, "other-tires@example.com")
    tire_att = db.query(Attachment).filter_by(parent_type="tire").one()
    assert other.get(f"/attachments/{tire_att.id}").status_code == 404

    # smazání vozidla smaže i přílohy jeho záznamů
    assert post(client, f"/vehicles/{car}/delete", {}).status_code == 303
    db.expire_all()
    assert [x.parent_type for x in db.query(Attachment)] == ["tire"]


def _png():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(out, "PNG")
    return out.getvalue()


# ----------------------------------------------------------------------
# Bodové konto
# ----------------------------------------------------------------------

class _E:
    def __init__(self, day, points, id_=None):
        self.record_date, self.points, self.id, self.description = day, points, id_, None


def test_points_rules_and_automatic_deduction():
    rules = PointRules()
    entries = [_E(date(2024, 3, 1), 5, 1), _E(date(2024, 9, 1), 3, 2)]
    rows, balance, next_deduction = compute(entries, rules, today=date(2026, 1, 15))
    # 8 bodů; 12 měsíců od 1. 9. 2024 → 1. 9. 2025 −4; další až 1. 9. 2026
    assert balance == 4 and next_deduction == date(2026, 9, 1)
    assert [r.points for r in rows] == [5, 3, -4]
    # měnitelná pravidla: odečet po 6 měsících po 2 bodech
    rows, balance, nd = compute(entries, PointRules(12, 6, 2, 4), today=date(2026, 1, 15))
    assert balance == 4 and nd == date(2026, 3, 1)  # 8 → 1. 3. 2025 −2 → 1. 9. 2025 −2
    # ruční odečet (školení) nesmí jít pod nulu a neposouvá lhůtu
    rows, balance, nd = compute([_E(date(2025, 1, 1), 2, 1), _E(date(2025, 2, 1), -4, 2)], rules, date(2025, 3, 1))
    assert balance == 0 and nd is None


def test_points_page_and_fine_expense(app, db):
    client = register(app, "body@example.com")
    car = add_vehicle(client)
    r = post(client, "/expenses/add", {"vehicle_id": car, "expense_date": date.today().isoformat(),
                                       "category": "Pokuta", "description": "Rychlost v obci", "price_paid": "2500",
                                       "currency_code": "CZK", "points": "3"})
    assert r.status_code == 303, r.text
    entry = db.query(PointEntry).one()
    expense = db.query(Expense).one()
    assert (entry.points, entry.expense_id, entry.description) == (3, expense.id, "Rychlost v obci")
    assert 'value="3"' in client.get(f"/expenses/{expense.id}/edit").text

    page = client.get("/points").text
    assert "3 / 12" in page and "Rychlost v obci" in page
    assert 'href="/points/add"' in page and "<form" not in page.split("<main", 1)[-1]  # přehled jen pro čtení
    assert 'name="kind"' in client.get("/points/add").text
    assert 'value="deduct" selected' in client.get("/points/add?training=1").text
    assert "Rychlost v obci" in client.get(f"/points/{entry.id}/edit").text
    assert 'name="points_max"' in client.get("/point-rules").text
    # ruční zápis a odečet za školení
    r = post(client, "/points/add", {"kind": "add", "points": "2", "record_date": date.today().isoformat(),
                                     "description": "Telefon"})
    assert r.status_code == 303
    r = post(client, "/points/add", {"kind": "deduct", "points": "4", "record_date": date.today().isoformat(),
                                     "description": "Školení bezpečné jízdy"})
    assert r.status_code == 303
    assert "1 / 12" in client.get("/points").text
    # pravidla jdou změnit (např. po změně zákona)
    assert post(client, "/point-rules", {"points_max": "10", "points_deduct_months": "12",
                                          "points_deduct_amount": "3", "points_training": "3"}).status_code == 303
    assert "1 / 10" in client.get("/points").text
    db.expire_all()
    assert db.query(User).filter_by(email="body@example.com").one().points_max == 10

    # body jiného uživatele nejsou vidět a nejdou upravit
    other = register(app, "body2@example.com")
    assert "Rychlost v obci" not in other.get("/points").text
    assert other.get(f"/points/{entry.id}/edit").status_code == 404

    # zrušení bodů u výdaje (0) zápis smaže
    r = post(client, f"/expenses/{expense.id}/edit", {"vehicle_id": car, "expense_date": date.today().isoformat(),
                                                       "category": "Pokuta", "price_paid": "2500",
                                                       "currency_code": "CZK", "points": "0"})
    assert r.status_code == 303
    db.expire_all()
    assert db.query(PointEntry).filter(PointEntry.expense_id.isnot(None)).count() == 0


# ----------------------------------------------------------------------
# Kalendář
# ----------------------------------------------------------------------

def test_calendar_feed(app, db):
    client = register(app, "cal@example.com")
    car = add_vehicle(client, model="Fabia")
    today = date.today()
    assert post(client, "/services/add", {"vehicle_id": car, "service_date": (today - timedelta(days=300)).isoformat(),
                                          "service_type": "STK", "currency_code": "CZK"}).status_code == 303
    assert post(client, "/intervals/add", {"vehicle_id": car, "service_type": "STK", "interval_months": "24",
                                           "is_active": "on"}).status_code == 303
    assert post(client, "/intervals/add", {"vehicle_id": car, "service_type": "Olej", "interval_km": "15000",
                                           "start_odometer": "1000", "is_active": "on"}).status_code == 303
    assert post(client, "/reminders/add", {"vehicle_id": car, "title": "Lékárnička",
                                           "due_date": (today + timedelta(days=40)).isoformat(),
                                           "repeat": "none"}).status_code == 303
    assert post(client, "/expenses/add", {"vehicle_id": car, "expense_date": today.isoformat(),
                                          "category": "Dálniční známka", "vignette_variant": "year",
                                          "valid_from": today.isoformat(), "remind": "on", "price_paid": "2440",
                                          "currency_code": "CZK"}).status_code == 303

    assert "Vytvořit adresu kalendáře" in client.get("/profile").text
    assert post(client, "/profile", {"action": "calendar_generate"}).status_code == 303
    db.expire_all()
    token = db.query(User).filter_by(email="cal@example.com").one().calendar_token
    assert token and f"/calendar/{token}.ics" in client.get("/profile").text

    r = TestClient(app).get(f"/calendar/{token}.ics")  # bez přihlášení
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    ics = r.text
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.rstrip().endswith("END:VCALENDAR")
    assert "SUMMARY:STK – Škoda Fabia" in ics
    assert "Lékárnička" in ics and "Dálniční známka – konec platnosti" in ics
    assert "Olej" not in ics  # jen km = odhad, v kalendáři není
    assert ics.count("BEGIN:VEVENT") == 3
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert TestClient(app).head(f"/calendar/{token}.ics").status_code == 200

    assert TestClient(app).get("/calendar/neplatny-klic-1234567890123456789.ics").status_code == 404
    assert post(client, "/profile", {"action": "calendar_revoke"}).status_code == 303
    assert TestClient(app).get(f"/calendar/{token}.ics").status_code == 404


# ----------------------------------------------------------------------
# Výhled
# ----------------------------------------------------------------------

def test_forecast(app, db):
    client = register(app, "fc@example.com")
    car = add_vehicle(client, model="Superb")
    today = date.today()
    # 1 000 km měsíčně, 40 l á 40 Kč
    for i in range(7):
        add_fuel(client, car, today - timedelta(days=30 * (6 - i)), 10000 + i * 1000, "40")
    assert post(client, "/services/add", {"vehicle_id": car, "service_date": (today - timedelta(days=100)).isoformat(),
                                          "odometer": "13000", "service_type": "Výměna oleje",
                                          "price_paid": "3000", "currency_code": "CZK"}).status_code == 303
    assert post(client, "/intervals/add", {"vehicle_id": car, "service_type": "Výměna oleje", "interval_km": "5000",
                                           "is_active": "on"}).status_code == 303
    trailer = add_vehicle(client, brand="Agados", model="Handy", kind="trailer", trailer_type="Nákladní", axles="1")

    from services.forecast_service import ForecastService
    from services.vehicle_service import VehicleService
    user = db.query(User).filter_by(email="fc@example.com").one()
    vehicles = VehicleService(db).get_vehicles_for_user(user)
    f = ForecastService(db).forecast(user, vehicles, today=today)
    row = next(r for r in f["vehicles"] if r["vehicle"].id == car)
    assert 900 <= row["km_per_month"] <= 1100
    assert row["fuel_per_km"] is not None and 1.4 <= float(row["fuel_per_km"]) <= 1.8  # 1 600 Kč / 1 000 km
    oil = [i for i in f["items"] if i.title == "Výměna oleje"]
    # 16 000 km (≈ 3 měsíce), pak po dalších 5 000 km
    assert oil and oil[0].estimated and oil[0].cost == 3000
    assert 60 <= (oil[0].day - today).days <= 120
    assert len(oil) >= 2
    assert f["totals"]["fuel"] > 15000 and f["totals"]["service"] >= 6000
    assert next(r for r in f["vehicles"] if r["vehicle"].id == trailer)["fuel"] == 0

    page = client.get("/forecast").text
    assert "Výhled na 12 měsíců" in page and "Výměna oleje" in page and "chart-forecast" in page
    assert client.get(f"/forecast?vehicle_id={car}").status_code == 200
    # odhady nejsou ve statistikách ani v přehledu
    assert "Výhled" not in client.get("/stats").text.split("<main")[1]
    assert "odhad podle nájezdu" not in client.get(f"/vehicles/{car}").text


# ----------------------------------------------------------------------
# Kontrola dat a hledání
# ----------------------------------------------------------------------

def test_data_check(app, db):
    client = register(app, "check@example.com")
    car = add_vehicle(client, model="Kodiaq")
    today = date.today()
    add_fuel(client, car, today - timedelta(days=20), 5000, "40")
    add_fuel(client, car, today - timedelta(days=10), 5600, "40")
    # starší chybný zápis (před kontrolou tachometru) a záznam v budoucnosti - rovnou do databáze
    db.add(FuelRecord(vehicle_id=car, refuel_datetime=datetime.combine(today - timedelta(days=5), datetime.min.time()),
                      odometer=4000, fuel_type="Benzín", volume_liters=30, price_paid=1200, price_local=1200,
                      currency_code="CZK", full_tank=True))
    db.add(ServiceRecord(vehicle_id=car, service_date=today + timedelta(days=400), service_type="Brzdy",
                         currency_code="CZK"))
    db.commit()
    page = client.get("/data-check").text
    assert "Tachometr jde pozpátku" in page and "Záznam v budoucnosti" in page
    assert "Velký skok" not in page and "Chybí tankování" not in page  # jedna chyba = jedno hlášení
    assert "Kontrola dat" in page and 'aria-current="page">Kontrola dat' in page
    other = register(app, "check2@example.com")
    assert "Kodiaq" not in other.get("/data-check").text
    # cizí uživatel nemůže hlášení skrýt
    future_token = next(i.token for i in check_vehicles(db, [db.get(Vehicle, car)])
                        if i.category == "Záznam v budoucnosti")
    assert post(other, "/data-check/dismiss", {"only": future_token}).status_code == 303
    assert db.query(DataCheckDismissal).count() == 0

    # „Není chyba“ - hlášení zmizí, je v záložce skrytých a jde vrátit
    assert f'value="{future_token}"' in page
    assert post(client, "/data-check/dismiss", {"only": future_token}).status_code == 303
    page = client.get("/data-check").text
    assert "Záznam v budoucnosti" not in page and "Tachometr jde pozpátku" in page and "Není chyba (1)" in page
    assert "Záznam v budoucnosti" in client.get("/data-check?show=hidden").text
    assert post(client, "/data-check/restore", {"only": future_token}).status_code == 303
    assert "Záznam v budoucnosti" in client.get("/data-check").text
    # hromadně (zaškrtávátka) a znovu bez duplicity
    tokens = [i.token for i in check_vehicles(db, [db.get(Vehicle, car)])]
    assert post(client, "/data-check/dismiss", {"issue": tokens}).status_code == 303
    assert post(client, "/data-check/dismiss", {"issue": tokens}).status_code == 303
    assert db.query(DataCheckDismissal).count() == len(tokens)
    assert "Žádné nesrovnalosti" in client.get("/data-check").text
    # smazáním vozidla zmizí i označení
    assert post(client, f"/vehicles/{car}/delete", {}).status_code == 303
    assert db.query(DataCheckDismissal).count() == 0


def test_search(app, db):
    client = register(app, "search@example.com")
    car = add_vehicle(client, model="Karoq", license_plate="5AB 1234", vin="TMBJJ7NE1J0123456")
    add_vehicle(client, brand="Honda", model="CB500", kind="moto")  # bez SPZ
    add_fuel(client, car, date.today() - timedelta(days=3), 1000, "40", station_name="Shell Brno", note="myčka zdarma")
    assert post(client, "/notes/add", {"vehicle_id": car, "note_date": date.today().isoformat(), "note_time": "10:00",
                                       "category": "Nehoda", "text": "Ťukanec na parkovišti u Lidlu"}).status_code == 303
    page = client.get("/search?q=5ab1234").text
    assert "Karoq" in page and "/vehicles/" in page
    assert "TMBJJ7NE1J0123456" in client.get("/search?q=0123456").text
    page = client.get("/search?q=lidl").text
    assert "Nehoda" in page and "parkovišti" in page
    assert "Shell Brno" in client.get("/search?q=myčka").text
    assert "aspoň 2 znaky" in client.get("/search?q=a").text
    assert "nic nenašli" in client.get("/search?q=%25%25").text  # zástupné znaky LIKE se escapují
    other = register(app, "search2@example.com")
    assert "nic nenašli" in other.get("/search?q=lidl").text


def test_price_chart_domestic_flag(app, db):
    client = register(app, "ceny@example.com")
    car = add_vehicle(client)
    add_fuel(client, car, date.today() - timedelta(days=10), 1000, "40")
    add_fuel(client, car, date.today() - timedelta(days=5), 1500, "40", currency_code="EUR", unit_price="1.6")
    for url in ("/stats", f"/vehicles/{car}/stats"):
        page = client.get(url).text
        assert 'data-chart-scope="chart-price" data-scope="domestic"' in page, url
        assert '"domestic": true' in page and '"domestic": false' in page
