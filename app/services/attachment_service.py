"""Přílohy: fotky (zmenšené, bez EXIF a polohy) a PDF k vozidlům, záznamům a pneumatikám.

Soubory leží na disku serveru (config.ATTACHMENTS_DIR) pod náhodným názvem, ven je vydává jen aplikace
po ověření přístupu: přílohy vozidla a jeho záznamů vidí ten, kdo vidí vozidlo (vlastník a sdílení),
přidávat a mazat je může vlastník a editor; přílohy pneumatik (a jejich poškození) jen vlastník pneumatik.
Smazáním vozidla nebo záznamu se smažou i jeho přílohy (záznamy v databázi i soubory).
"""
import io
import os
import secrets

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from models import (
    Attachment, Expense, FuelRecord, ServiceRecord, Tire, TireDefect, TireSwap, TireTreadCheck, Vehicle,
    VehicleNote, VehicleRental,
)
from models.vehicle import ROLE_EDITOR, ROLE_VIEWER
from services import config
from services.errors import NotFoundError, PermissionDeniedError, ValidationError

PARENT_MODELS = {
    "vehicle": Vehicle,
    "fuel": FuelRecord,
    "service": ServiceRecord,
    "expense": Expense,
    "note": VehicleNote,
    "rental": VehicleRental,
    "tire_swap": TireSwap,
    "tire_check": TireTreadCheck,
    "tire_defect": TireDefect,
    "tire": Tire,
}
TYPE_OF_MODEL = {model: key for key, model in PARENT_MODELS.items()}
TIRE_PARENTS = ("tire", "tire_defect")  # patří uživateli, ne vozidlu

MAX_SIDE = 2560        # delší strana fotky - doklady zůstanou čitelné
THUMB_SIDE = 480
JPEG_QUALITY = 85
MAX_FILES = 10         # najednou
ACCEPT = "image/jpeg,image/png,image/webp,application/pdf"


def max_bytes():
    return config.ATTACHMENT_MAX_MB * 1024 * 1024


def _dir_for(stored_name):
    return os.path.join(config.ATTACHMENTS_DIR, stored_name[:2])


def file_path(attachment):
    return os.path.join(_dir_for(attachment.stored_name), attachment.stored_name)


def thumb_path(attachment):
    return os.path.join(_dir_for(attachment.stored_name), attachment.stored_name.rsplit(".", 1)[0] + "_t.jpg")


def parent_type_of(obj):
    return TYPE_OF_MODEL.get(type(obj))


def _tire_of(parent):
    return parent if isinstance(parent, Tire) else parent.tire


def get_parent(session, parent_type, parent_id):
    model = PARENT_MODELS.get(parent_type)
    parent = session.get(model, parent_id) if model else None
    if parent is None:
        raise NotFoundError("Záznam nenalezen.")
    return parent


def check_parent_access(session, user, parent, min_role=ROLE_VIEWER):
    """Přístup k objektu, ke kterému přílohy patří; jinak NotFoundError / PermissionDeniedError."""
    from services.vehicle_service import VehicleService
    if parent_type_of(parent) in TIRE_PARENTS:
        if _tire_of(parent).owner_id != user.id:
            raise NotFoundError("Záznam nenalezen.")
        return
    vehicle_id = parent.id if isinstance(parent, Vehicle) else parent.vehicle_id
    VehicleService(session).get_vehicle_for_user(vehicle_id, user, min_role)


def can_edit(session, user, parent):
    try:
        check_parent_access(session, user, parent, ROLE_EDITOR)
        return True
    except (NotFoundError, PermissionDeniedError):
        return False


def get_for_user(session, user, attachment_id, min_role=ROLE_VIEWER):
    attachment = session.get(Attachment, attachment_id)
    if attachment is None:
        raise NotFoundError("Příloha nenalezena.")
    parent = session.get(PARENT_MODELS.get(attachment.parent_type), attachment.parent_id) \
        if attachment.parent_type in PARENT_MODELS else None
    if parent is None:
        raise NotFoundError("Příloha nenalezena.")
    check_parent_access(session, user, parent, min_role)
    return attachment


def list_for(session, parent):
    return (session.query(Attachment)
            .filter(Attachment.parent_type == parent_type_of(parent), Attachment.parent_id == parent.id)
            .order_by(Attachment.created_at, Attachment.id).all())


def counts_for(session, parent_type, ids):
    """{id: počet příloh} pro seznamy (ikona sponky)."""
    from sqlalchemy import func
    if not ids:
        return {}
    rows = (session.query(Attachment.parent_id, func.count(Attachment.id))
            .filter(Attachment.parent_type == parent_type, Attachment.parent_id.in_(list(ids)))
            .group_by(Attachment.parent_id))
    return dict(rows)


# ----------------------------------------------------------------------
# Nahrání
# ----------------------------------------------------------------------

def _clean_filename(name):
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '"<>|*?:') or "soubor"
    if len(name) > 200:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:190] + dot + ext[:9]) if dot else name[:200]
    return name


def _flatten(img):
    """RGB s bílým pozadím místo průhlednosti (JPEG průhlednost neumí)."""
    from PIL import Image
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.getchannel("A"))
        return background
    return img.convert("RGB") if img.mode != "RGB" else img


def process_image(data):
    """Zmenší fotku (delší strana MAX_SIDE), otočí podle EXIF a uloží bez metadat (EXIF, GPS).

    PNG (snímky obrazovky, naskenované doklady) zůstane PNG, ostatní se uloží jako JPEG.
    Vrací (data, content_type, přípona, náhled jako JPEG).
    """
    from PIL import Image, ImageOps, UnidentifiedImageError
    Image.MAX_IMAGE_PIXELS = 80_000_000  # ochrana proti „dekompresní bombě“
    try:
        img = Image.open(io.BytesIO(data))
        source_format = img.format
        if source_format not in ("JPEG", "PNG", "WEBP", "MPO"):
            raise ValidationError("Podporované jsou fotky JPEG, PNG a WebP a soubory PDF.")
        img.load()
        img = ImageOps.exif_transpose(img)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        raise ValidationError("Soubor není platný obrázek.") from None
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    if source_format == "PNG":
        if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            img = img.convert("RGBA")
        img.save(out, "PNG", optimize=True)
        content_type, ext = "image/png", "png"
    else:
        _flatten(img).save(out, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
        content_type, ext = "image/jpeg", "jpg"
    thumb = _flatten(img.copy())
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.LANCZOS)
    thumb_out = io.BytesIO()
    thumb.save(thumb_out, "JPEG", quality=80, optimize=True)
    return out.getvalue(), content_type, ext, thumb_out.getvalue()


def _sniff(data):
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc", b"ftypheif"):
        return "heic"
    return "image"


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def prepare(filename, data):
    """Ověří a zpracuje jeden soubor: (název, data, content_type, přípona, náhled nebo None)."""
    if not data:
        raise ValidationError(f"Soubor {filename} je prázdný.")
    if len(data) > max_bytes():
        raise ValidationError(f"Soubor {filename} je větší než {config.ATTACHMENT_MAX_MB} MB.")
    kind = _sniff(data)
    if kind == "heic":
        raise ValidationError(f"Formát HEIC ({filename}) neumíme – vyberte fotku jako JPEG "
                              "(iPhone: Nastavení → Fotoaparát → Formáty → Nejkompatibilnější).")
    if kind == "pdf":
        return filename, data, "application/pdf", "pdf", None
    try:
        processed, content_type, ext, thumb = process_image(data)
    except ValidationError as e:
        raise ValidationError(f"{filename}: {e}") from None
    if ext == "jpg" and not filename.lower().endswith((".jpg", ".jpeg")):
        filename = filename.rsplit(".", 1)[0] + ".jpg"
    return filename, processed, content_type, ext, thumb


async def read_uploads(files):
    """[(název, data)] z UploadFile formuláře; prázdná pole přeskočí, hlídá velikost a počet."""
    result = []
    for upload in files:
        if not getattr(upload, "filename", None):
            continue
        data = await upload.read(max_bytes() + 1)
        name = _clean_filename(upload.filename)
        if len(data) > max_bytes():
            raise ValidationError(f"Soubor {name} je větší než {config.ATTACHMENT_MAX_MB} MB.")
        result.append((name, data))
    if len(result) > MAX_FILES:
        raise ValidationError(f"Najednou lze nahrát nejvýše {MAX_FILES} souborů.")
    return result


def prepare_all(uploads):
    """Zpracuje všechny soubory předem - při chybě jednoho se neuloží žádný."""
    return [prepare(name, data) for name, data in uploads]


def add(session, user, parent, prepared, description=None):
    """Uloží zpracované soubory (prepare_all) k objektu; přístup ověřuje volající."""
    description = (description or "").strip()[:200] or None
    parent_type = parent_type_of(parent)
    if parent_type in TIRE_PARENTS:
        vehicle_id, owner_id = None, _tire_of(parent).owner_id
    else:
        vehicle_id, owner_id = (parent.id if isinstance(parent, Vehicle) else parent.vehicle_id), None
    created, written = [], []
    try:
        for name, data, content_type, ext, thumb in prepared:
            attachment = Attachment(parent_type=parent_type, parent_id=parent.id, vehicle_id=vehicle_id,
                                    owner_id=owner_id, uploaded_by_id=user.id, filename=name,
                                    description=description, stored_name=f"{secrets.token_hex(16)}.{ext}",
                                    content_type=content_type, size=len(data), has_thumb=thumb is not None)
            _write(file_path(attachment), data)
            written.append(file_path(attachment))
            if thumb is not None:
                _write(thumb_path(attachment), thumb)
                written.append(thumb_path(attachment))
            session.add(attachment)
            created.append(attachment)
        session.commit()
    except Exception:
        session.rollback()
        _remove_files(written)
        raise
    return created


def update_description(session, attachment, description):
    attachment.description = (description or "").strip()[:200] or None
    session.commit()


def delete(session, attachment):
    session.delete(attachment)
    session.commit()


# ----------------------------------------------------------------------
# Úklid souborů - smazáním přílohy, záznamu nebo vozidla zmizí i soubory
# ----------------------------------------------------------------------

def _remove_files(paths):
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass


def _pending(session):
    return session.info.setdefault("attachment_files", [])


@event.listens_for(Session, "before_flush")
def _before_flush(session, flush_context, instances):
    deleted = list(session.deleted)
    with session.no_autoflush:
        for obj in deleted:
            if isinstance(obj, Attachment):
                _pending(session).extend([file_path(obj), thumb_path(obj)])
                continue
            parent_type = TYPE_OF_MODEL.get(type(obj))
            if parent_type is None or obj.id is None:
                continue
            query = session.query(Attachment).filter(Attachment.parent_type == parent_type,
                                                     Attachment.parent_id == obj.id)
            found = query.all()
            if isinstance(obj, Vehicle):
                found += session.query(Attachment).filter(Attachment.vehicle_id == obj.id).all()
            if isinstance(obj, Tire):  # i přílohy poškození pneumatiky
                defect_ids = [d.id for d in obj.defects]
                if defect_ids:
                    found += session.query(Attachment).filter(Attachment.parent_type == "tire_defect",
                                                              Attachment.parent_id.in_(defect_ids)).all()
            for attachment in found:
                if attachment not in session.deleted:
                    session.delete(attachment)
                    _pending(session).extend([file_path(attachment), thumb_path(attachment)])
        # záznam přesunutý k jinému vozidlu - přílohy jdou s ním
        for obj in list(session.dirty):
            parent_type = TYPE_OF_MODEL.get(type(obj))
            if parent_type is None or parent_type in TIRE_PARENTS or isinstance(obj, Vehicle):
                continue
            history = inspect(obj).attrs.vehicle_id.history
            if history.has_changes() and obj.vehicle_id is not None:
                for attachment in session.query(Attachment).filter(Attachment.parent_type == parent_type,
                                                                   Attachment.parent_id == obj.id):
                    attachment.vehicle_id = obj.vehicle_id


@event.listens_for(Session, "after_commit")
def _after_commit(session):
    paths = session.info.pop("attachment_files", None)
    if paths:
        _remove_files(paths)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session):
    session.info.pop("attachment_files", None)
