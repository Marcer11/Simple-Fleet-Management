"""Bodové konto řidiče - každý uživatel vidí a eviduje jen svoje body."""
from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from services.errors import ValidationError
from services.points_service import TRAINING_TEXT, PointsService, rules_for
from services.vehicle_service import VehicleService
from web.deps import flash, get_current_user, get_db, render
from web.forms import FormReader, iso

router = APIRouter(prefix="/points")

KINDS = {"add": "Zápis bodů", "deduct": "Odečet bodů"}


def _read(form):
    kind = form.choice("kind", "Druh", KINDS, default="add")
    points = form.int("points", "Počet bodů", required=True, min_value=1, max_value=50)
    data = {
        "record_date": form.date("record_date", "Datum zápisu", required=True),
        "offense_date": form.date("offense_date", "Datum přestupku"),
        "points": -points if (kind == "deduct" and points) else points,
        "description": form.str("description", "Popis", max_len=200),
        "note": form.str("note", "Poznámka"),
        "expense_id": form.int("expense_id", "Pokuta"),
    }
    form.check()
    return data


def _values(entry):
    return {"kind": "deduct" if entry.points < 0 else "add", "points": str(abs(entry.points)),
            "record_date": iso(entry.record_date), "offense_date": iso(entry.offense_date),
            "description": entry.description or "", "note": entry.note or "",
            "expense_id": str(entry.expense_id or "")}


def _form(request, db, user, values, entry=None, status_code=200, error=None):
    ids = VehicleService(db).get_accessible_ids(user)
    return render(request, "points/form.html", status_code=status_code, error=error, entry=entry, kinds=KINDS,
                  fines=PointsService(db).fine_expenses(user, ids), values=values, training_text=TRAINING_TEXT)


def _rules_page(request, user, rules_values=None, status_code=200, error=None):
    rules = rules_for(user)
    return render(request, "points/rules.html", status_code=status_code, error=error, rules=rules,
                  rules_values=rules_values or {"points_max": rules.max_points,
                                                "points_deduct_months": rules.deduct_months,
                                                "points_deduct_amount": rules.deduct_points,
                                                "points_training": rules.training_points})


@router.get("")
async def points_page(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    return render(request, "points/list.html", summary=PointsService(db).summary(user))


@router.get("/add")
async def add_form(request: Request, training: int = 0, user=Depends(get_current_user), db=Depends(get_db)):
    values = {"kind": "add", "record_date": date.today().isoformat()}
    if training:  # předvyplněný odečet za školení bezpečné jízdy
        values.update(kind="deduct", points=str(rules_for(user).training_points), description=TRAINING_TEXT)
    return _form(request, db, user, values)


@router.post("/add")
async def add(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    form = FormReader(await request.form())
    try:
        PointsService(db).create(user, _read(form), VehicleService(db).get_accessible_ids(user))
    except ValidationError as e:
        db.rollback()
        return _form(request, db, user, form.values, status_code=400, error=str(e))
    flash(request, "Záznam bodového konta byl uložen.")
    return RedirectResponse("/points", status_code=303)


@router.get("/{entry_id:int}/edit")
async def edit_form(request: Request, entry_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    entry = PointsService(db).get(user, entry_id)
    return _form(request, db, user, _values(entry), entry=entry)


@router.post("/{entry_id:int}/edit")
async def edit(request: Request, entry_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    service = PointsService(db)
    entry = service.get(user, entry_id)
    form = FormReader(await request.form())
    try:
        service.update(user, entry, _read(form), VehicleService(db).get_accessible_ids(user))
    except ValidationError as e:
        db.rollback()
        return _form(request, db, user, form.values, entry=entry, status_code=400, error=str(e))
    flash(request, "Záznam bodového konta byl upraven.")
    return RedirectResponse("/points", status_code=303)


@router.post("/{entry_id:int}/delete")
async def delete(request: Request, entry_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    service = PointsService(db)
    service.delete(service.get(user, entry_id))
    flash(request, "Záznam bodového konta byl smazán.")
    return RedirectResponse("/points", status_code=303)


# Pravidla odečtu - v Nastavení
rules_router = APIRouter(prefix="/point-rules")


@rules_router.get("")
async def rules_page(request: Request, user=Depends(get_current_user)):
    return _rules_page(request, user)


@rules_router.post("")
async def save_rules(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    form = FormReader(await request.form())
    data = {key: form.int(key, label) for key, label in (
        ("points_max", "Hranice bodů"), ("points_deduct_months", "Odečet po měsících"),
        ("points_deduct_amount", "Automatický odečet"), ("points_training", "Odečet za školení"))}
    try:
        form.check()
        PointsService(db).save_rules(user, data)
    except ValidationError as e:
        db.rollback()
        return _rules_page(request, user, rules_values=form.values, status_code=400, error=str(e))
    flash(request, "Pravidla bodového konta byla uložena.")
    return RedirectResponse("/point-rules", status_code=303)
