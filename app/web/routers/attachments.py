"""Přílohy: nahrání, zobrazení (jen přihlášenému s přístupem k vozidlu / pneumatice), popis a smazání."""
import os
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse

from models.vehicle import ROLE_EDITOR
from services import attachment_service as attachments
from services.errors import NotFoundError, ValidationError
from web.deps import flash, get_current_user, get_db

router = APIRouter(prefix="/attachments")


def _safe_back(url, fallback):
    url = (url or "").strip()
    if url.startswith("/") and not url.startswith("//") and "\\" not in url and len(url) < 2000:
        return url
    return fallback


async def read_form_files(form):
    """Zpracované soubory z pole "attachments" formuláře (ValidationError při chybě)."""
    files = [f for f in form.getlist("attachments") if getattr(f, "filename", None)]
    if not files:
        return []
    return attachments.prepare_all(await attachments.read_uploads(files))


def save_form_files(request, db, user, parent, prepared, description=None):
    if not prepared:
        return
    try:
        attachments.add(db, user, parent, prepared, description)
    except OSError:
        flash(request, "Přílohy se nepodařilo uložit na disk.", "danger")
        return
    flash(request, f"Přidáno příloh: {len(prepared)}." if len(prepared) > 1 else "Příloha byla přidána.")


@router.post("/upload")
async def upload(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    form = await request.form()
    parent_type = str(form.get("parent_type") or "")
    try:
        parent_id = int(form.get("parent_id") or 0)
    except ValueError:
        parent_id = 0
    parent = attachments.get_parent(db, parent_type, parent_id)
    attachments.check_parent_access(db, user, parent, ROLE_EDITOR)
    back = _safe_back(form.get("back"), "/")
    try:
        prepared = await read_form_files(form)
        if not prepared:
            raise ValidationError("Vyberte soubor.")
    except ValidationError as e:
        flash(request, str(e), "danger")
        return RedirectResponse(back, status_code=303)
    save_form_files(request, db, user, parent, prepared, str(form.get("description") or ""))
    return RedirectResponse(back + "#attachments", status_code=303)


def _file_response(path, attachment, media_type, download=False):
    if not os.path.isfile(path):
        raise NotFoundError("Soubor přílohy na serveru chybí.")
    disposition = "attachment" if download else "inline"
    ascii_name = attachment.filename.encode("ascii", "ignore").decode() or "priloha"
    ascii_name = ascii_name.replace('"', "").replace("\\", "")
    headers = {
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(attachment.filename)}",
        "Cache-Control": "private, max-age=3600",
    }
    if media_type.startswith("image/"):
        headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    return FileResponse(path, media_type=media_type, headers=headers)


@router.get("/{attachment_id:int}")
async def show(attachment_id: int, download: int = 0, user=Depends(get_current_user), db=Depends(get_db)):
    attachment = attachments.get_for_user(db, user, attachment_id)
    return _file_response(attachments.file_path(attachment), attachment, attachment.content_type, bool(download))


@router.get("/{attachment_id:int}/thumb")
async def thumb(attachment_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    attachment = attachments.get_for_user(db, user, attachment_id)
    if not attachment.has_thumb:
        raise NotFoundError("Náhled neexistuje.")
    return _file_response(attachments.thumb_path(attachment), attachment, "image/jpeg")


@router.post("/{attachment_id:int}/edit")
async def edit(request: Request, attachment_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    attachment = attachments.get_for_user(db, user, attachment_id, ROLE_EDITOR)
    form = await request.form()
    attachments.update_description(db, attachment, str(form.get("description") or ""))
    flash(request, "Popis přílohy byl uložen.")
    return RedirectResponse(_safe_back(form.get("back"), attachment.parent_url or "/") + "#attachments",
                            status_code=303)


@router.post("/{attachment_id:int}/delete")
async def delete(request: Request, attachment_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    attachment = attachments.get_for_user(db, user, attachment_id, ROLE_EDITOR)
    form = await request.form()
    back = _safe_back(form.get("back"), attachment.parent_url or "/")
    attachments.delete(db, attachment)
    flash(request, "Příloha byla smazána.")
    return RedirectResponse(back + "#attachments", status_code=303)
