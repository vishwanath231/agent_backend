"""Master Data API (/api/v1/master-data): standalone maintenance of the existing master tables (app/platform/mdm.py).

Read access follows the data's existing permissions (sales.read, procurement.read, customer.ar_view, sales.cost_view);
writes need a masterdata.*_write permission held by business owners and the administrator (never operators or auditors).
Every mutation needs the session's CSRF token; edits need If-Match (row_version). There is no delete endpoint.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import check_if_match, current_user
from app.core.errors import Invalid, NotFound
from app.db import get_db
from app.models.platform import User
from app.platform import mdm

router = APIRouter(prefix="/api/v1/master-data", tags=["master-data"])


class ValuesIn(BaseModel):
    values: dict


class StatusIn(BaseModel):
    active: bool
    reason: str


def _row(db: Session, t: mdm.T, pk: str):
    model_pk = getattr(t.model, t.pk)
    key = int(pk) if str(model_pk.type) == "INTEGER" and pk.isdigit() else pk
    row = db.get(t.model, key)
    if row is None:
        raise NotFound(f"{t.label}: {pk} not found")
    return row


def _coerce_all(t: mdm.T, raw: dict, *, creating: bool) -> dict:
    vals, errs = {}, []
    known = {f.name: f for f in t.writable}
    for k, v in raw.items():
        if k not in known:
            errs.append(f"{k}: not a maintainable field of {t.label}")
            continue
        try:
            vals[k] = mdm.coerce(known[k], v)
        except ValueError as e:
            errs.append(f"{k}: {e}")
    if errs:
        raise Invalid("; ".join(errs), code="VALIDATION_FAILED", extra={"errors": errs})
    if not creating:
        vals.pop(t.pk, None)  # the key never changes
    return vals


@router.get("/types")
def types(user: User = Depends(current_user)):
    return {"types": mdm.describe(user)}


@router.get("/{tname}")
def list_records(tname: str, request: Request, q: str | None = None, active: str = "all",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_read(user, t)
    filters = {k[2:]: v for k, v in request.query_params.items() if k.startswith("f_")}
    try:
        return mdm.list_rows(db, t, q=q, active=active, filters=filters)
    except ValueError as e:
        raise Invalid(f"filter: {e}") from None


@router.get("/{tname}/template")
def download_template(tname: str, format: str = "xlsx", user: User = Depends(current_user)):
    t = mdm.get_type(tname)
    mdm.require_read(user, t)
    data, ctype, name = mdm.template(t, format)
    return Response(data, media_type=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{tname}/export")
def export(tname: str, format: str = "csv", user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_read(user, t)
    data, ctype, name = mdm.export(db, t, format)
    return Response(data, media_type=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/{tname}/import/preview")
async def import_preview(tname: str, file: UploadFile = File(...), update_existing: bool = Form(False), mapping: str = Form(""),
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_write(user, t)
    data = await file.read()
    res = mdm.preview(db, t, file.filename or "", data, update_existing=update_existing, mapping=_mapping(mapping))
    db.rollback()  # preview never writes
    return res


@router.post("/{tname}/import/commit")
async def import_commit(tname: str, file: UploadFile = File(...), expected_sha256: str = Form(...), confirm: bool = Form(False),
                        update_existing: bool = Form(False), mapping: str = Form(""),
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_write(user, t)
    if not confirm:
        raise Invalid("explicit confirmation is required to import", code="CONFIRMATION_REQUIRED")
    data = await file.read()
    try:
        res = mdm.commit(db, t, file.filename or "", data, user, update_existing=update_existing, expected_sha256=expected_sha256,
                         mapping=_mapping(mapping))
        db.commit()
    except Exception:
        db.rollback()  # all or nothing
        raise
    return res


def _mapping(raw: str) -> dict | None:
    if not raw:
        return None
    try:
        m = json.loads(raw)
    except ValueError:
        raise Invalid("mapping must be a JSON object {\"file column\": \"field\"}") from None
    if not isinstance(m, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in m.items()):
        raise Invalid("mapping must be a JSON object {\"file column\": \"field\"}")
    return m


@router.get("/{tname}/{pk}")
def detail(tname: str, pk: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_read(user, t)
    row = _row(db, t, pk)
    return {"type": t.name, "record": mdm.serialize(t, row), "references": mdm.references(db, t, row),
            "history": [mdm.mask_audit_details(user, h) for h in mdm.history(db, t, row)],
            "can_write": mdm.can_write(user, t.name)}


@router.post("/{tname}", status_code=201)
def create(tname: str, body: ValuesIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_write(user, t)
    if not t.can_create:
        raise Invalid(f"{t.label}: records are not created here", code="CREATE_NOT_ALLOWED")
    vals = _coerce_all(t, body.values, creating=True)
    existing = mdm.find_by_key(db, t, vals)
    if existing is not None:
        raise Invalid(f"a {t.label} record with this key already exists ({getattr(existing, t.pk)}): edit it instead",
                      code="DUPLICATE", extra={"pk": str(getattr(existing, t.pk))})
    errs = mdm.validate(db, t, vals, None)
    if errs:
        raise Invalid("; ".join(errs), code="VALIDATION_FAILED", extra={"errors": errs})
    row, _ = mdm.write(db, t, None, vals, user.id, source="console")
    db.commit()
    return {"record": mdm.serialize(t, row)}


@router.patch("/{tname}/{pk}")
def update(tname: str, pk: str, body: ValuesIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_write(user, t)
    row = _row(db, t, pk)
    check_if_match(request, row.row_version)
    vals = _coerce_all(t, body.values, creating=False)
    errs = mdm.validate(db, t, vals, row)
    if errs:
        raise Invalid("; ".join(errs), code="VALIDATION_FAILED", extra={"errors": errs})
    row, changes = mdm.write(db, t, row, vals, user.id, source="console")
    db.commit()
    return {"record": mdm.serialize(t, row), "changed": sorted(changes)}


@router.post("/{tname}/{pk}/status")
def set_status(tname: str, pk: str, body: StatusIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = mdm.get_type(tname)
    mdm.require_write(user, t)
    row = _row(db, t, pk)
    check_if_match(request, row.row_version)
    mdm.set_active(db, t, row, body.active, user.id, body.reason)
    db.commit()
    return {"record": mdm.serialize(t, row)}
