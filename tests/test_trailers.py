"""Přívěsy: vozidlo bez paliva, motoru a tachometru - s pneumatikami, servisem, výdaji a půjčením."""
from datetime import date, timedelta

from sqlalchemy import create_engine, text

from models import FuelRecord, TireMount, TireSwap, TireTreadCheck, Vehicle
from models.maintenance import DefaultServiceInterval
from services.tire_service import open_mounts, tire_stats
from test_migrations import _upgrade
from test_tires import add_tire, swap
from test_web import register, post, add_vehicle, add_fuel, app, db  # noqa: F401


def add_trailer(client, **data):
    return add_vehicle(client, brand="Agados", model="Handy 20", kind="trailer", trailer_type="Nákladní", **data)


def test_trailer_without_engine_fuel_and_odometer(app, db):
    client = register(app, "tr@example.com")
    trailer = add_trailer(client, fuel="Benzín", engine_volume="1200", engine_power="50", axles="1",
                          purchase_date="2024-05-01", purchase_odometer="1000", purchase_price="25000")
    v = db.get(Vehicle, trailer)
    assert (v.kind, v.trailer_type, v.axles) == ("trailer", "Nákladní", 1)
    assert v.fuel is None and v.engine_volume is None and v.engine_power is None and v.purchase_odometer is None
    assert float(v.purchase_price) == 25000

    detail = client.get(f"/vehicles/{trailer}?tab=detail").text
    assert "Přívěs · nákladní, jedna náprava" in detail
    assert "Tachometr" not in detail and "Objem motoru" not in detail and "Palivo" not in detail
    overview = client.get(f"/vehicles/{trailer}").text
    assert "?tab=fuel" not in overview and "/fuel-records/add" not in overview and "Průměrná spotřeba" not in overview
    assert 'aria-label="Přívěs"' in overview
    assert client.get(f"/vehicles/{trailer}?tab=fuel").text.count("Zatím žádné tankování") == 0

    # tankování k přívěsu nejde - ani v nabídce vozidel
    r = add_fuel(client, trailer, date.today(), 1500, "30")
    assert r.status_code == 400 and "Přívěs se netankuje" in r.text
    assert db.query(FuelRecord).count() == 0
    car = add_vehicle(client, model="Superb")
    form = client.get("/fuel-records/add").text
    assert f'value="{car}"' in form and f'value="{trailer}"' not in form

    # servis a výdaj bez km; volba vozidla označí přívěs (pole km se skryjí)
    service_form = client.get("/services/add").text
    assert f'<option value="{trailer}"' in service_form and "data-no-km" in service_form
    r = post(client, "/services/add", {"vehicle_id": trailer, "service_date": "2026-03-01", "service_type": "STK",
                                       "currency_code": "CZK", "price_paid": "600"})
    assert r.status_code == 303, r.text

    # formulář vozidla: typ přívěsu a nápravy
    form = client.get(f"/vehicles/{trailer}/edit").text
    assert 'data-kind-show="trailer"' in form and '<option value="Karavan">' in form


def test_trailer_kind_change_rules(app, db):
    client = register(app, "tk@example.com")
    car = add_vehicle(client, model="Octavia")
    add_fuel(client, car, date.today() - timedelta(days=3), 1000, "40")
    r = post(client, f"/vehicles/{car}/edit", {"brand": "Škoda", "model": "Octavia", "kind": "trailer"})
    assert r.status_code == 400 and "tankování" in r.text

    trailer = add_trailer(client, axles="2")
    tires = add_tire(client, db, kind="trailer", quantity="4", size="155/70 R13")
    assert swap(client, trailer, date.today() - timedelta(days=10), "", [(tires, "all")]).status_code == 303
    r = post(client, f"/vehicles/{trailer}/edit", {"brand": "Agados", "model": "Handy 20", "kind": "trailer",
                                                   "axles": "1"})
    assert r.status_code == 400 and "nasazené pneumatiky" in r.text
    r = post(client, f"/vehicles/{trailer}/edit", {"brand": "Agados", "model": "Handy 20", "kind": "trailer",
                                                   "axles": "2", "trailer_type": "Karavan"})
    assert r.status_code == 303
    assert db.get(Vehicle, trailer).trailer_type == "Karavan"


def test_single_axle_trailer_tires(app, db):
    client = register(app, "tt@example.com")
    car = add_vehicle(client, model="Octavia")
    trailer = add_trailer(client)
    tires = add_tire(client, db, kind="trailer", quantity="3", size="155/70 R13", manufacturer="Kenda",
                     model="Kargo")
    car_tires = add_tire(client, db)
    day = date.today() - timedelta(days=20)

    # nákres přívěsu: jedna náprava, levé / pravé kolo, rezerva
    form = client.get(f"/tire-swaps/add?vehicle_id={trailer}").text
    assert '"kind": "axle"' in form and '"trailer": true' in form and "Obě kola" in form
    assert 'name="odometer"' not in form
    # auto pneumatiky na přívěs nejdou, zadní náprava jednonápravový přívěs nemá
    r = swap(client, trailer, day, "", [(car_tires, "front")])
    assert r.status_code == 400 and "je pro auto – na přívěs ji nelze nasadit" in r.text
    r = swap(client, trailer, day, "", [(tires, "rear")])
    assert r.status_code == 400 and "jednu nápravu" in r.text
    r = swap(client, trailer, day, "", [(tires, "front")])
    assert r.status_code == 303, r.text
    assert db.query(TireSwap).one().odometer is None
    db.expire_all()
    mount = db.query(TireMount).one()
    assert mount.mounted_km is None and mount.position_label == "Obě kola" and mount.position_short == ""
    # u auta je km dál povinný
    r = swap(client, car, day, "", [(car_tires, "all")])
    assert r.status_code == 400 and "Stav tachometru" in r.text

    page = client.get("/tires").text
    assert "Teď na vozidlech" in page and 'aria-label="Pneumatiky pro přívěs"' in page
    assert client.get("/tires?kind=trailer").status_code == 200
    detail = client.get(f"/vehicles/{trailer}").text
    assert "Kenda Kargo" in detail

    # kontrola dezénu bez km
    page = client.get(f"/tire-checks/add?vehicle_id={trailer}").text
    assert "Nákres přívěsu" in page and "levé kolo" in page and 'name="odometer"' not in page
    r = post(client, "/tire-checks/add", {"vehicle_id": trailer, "check_date": date.today().isoformat(),
                                          f"tread_{mount.id}_fl": "5", f"tread_{mount.id}_fr": "5,5"})
    assert r.status_code == 303, r.text
    assert db.query(TireTreadCheck).one().odometer is None
    assert "L 5,0" in client.get("/tires").text

    # vyřazení jednoho kola bez tachometru - druhé zůstane na přívěsu
    tire_page = client.get(f"/tires/{tires.id}").text
    assert 'name="wheel_fl"' in tire_page and 'id="f-retire_odometer"' not in tire_page
    r = post(client, f"/tires/{tires.id}/retire", {"retire_date": date.today().isoformat(), "reason": "Poškození",
                                                   "wheel_fl": "on"})
    assert r.status_code == 303, r.text
    db.expire_all()
    current = open_mounts(db, trailer)
    assert [(m.position, m.position_short, m.position_label) for m in current] == [("fr", "P", "Pravé kolo")]
    stats = tire_stats(db, [tires])[0]
    assert stats["km"] == 0 and stats["wear"] is None


def test_trailer_default_intervals(app, db):
    client = register(app, "ti@example.com")
    trailer = add_trailer(client)
    v = db.get(Vehicle, trailer)
    assert not DefaultServiceInterval(service_type="Olej", interval_km=15000).applies_to(v)
    assert DefaultServiceInterval(service_type="STK", interval_months=24).applies_to(v)
    assert DefaultServiceInterval(service_type="STK", interval_months=24, vehicle_kind="trailer").applies_to(v)
    assert not DefaultServiceInterval(service_type="STK", interval_months=24, vehicle_kind="car").applies_to(v)


def test_trailer_migration(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'trailer.db'}")
    with engine.begin() as conn:
        _upgrade(conn, "0030_tire_retirements")
        conn.execute(text("INSERT INTO vehicles (id, brand, model, kind, color_hex, is_active, is_rental) "
                          "VALUES (1, 'Agados', 'Handy', 'car', '#FFFFFF', 1, 0)"))
        _upgrade(conn)
        conn.execute(text("UPDATE vehicles SET kind = 'trailer', trailer_type = 'Karavan', axles = 2 WHERE id = 1"))
        conn.execute(text("INSERT INTO tire_swaps (id, vehicle_id, swap_date, odometer, place) "
                          "VALUES (1, 1, '2026-01-01', NULL, 'home')"))
        row = conn.execute(text("SELECT kind, trailer_type, axles FROM vehicles")).one()
    assert tuple(row) == ("trailer", "Karavan", 2)
