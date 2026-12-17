import json
from datetime import date, datetime, time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse

from models.fuel_record import PAYMENT_METHODS, guess_fuel_category
from models.vehicle import ROLE_EDITOR
from services import fuel_import, station_picker, timeline
from services.errors import ValidationError, NotFoundError
from services.fuel_record_service import FuelRecordService
from services.fuel_type_service import FuelTypeService
from services.pricing import fuel_prices
from services.stations import brand_patterns
from services.vehicle_service import VehicleService
from web.common import (
    editable_vehicles, visible_vehicles, check_record_access, flash_vehicle_alerts, render_record,
    default_filter_period, csv_response, decimal_csv, COMMON_CURRENCIES,
)
from web import record_views
from web.deps import get_db, get_current_user, flash, render
from web.forms import FormReader, iso, parse_filter_date, parse_filter_int, rate_from_record

from web.routers.attachments import read_form_files, save_form_files

router = APIRouter(prefix="/fuel-records")


def _filters(request, db, user):
    q = request.query_params
    vehicles = [v for v in visible_vehicles(db, user) if v.uses_fuel]  # přívěsy se netankují
    vehicle_id = parse_filter_int(q.get("vehicle_id"))
    ids = [v.id for v in vehicles if vehicle_id in (None, v.id)]
    if q.get("all"):
        date_from = date_to = None
    else:
        date_from, date_to = default_filter_period(parse_filter_date(q.get("date_from")),
                                                   parse_filter_date(q.get("date_to")))
    fuel_type = q.get("fuel_type") or None
    filters = {"vehicle_id": vehicle_id, "date_from": iso(date_from), "date_to": iso(date_to),
               "fuel_type": fuel_type or "", "all": q.get("all", "")}
    records = FuelRecordService(db).search(ids, date_from, date_to, fuel_type)
    return vehicles, records, filters



def _render_form(request, **context):
    """Formulář tankování; mapa Google ověřuje klíč podle adresy stránky - cizím webům se zde posílá jen původ
    (https://fleet…/, bez cesty). Jinde zůstává přísnější same-origin."""
    response = render(request, "fuel/form.html", **context)
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

@router.get("")
async def list_fuel_records(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    vehicles, records, filters = _filters(request, db, user)
    totals = {
        "price": sum((r.price_local or 0 for r in records), 0),
        "count": len(records),
    }
    return render(request, "fuel/list.html", vehicles=vehicles, records=records, filters=filters,
                  totals=totals, fuel_types=_filter_fuel_types(db, user, vehicles, filters["fuel_type"]),
                  editable_ids=set(VehicleService(db).get_accessible_ids(user, ROLE_EDITOR)))


def _filter_fuel_types(db, user, vehicles, selected):
    """Paliva pro filtr: vlastní seznam + paliva zapsaná u viditelných vozidel."""
    names = FuelTypeService(db).names(user)
    known = {n.lower() for n in names}
    used = FuelRecordService(db).get_used_values([v.id for v in vehicles], "fuel_type")
    extra = [n for n in used + ([selected] if selected else []) if n.lower() not in known]
    return names + sorted(set(extra))


@router.get("/export.csv")
async def export_fuel_records(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    _, records, _ = _filters(request, db, user)
    rows = [
        (r.vehicle.display_name, r.refuel_datetime.strftime("%d.%m.%Y %H:%M"), r.odometer, r.fuel_type,
         decimal_csv(r.volume_liters), decimal_csv(r.unit_price), decimal_csv(r.price_paid), r.currency_code,
         decimal_csv(r.price_local), r.payment_method, r.station_name, r.station_address, "ano" if r.full_tank else "",
         "ano" if r.skipped_refuel else "", decimal_csv(r.consumption), r.note)
        for r in records
    ]
    header = ["Vozidlo", "Datum a čas", "Tachometr", "Palivo", "Množství", "Cena/jedn.", "Cena", "Měna",
              "Cena CZK", "Platba", "Stanice", "Adresa stanice", "Plná", "Vynecháno", "Spotřeba", "Poznámka"]
    return csv_response("tankovani.csv", header, rows)


@router.get("/stations")
async def stations(request: Request):
    """Čerpací stanice jsou v Místech (stará adresa přesměruje i s filtrem)."""
    query = request.url.query
    return RedirectResponse("/places?kind=station" + (f"&{query}" if query else ""), status_code=303)


# ----------------------------------------------------------------------
# Import z CSV: nahrání -> náhled (s pumpami z Timeline) -> uložení
# ----------------------------------------------------------------------

def _import_page(request, db, user, status_code=200, **context):
    return render(request, "fuel/import.html", status_code=status_code,
                  vehicles=[v for v in editable_vehicles(db, user) if v.uses_fuel],
                  columns=fuel_import.COLUMNS, timeline_ready=timeline.is_enabled() and bool(user.timeline_api_key),
                  **{"values": {}, "rows": None, "errors": [], **context})


@router.get("/import")
async def import_form(request: Request, vehicle_id: int = None, user=Depends(get_current_user), db=Depends(get_db)):
    vehicles = [v for v in editable_vehicles(db, user) if v.uses_fuel]
    if vehicle_id is None and len(vehicles) == 1:
        vehicle_id = vehicles[0].id
    return _import_page(request, db, user, values={"vehicle_id": str(vehicle_id or ""), "price_mode": "unit"})


@router.post("/import")
async def import_preview(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    form = await request.form()
    values = {"vehicle_id": form.get("vehicle_id") or "", "price_mode": form.get("price_mode") or "unit"}
    upload = form.get("file")
    try:
        vehicle = VehicleService(db).get_vehicle_for_user(int(values["vehicle_id"] or 0), user, ROLE_EDITOR)
    except (ValueError, NotFoundError):
        return _import_page(request, db, user, 400, values=values, error="Vyberte vozidlo.")
    if not vehicle.uses_fuel:
        return _import_page(request, db, user, 400, values=values, error="Přívěs se netankuje.")
    content = await upload.read() if upload is not None and hasattr(upload, "read") else b""
    if not content.strip():
        return _import_page(request, db, user, 400, values=values, error="Vyberte soubor CSV.")
    if len(content) > 2_000_000:
        return _import_page(request, db, user, 400, values=values, error="Soubor je příliš velký (nejvýše 2 MB).")

    rows, errors = fuel_import.parse_csv(content, price_is_total=values["price_mode"] == "total")
    # už zapsaná tankování (stejný čas a tachometr) se znovu neimportují
    existing = {(r.refuel_datetime.replace(second=0, microsecond=0), r.odometer)
                for r in FuelRecordService(db).search([vehicle.id])}
    for row in rows:
        row["duplicate"] = (row["at"], row["odometer"]) in existing
    new_rows = [r for r in rows if not r["duplicate"]]
    warning = fuel_import.lookup_stations(new_rows, user.timeline_api_key)
    return _import_page(request, db, user, values=values, vehicle=vehicle, rows=rows, errors=errors,
                        warning=warning, payload=json.dumps(fuel_import.to_payload(new_rows), ensure_ascii=False))


@router.post("/import/confirm")
async def import_confirm(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    form = await request.form()
    try:
        vehicle = VehicleService(db).get_vehicle_for_user(int(form.get("vehicle_id") or 0), user, ROLE_EDITOR)
        rows = fuel_import.from_payload(json.loads(form.get("payload") or "[]"))
    except (ValueError, KeyError, TypeError, NotFoundError):
        flash(request, "Import se nepodařilo načíst – nahrajte soubor znovu.", "danger")
        return RedirectResponse("/fuel-records/import", status_code=303)

    service, fuel_types = FuelRecordService(db), FuelTypeService(db)
    imported, failed = 0, []
    for row in sorted(rows, key=lambda r: (r["at"], r["odometer"])):
        try:
            if row["at"].date() > date.today():
                raise ValidationError("datum je v budoucnosti")
            name, category = fuel_types.resolve(user, row["fuel"])
            prices = fuel_prices(row["volume"], row["unit_price"], row["total_price"], row["currency"],
                                 row["at"].date())
            service.create_fuel_record(
                vehicle_id=vehicle.id, refuel_datetime=row["at"], odometer=row["odometer"], fuel_type=name,
                fuel_category=category, volume_liters=row["volume"], **prices,
                payment_method=row.get("payment"), station_name=row.get("station"),
                station_address=row.get("address"), full_tank=bool(row.get("full_tank")),
                station_place_id=row.get("place_id"), station_lat=row.get("lat"), station_lng=row.get("lng"),
                created_by_id=user.id, lookup_station=False)  # pumpy se dohledaly už v náhledu importu
            imported += 1
        except ValidationError as e:
            db.rollback()
            failed.append(f"{row['at']:%d.%m.%Y %H:%M}: {e}")
    if imported:
        flash(request, f"Importováno tankování: {imported}.")
    for message in failed[:10]:
        flash(request, f"Neimportováno – {message}", "danger")
    if len(failed) > 10:
        flash(request, f"… a dalších {len(failed) - 10} chyb.", "danger")
    return RedirectResponse(f"/fuel-records?vehicle_id={vehicle.id}&all=1", status_code=303)


@router.get("/timeline-stop")
async def timeline_stop(request: Request, user=Depends(get_current_user)):
    """Dohledá v Timeline pumpu podle data a času tankování (klíč přihlášeného uživatele)."""
    def reply(status, **data):
        # osobní údaje (poloha) - nic necachovat
        return JSONResponse({"status": status, **data}, headers={"Cache-Control": "no-store"})

    if not timeline.is_enabled():
        return reply("error", message="Napojení na Timeline není nastaveno.")
    if not user.timeline_api_key:
        return reply("no_key", message="Nejdřív si v profilu uložte API klíč Timeline.")
    try:
        at = datetime.combine(date.fromisoformat(request.query_params.get("date", "")),
                              time.fromisoformat(request.query_params.get("time", "")))
    except ValueError:
        return reply("error", message="Vyplňte datum a čas tankování.")
    try:
        stop = timeline.find_fuel_stop(user.timeline_api_key, at)
    except timeline.TimelineError as e:
        return reply("no_key" if e.kind == "auth" else "error", message=str(e))
    if stop is None:
        return reply("not_found", message="V Timeline jste v tu dobu u čerpací stanice nebyl/a.")
    return reply("found", **stop)


@router.get("/nearby-stations")
def nearby_stations(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    """Pumpy v okolí polohy z prohlížeče: vlastní (kde už se tankovalo) + Google Places. Poloha se neukládá."""
    def reply(status, **data):
        return JSONResponse({"status": status, **data}, headers={"Cache-Control": "no-store"})

    try:
        lat = float(request.query_params.get("lat", ""))
        lng = float(request.query_params.get("lng", ""))
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError
    except ValueError:
        return reply("error", message="Polohu se nepodařilo zjistit.")
    ids = VehicleService(db).get_accessible_ids(user)
    kind = station_picker.kind_for_fuel(request.query_params.get("fuel", ""), FuelTypeService(db).list_for_user(user))
    items, error = station_picker.nearby(db, ids, lat, lng, kind, user.google_places_api_key)  # sync - ve vlákně
    if not items:
        return reply("error" if error else "empty",
                     message=error or "V okolí 3 km nebyla nalezena žádná " +
                     ("nabíjecí stanice." if kind == "ev" else "čerpací stanice."))
    return reply("ok", stations=station_picker.to_json(items), warning=error, kind=kind)


def _form_context(db, user, record=None):
    vehicles = [v for v in editable_vehicles(db, user) if v.uses_fuel or (record and record.vehicle_id == v.id)]
    ids = [v.id for v in vehicles]
    service = FuelRecordService(db)
    last_records = {v.id: service.get_last_record(v.id) for v in vehicles}
    fuel_list = FuelTypeService(db).list_for_user(user)
    options = [{"name": t.name, "brands": t.brands, "category": t.category or guess_fuel_category(t.name)}
               for t in fuel_list]

    def default_fuel(vehicle):
        """Palivo předvyplněné u vozidla: naposledy tankované, jinak první palivo jeho druhu."""
        last = last_records.get(vehicle.id)
        if last:
            return last.fuel_type
        return next((o["name"] for o in options if vehicle.fuel and o["category"] == vehicle.fuel), "")

    return {
        "record": record,
        "vehicles": vehicles,
        "fuel_types": FuelTypeService(db).names(user),
        # nabídka paliv podle pumpy (Verva 100 jen u ORLEN) - filtruje app.js
        # (a podle paliva vozidla: benzínové auto s LPG nabízí benzín a LPG)
        "fuel_options": options,
        "brand_patterns": brand_patterns(),
        "payment_methods": PAYMENT_METHODS,
        "currencies": COMMON_CURRENCIES,
        "stations": service.get_used_values(ids, "station_name"),
        "last_odometers": {v.id: VehicleService(db).get_current_odometer(v.id) for v in vehicles},
        "last_fuel_types": {v.id: default_fuel(v) for v in vehicles},
        "timeline_enabled": timeline.is_enabled(),
        "timeline_ready": timeline.is_enabled() and bool(user.timeline_api_key),
        "picker_ready": bool(user.google_places_api_key),
        "maps_key": user.google_maps_key or "",
    }


def _read_form(form):
    data = {
        "vehicle_id": form.int("vehicle_id", "Vozidlo", required=True),
        "refuel_date": form.date("refuel_date", "Datum", required=True),
        "refuel_time": form.time("refuel_time", "Čas", required=True),
        "odometer": form.int("odometer", "Stav tachometru", required=True, min_value=0),
        "fuel_type": form.str("fuel_type", "Palivo", required=True, max_len=30),
        "volume": form.decimal("volume_liters", "Množství", required=True, positive=True),
        "unit_price": form.decimal("unit_price", "Cena za jednotku", min_value=0),
        "total_price": form.decimal("price_paid", "Celková cena", min_value=0),
        "currency_code": form.str("currency_code", "Měna") or "CZK",
        "manual_rate": form.decimal("manual_rate", "Kurz", positive=True),
        "payment_method": form.str("payment_method", "Platba", max_len=20),
        "station_name": form.str("station_name", "Čerpací stanice", max_len=100),
        "station_address": form.str("station_address", "Adresa stanice", max_len=200),
        "station_place_id": (form.values.get("station_place_id") or "").strip()[:255],
        "station_lat": (form.values.get("station_lat") or "").strip()[:20],
        "station_lng": (form.values.get("station_lng") or "").strip()[:20],
        "full_tank": form.bool("full_tank"),
        "skipped_refuel": form.bool("skipped_refuel"),
        "note": form.str("note", "Poznámka"),
    }
    form.check()
    if data["refuel_date"] > date.today():
        raise ValidationError("Datum tankování nemůže být v budoucnosti.")
    prices = fuel_prices(data["volume"], data["unit_price"], data["total_price"], data["currency_code"],
                         data["refuel_date"], data["manual_rate"])
    return {
        "vehicle_id": data["vehicle_id"],
        "refuel_datetime": datetime.combine(data["refuel_date"], data["refuel_time"]),
        "odometer": data["odometer"],
        "fuel_type": data["fuel_type"],
        "volume_liters": data["volume"],
        **prices,
        "payment_method": data["payment_method"],
        "station_name": data["station_name"],
        "station_address": data["station_address"],
        "station_place_id": data["station_place_id"],
        "station_lat": data["station_lat"],
        "station_lng": data["station_lng"],
        "full_tank": data["full_tank"],
        "skipped_refuel": data["skipped_refuel"],
        "note": data["note"],
    }


@router.get("/add")
async def add_form(request: Request, vehicle_id: int = None, user=Depends(get_current_user), db=Depends(get_db)):
    context = _form_context(db, user)
    if vehicle_id is None and len(context["vehicles"]) == 1:
        vehicle_id = context["vehicles"][0].id
    now = datetime.now()
    values = {
        "vehicle_id": str(vehicle_id or ""),
        "refuel_date": now.date().isoformat(),
        "refuel_time": now.strftime("%H:%M"),
        "currency_code": "CZK",
        "full_tank": "on",
        "fuel_type": context["last_fuel_types"].get(vehicle_id, "") if vehicle_id else "",
    }
    return _render_form(request, values=values, **context)


@router.post("/add")
async def add_post(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    raw_form = await request.form()
    form = FormReader(raw_form)
    vehicle_service = VehicleService(db)
    try:
        data = _read_form(form)
        fuel_types = FuelTypeService(db)
        data["fuel_type"], data["fuel_category"] = fuel_types.resolve(user, data["fuel_type"])
        fuel_types.check_station(user, data["fuel_type"], data["station_name"])
        vehicle = vehicle_service.get_vehicle_for_user(data["vehicle_id"], user, ROLE_EDITOR)
        prepared = await read_form_files(raw_form)
        record = FuelRecordService(db).create_fuel_record(**data, created_by_id=user.id)
    except (ValidationError, NotFoundError) as e:
        db.rollback()
        return _render_form(request, status_code=400, values=form.values, error=str(e),
                      **_form_context(db, user))
    message = "Tankování bylo uloženo."
    if record.consumption is not None:
        message += f" Spotřeba: {str(record.consumption).replace('.', ',')} {record.unit}/100 km."
    flash(request, message)
    save_form_files(request, db, user, record, prepared)
    flash_vehicle_alerts(request, db, vehicle)
    if form.raw.get("next") == "add":
        return RedirectResponse(f"/fuel-records/add?vehicle_id={vehicle.id}", status_code=303)
    return RedirectResponse(f"/vehicles/{vehicle.id}", status_code=303)


@router.get("/{record_id:int}")
async def detail(request: Request, record_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    record = FuelRecordService(db).get_fuel_record(record_id)
    check_record_access(db, user, record)
    return render_record(request, db, user, record, record_views.fuel(record))


@router.get("/{record_id}/edit")
async def edit_form(request: Request, record_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    record = FuelRecordService(db).get_fuel_record(record_id)
    check_record_access(db, user, record, ROLE_EDITOR)
    values = {
        "vehicle_id": str(record.vehicle_id),
        "refuel_date": record.refuel_datetime.date().isoformat(),
        "refuel_time": record.refuel_datetime.strftime("%H:%M"),
        "odometer": str(record.odometer),
        "fuel_type": record.fuel_type,
        "volume_liters": iso(record.volume_liters),
        "unit_price": iso(record.unit_price),
        "price_paid": iso(record.price_paid),
        "currency_code": record.currency_code,
        "manual_rate": rate_from_record(record),
        "payment_method": record.payment_method or "",
        "station_name": record.station_name or "",
        "station_address": record.station_address or "",
        "station_place_id": record.station_place_id or "",
        "station_lat": iso(record.station_lat),
        "station_lng": iso(record.station_lng),
        "full_tank": "on" if record.full_tank else "",
        "skipped_refuel": "on" if record.skipped_refuel else "",
        "note": record.note or "",
    }
    return _render_form(request, values=values, **_form_context(db, user, record))


@router.post("/{record_id}/edit")
async def edit_post(request: Request, record_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    service = FuelRecordService(db)
    record = service.get_fuel_record(record_id)
    check_record_access(db, user, record, ROLE_EDITOR)
    raw_form = await request.form()
    form = FormReader(raw_form)
    try:
        data = _read_form(form)
        fuel_types = FuelTypeService(db)
        data["fuel_type"], data["fuel_category"] = fuel_types.resolve(user, data["fuel_type"])
        prepared = await read_form_files(raw_form)
        # starší záznam jde upravit i bez změny paliva a pumpy (nastavení paliv mohlo vzniknout později)
        if (data["fuel_type"], data["station_name"] or "") != (record.fuel_type, record.station_name or ""):
            fuel_types.check_station(user, data["fuel_type"], data["station_name"])
        # při přesunu na jiné vozidlo musí mít uživatel právo i k cílovému vozidlu
        vehicle = VehicleService(db).get_vehicle_for_user(data["vehicle_id"], user, ROLE_EDITOR)
        service.update_fuel_record(record, data)
    except (ValidationError, NotFoundError) as e:
        db.rollback()
        return _render_form(request, status_code=400, values=form.values, error=str(e),
                      **_form_context(db, user, record))
    flash(request, "Tankování bylo upraveno.")
    save_form_files(request, db, user, record, prepared)
    flash_vehicle_alerts(request, db, vehicle)
    return RedirectResponse(f"/vehicles/{vehicle.id}", status_code=303)


@router.post("/{record_id}/delete")
async def delete_post(request: Request, record_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    service = FuelRecordService(db)
    record = service.get_fuel_record(record_id)
    vehicle = check_record_access(db, user, record, ROLE_EDITOR)
    service.delete_fuel_record(record)
    flash(request, "Tankování bylo smazáno.")
    return RedirectResponse(f"/vehicles/{vehicle.id}", status_code=303)
