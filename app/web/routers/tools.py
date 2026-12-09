"""Výhled na 12 měsíců, kalendář (iCal), kontrola dat a hledání."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response

from services import calendar_service, config
from services import data_check as data_check_service
from services.data_check import check_vehicles, split_dismissed
from services.errors import NotFoundError
from services.forecast_service import ForecastService
from services.search_service import MIN_LENGTH, search
from services.vehicle_service import ROLE_EDITOR, VehicleService
from web.deps import flash, get_current_user, get_db, render
from web.forms import parse_filter_int

router = APIRouter()


@router.get("/forecast")
async def forecast(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    vehicles = VehicleService(db).get_vehicles_for_user(user)
    in_use = [v for v in vehicles if v.in_use]
    vehicle_id = parse_filter_int(request.query_params.get("vehicle_id"))
    selected = [v for v in in_use if v.id == vehicle_id] if vehicle_id else in_use
    data = ForecastService(db).forecast(user, selected, [v.id for v in vehicles])
    return render(request, "forecast.html", vehicles=in_use, vehicle_id=vehicle_id, f=data)


def _calendar_response(db, token, base_url):
    user = calendar_service.user_for_token(db, token)
    if user is None:
        raise NotFoundError("Kalendář nenalezen.")
    body = calendar_service.build_ics(db, user, base_url)
    return Response(body, media_type="text/calendar; charset=utf-8",
                    headers={"Cache-Control": "private, max-age=900",
                             "Content-Disposition": 'inline; filename="vozidla.ics"'})


@router.api_route("/calendar/{token}.ics", methods=["GET", "HEAD"])
async def calendar_feed(request: Request, token: str, db=Depends(get_db)):
    """Odběr kalendáře - bez přihlášení, přístup jen s tajnou adresou."""
    return _calendar_response(db, token, public_base_url(request))


def public_base_url(request):
    base = str(request.base_url).rstrip("/")
    if config.SESSION_HTTPS_ONLY and base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base


@router.get("/data-check")
async def data_check(request: Request, show: str = "", user=Depends(get_current_user), db=Depends(get_db)):
    service = VehicleService(db)
    vehicles = service.get_vehicles_for_user(user)
    issues, hidden = split_dismissed(db, check_vehicles(db, vehicles))
    counts = {}
    for issue in issues:
        counts[issue.level] = counts.get(issue.level, 0) + 1
    return render(request, "data_check.html", issues=issues, hidden=hidden, counts=counts,
                  show_hidden=show == "hidden", vehicle_count=len(vehicles),
                  editable_ids=set(service.get_accessible_ids(user, ROLE_EDITOR)))


@router.post("/data-check/dismiss")
async def data_check_dismiss(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    form = await request.form()
    tokens = [form["only"]] if form.get("only") else form.getlist("issue")
    editable = set(VehicleService(db).get_accessible_ids(user, ROLE_EDITOR))
    count = data_check_service.dismiss(db, user, tokens, editable)
    flash(request, "Hlášení bylo skryto – příště se už nezobrazí." if count == 1 else
          (f"Skryto hlášení: {count}." if count else "Nic nebylo vybráno."))
    return RedirectResponse("/data-check", status_code=303)


@router.post("/data-check/restore")
async def data_check_restore(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    form = await request.form()
    tokens = [form["only"]] if form.get("only") else form.getlist("issue")
    editable = set(VehicleService(db).get_accessible_ids(user, ROLE_EDITOR))
    data_check_service.restore(db, tokens, editable)
    flash(request, "Hlášení se znovu zobrazuje.")
    return RedirectResponse("/data-check?show=hidden", status_code=303)


@router.get("/search")
async def search_page(request: Request, q: str = "", user=Depends(get_current_user), db=Depends(get_db)):
    q = q.strip()[:100]
    groups = search(db, user, q) if q else {}
    return render(request, "search.html", q=q, groups=groups, min_length=MIN_LENGTH,
                  total=sum(len(v) for v in groups.values()))
