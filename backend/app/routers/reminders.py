"""Reminders tab: renewal reminders for reseller customers. Only the REMINDERS_WORKSPACE has it."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.deps import current_user, workspace_or_404
from app.models import ReminderSend, User, Workspace
from app.schemas import (
    ReminderConfig,
    ReminderCustomerOut,
    ReminderRunIn,
    ReminderRunOut,
    ReminderSendOut,
    ReminderStateOut,
    ReminderTestIn,
)
from app.security import decrypt
from app.services import getgabs, reminders, reseller

router = APIRouter(prefix="/api/workspaces/{workspace_id}/reminders", tags=["reminders"])


async def reminders_workspace(ws: Workspace = Depends(workspace_or_404)) -> Workspace:
    if not reminders.is_reminders_workspace(ws):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminders aren't available for this account")
    return ws


async def _state(db: AsyncSession, ws: Workspace) -> ReminderStateOut:
    row = await reminders.settings_row(db, ws)
    cfg = reminders.config_of(row)
    return ReminderStateOut(
        config=cfg,
        has_reseller_key=bool(get_settings().reseller_api_key),
        has_api_key=bool(ws.api_key_encrypted),
        last_run_at=row.last_run_at,
        last_run_summary=row.last_run_summary,
        next_run_at=reminders.next_run_at(row, cfg),
    )


@router.get("", response_model=ReminderStateOut)
async def get_state(ws: Workspace = Depends(reminders_workspace), db: AsyncSession = Depends(get_db)):
    return await _state(db, ws)


@router.put("/config", response_model=ReminderStateOut)
async def save_config(
    body: ReminderConfig, ws: Workspace = Depends(reminders_workspace), db: AsyncSession = Depends(get_db)
):
    row = await reminders.settings_row(db, ws)
    row.config = body.model_dump()
    await db.commit()
    return await _state(db, ws)


@router.get("/customers", response_model=list[ReminderCustomerOut])
async def list_customers(
    fresh: bool = False, ws: Workspace = Depends(reminders_workspace), db: AsyncSession = Depends(get_db)
):
    """Customers from the reseller API with where each one is in the reminder steps."""
    cfg = reminders.config_of(await reminders.settings_row(db, ws))
    try:
        custs = await reseller.customers(cfg.include_free, fresh=fresh)
    except reseller.ResellerError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    today = reminders.now_ist().date()
    sent = await reminders.sends_by_period(db, ws, today - timedelta(days=400))
    out = []
    for c in custs:
        left = reminders.days_left(c.expires_at, today) if c.expires_at else None
        period = sent.get((c.id, c.expires_at.astimezone(reminders.IST).date()), {}) if c.expires_at else {}
        hit = reminders.due(c, cfg, today, sent)
        out.append(
            ReminderCustomerOut(
                id=c.id,
                name=c.name,
                phone=c.phone,
                email=c.email,
                plan=c.plan,
                is_paid=c.is_paid,
                expires_at=c.expires_at,
                is_expired=c.is_expired or (left is not None and left < 0),
                days_left=left,
                due_step=hit[1] if hit else None,
                skip_reason=reminders.skip_reason(c, cfg),
                sent_steps=sorted((d for d, r in period.items() if r.status == "sent"), reverse=True),
            )
        )
    return out


@router.get("/sends", response_model=list[ReminderSendOut])
async def list_sends(
    q: str = Query(default="", max_length=100),
    before: int | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    ws: Workspace = Depends(reminders_workspace),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ReminderSend).where(ReminderSend.workspace_id == ws.id)
    if before is not None:
        stmt = stmt.where(ReminderSend.id < before)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(ReminderSend.name.ilike(like) | ReminderSend.phone.ilike(like))
    return list(await db.scalars(stmt.order_by(ReminderSend.id.desc()).limit(limit)))


@router.post("/run", response_model=ReminderRunOut)
async def run_now(
    body: ReminderRunIn,
    ws: Workspace = Depends(reminders_workspace),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Send every reminder that is due right now (dry_run: only list them). Already-sent
    steps are never sent again, so this is safe to press twice."""
    try:
        return await reminders.run(db, ws, dry_run=body.dry_run, sent_by=user.name)
    except (reseller.ResellerError, getgabs.GetGabsError) as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e


@router.post("/test")
async def test_send(body: ReminderTestIn, ws: Workspace = Depends(reminders_workspace)):
    """Send the template once to any number with sample values, to check the settings."""
    key = decrypt(ws.api_key_encrypted) if ws.api_key_encrypted else None
    if not key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Add the GetGabs API key in Setup first")
    cfg = body.config
    step = cfg.days_before[0]
    expires = reminders.now_ist() + timedelta(days=step)
    sample = reseller.Customer(
        id=0, name="Test", phone="", email="", plan="Basic Annual", plan_code="basic_annual",
        is_paid=True, expires_at=expires, is_expired=False,
    )
    params = reminders.render_params(cfg, sample, step)
    to = "".join(ch for ch in body.to if ch.isdigit())
    try:
        await getgabs.send_template(
            key, to, sender=cfg.sender, template=cfg.template_name, language=cfg.language,
            body_params=params, campaign_id=cfg.campaign_id, receiver_name="Test",
        )
    except getgabs.GetGabsError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return {"ok": True, "params": params}
