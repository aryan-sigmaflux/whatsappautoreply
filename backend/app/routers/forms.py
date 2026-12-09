"""
WhatsApp Forms tab: WhatsApp Flows (Meta's in-chat forms) published in the workspace's GetGabs
account. Neither GetGabs' API nor ours can read flows from Meta, so each one is added by its
Flow ID; "Send test" is how the team checks the id (and the screen) actually open the form.

Triggers and flow steps copy flow_id / screen when the form is picked, so editing or deleting
a form here doesn't change what they send.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import workspace_or_404
from app.models import Flow, Trigger, WhatsAppForm, Workspace
from app.schemas import FormTestIn, WhatsAppFormIn, WhatsAppFormOut
from app.security import decrypt
from app.services import getgabs

router = APIRouter(prefix="/api/workspaces/{workspace_id}/forms", tags=["forms"])


async def _usage(db: AsyncSession, ws: Workspace) -> dict[str, list[str]]:
    """Meta flow id -> the triggers and flows that send it."""
    out: dict[str, list[str]] = {}
    triggers = await db.scalars(
        select(Trigger).where(Trigger.workspace_id == ws.id, Trigger.response_type == "whatsapp_form")
    )
    for t in triggers:
        out.setdefault(str(t.response.get("flow_id")), []).append(f"Trigger: {t.name}")
    for f in await db.scalars(select(Flow).where(Flow.workspace_id == ws.id).order_by(Flow.name)):
        sent = {
            str(((n.get("data") or {}).get("response") or {}).get("flow_id"))
            for n in f.graph.get("nodes", [])
            if n.get("type") == "form"
        }
        for flow_id in sent:
            out.setdefault(flow_id, []).append(f"Flow: {f.name}")
    return out


def _out(form: WhatsAppForm, usage: dict[str, list[str]]) -> WhatsAppFormOut:
    return WhatsAppFormOut(
        id=form.id,
        name=form.name,
        flow_id=form.flow_id,
        screen=form.screen or None,
        used_by=usage.get(form.flow_id, []),
        created_at=form.created_at,
        updated_at=form.updated_at,
    )


async def _get(db: AsyncSession, ws: Workspace, form_id: uuid.UUID) -> WhatsAppForm:
    form = await db.get(WhatsAppForm, form_id)
    if not form or form.workspace_id != ws.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Form not found")
    return form


async def _check_unique(db: AsyncSession, ws: Workspace, flow_id: str, skip: uuid.UUID | None = None) -> None:
    other = await db.scalar(
        select(WhatsAppForm).where(WhatsAppForm.workspace_id == ws.id, WhatsAppForm.flow_id == flow_id)
    )
    if other and other.id != skip:
        raise HTTPException(status.HTTP_409_CONFLICT, f'This Flow ID is already added as "{other.name}"')


@router.get("", response_model=list[WhatsAppFormOut])
async def list_forms(ws: Workspace = Depends(workspace_or_404), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(
        select(WhatsAppForm).where(WhatsAppForm.workspace_id == ws.id).order_by(WhatsAppForm.created_at.desc())
    )
    usage = await _usage(db, ws)
    return [_out(f, usage) for f in rows]


@router.post("", response_model=WhatsAppFormOut, status_code=status.HTTP_201_CREATED)
async def create_form(body: WhatsAppFormIn, ws: Workspace = Depends(workspace_or_404), db: AsyncSession = Depends(get_db)):
    await _check_unique(db, ws, body.flow_id)
    form = WhatsAppForm(workspace_id=ws.id, name=body.name, flow_id=body.flow_id, screen=body.screen or "")
    db.add(form)
    await db.commit()
    await db.refresh(form)
    return _out(form, await _usage(db, ws))


@router.put("/{form_id}", response_model=WhatsAppFormOut)
async def update_form(
    form_id: uuid.UUID, body: WhatsAppFormIn, ws: Workspace = Depends(workspace_or_404), db: AsyncSession = Depends(get_db)
):
    form = await _get(db, ws, form_id)
    await _check_unique(db, ws, body.flow_id, skip=form.id)
    form.name, form.flow_id, form.screen = body.name, body.flow_id, body.screen or ""
    await db.commit()
    await db.refresh(form)
    return _out(form, await _usage(db, ws))


@router.delete("/{form_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_form(form_id: uuid.UUID, ws: Workspace = Depends(workspace_or_404), db: AsyncSession = Depends(get_db)):
    await db.delete(await _get(db, ws, form_id))
    await db.commit()


@router.post("/{form_id}/test")
async def test_form(
    form_id: uuid.UUID, body: FormTestIn, ws: Workspace = Depends(workspace_or_404), db: AsyncSession = Depends(get_db)
):
    """Send the form to a number, to check WhatsApp opens it. Only reaches numbers that
    messaged the account in the last 24 hours (it's a service message)."""
    form = await _get(db, ws, form_id)
    key = decrypt(ws.api_key_encrypted) if ws.api_key_encrypted else None
    if not key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Add the GetGabs API key in Setup first")
    to = "".join(ch for ch in body.to if ch.isdigit())
    message = getgabs.build_message(
        "whatsapp_form",
        {
            "flow_id": form.flow_id,
            "screen": form.screen or None,
            "body": f"Test of the WhatsApp form \u201c{form.name}\u201d. Tap the button to open it.",
            "button_text": "Open form",
        },
    )
    try:
        result = await getgabs.send(key, to, message)
    except getgabs.GetGabsError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return {"ok": True, "result": result}
