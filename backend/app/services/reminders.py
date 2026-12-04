"""
Renewal reminders: a WhatsApp template to each reseller customer before their plan expires.

Only one workspace sends them (REMINDERS_WORKSPACE, its id or name). Once a day, at the
configured time (IST), the scheduler lists the customers from the reseller API and, for each,
works out the step that is due:

- Steps are days before expiry, e.g. [15, 7, 1, 0]. With d days left, the due step is the
  smallest step >= d. So a customer with 10 days left is on the 15-day step, and a missed day
  (server down, plan bought late) is caught up at the next run instead of skipped.
- Each step is sent at most once per subscription period (customer + expiry date, unique in
  reminder_sends). Renewing moves the expiry date, which starts the steps over.
- Expired plans, accounts without a phone number, and Free plans (unless include_free) get
  nothing. A failed send is retried at the next run, up to MAX_ATTEMPTS.
"""

import asyncio
import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import SessionLocal
from app.models import ReminderSend, ReminderSettings, Workspace
from app.schemas import ReminderConfig, ReminderPlanned, ReminderRunOut
from app.security import decrypt
from app.services import getgabs, reseller
from app.services.reseller import Customer

log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))  # India has no DST
MAX_ATTEMPTS = 3
CHECK_EVERY = 120  # seconds between scheduler checks
RETRY_AFTER = timedelta(minutes=15)  # after a run that couldn't start (reseller API down)
SEND_GAP = 0.3  # seconds between sends

_run_lock = asyncio.Lock()


def now_ist() -> datetime:
    return datetime.now(IST)


def is_reminders_workspace(ws: Workspace) -> bool:
    target = (get_settings().reminders_workspace or "").strip()
    if not target:
        return False
    return target == str(ws.id) or target.casefold() == ws.name.strip().casefold()


async def find_workspace(db: AsyncSession) -> Workspace | None:
    target = (get_settings().reminders_workspace or "").strip()
    if not target:
        return None
    try:
        return await db.get(Workspace, uuid.UUID(target))
    except ValueError:
        pass
    for ws in await db.scalars(select(Workspace).order_by(Workspace.created_at)):
        if is_reminders_workspace(ws):
            return ws
    return None


async def settings_row(db: AsyncSession, ws: Workspace) -> ReminderSettings:
    row = await db.get(ReminderSettings, ws.id)
    if not row:
        await db.execute(
            insert(ReminderSettings)
            .values(workspace_id=ws.id, config=ReminderConfig().model_dump())
            .on_conflict_do_nothing()
        )
        await db.commit()
        row = await db.get(ReminderSettings, ws.id)
    return row


def config_of(row: ReminderSettings) -> ReminderConfig:
    try:
        return ReminderConfig.model_validate(row.config or {})
    except ValueError:
        log.exception("Stored reminder config is invalid; using defaults")
        return ReminderConfig()


def run_time(cfg: ReminderConfig, day: date) -> datetime:
    hh, mm = (int(x) for x in cfg.send_time.split(":"))
    return datetime.combine(day, time(hh, mm), IST)


def next_run_at(row: ReminderSettings, cfg: ReminderConfig) -> datetime | None:
    if not cfg.enabled:
        return None
    now = now_ist()
    today = now.date()
    if row.last_run_on == today:
        return run_time(cfg, today + timedelta(days=1))
    return max(run_time(cfg, today), now)


# ── Who gets what ────────────────────────────────────


def days_left(expires_at: datetime, today: date) -> int:
    return (expires_at.astimezone(IST).date() - today).days


def skip_reason(c: Customer, cfg: ReminderConfig) -> str | None:
    if not c.expires_at:
        return "No expiry date"
    if not c.phone:
        return "No phone number"
    if not c.is_paid and not cfg.include_free:
        return "Free plan"
    return None


def step_for(left: int, steps: list[int]) -> int | None:
    """The step a customer with `left` days to go is on, or None (expired / too early)."""
    if left < 0:
        return None
    candidates = [s for s in steps if s >= left]
    return min(candidates) if candidates else None


def render_params(cfg: ReminderConfig, c: Customer, left: int) -> list[str]:
    values = {
        "{{name}}": c.name or "Customer",
        "{{expiry_date}}": c.expires_at.astimezone(IST).strftime("%d %b %Y") if c.expires_at else "",
        "{{days_left}}": str(left),
        "{{plan}}": c.plan,
        "{{phone}}": c.phone,
    }
    out = []
    for p in cfg.body_params:
        for k, v in values.items():
            p = p.replace(k, v)
        # WhatsApp rejects empty parameters
        out.append(p.strip() or "-")
    return out


async def sends_by_period(db: AsyncSession, ws: Workspace, since: date) -> dict[tuple[int, date], dict[int, ReminderSend]]:
    rows = await db.scalars(
        select(ReminderSend).where(ReminderSend.workspace_id == ws.id, ReminderSend.expires_on >= since)
    )
    out: dict[tuple[int, date], dict[int, ReminderSend]] = {}
    for r in rows:
        out.setdefault((r.customer_id, r.expires_on), {})[r.days_before] = r
    return out


def due(
    c: Customer, cfg: ReminderConfig, today: date, sent: dict[tuple[int, date], dict[int, ReminderSend]]
) -> tuple[int, int] | None:
    """(days_left, step) when this customer should get a reminder now."""
    if skip_reason(c, cfg):
        return None
    left = days_left(c.expires_at, today)
    step = step_for(left, cfg.days_before)
    if step is None:
        return None
    prev = sent.get((c.id, c.expires_at.astimezone(IST).date()), {}).get(step)
    if prev and (prev.status != "failed" or prev.attempts >= MAX_ATTEMPTS):
        return None
    return left, step


# ── Running ──────────────────────────────────────────


async def _claim(db: AsyncSession, ws: Workspace, c: Customer, step: int, sent_by: str) -> int | None:
    """Mark the reminder as being sent. None when it's already sent (or being sent)."""
    stmt = insert(ReminderSend).values(
        workspace_id=ws.id,
        customer_id=c.id,
        name=c.name[:255],
        phone=c.phone[:32],
        plan=c.plan[:255],
        expires_at=c.expires_at,
        expires_on=c.expires_at.astimezone(IST).date(),
        days_before=step,
        status="sending",
        attempts=1,
        sent_by=sent_by[:255],
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["workspace_id", "customer_id", "expires_on", "days_before"],
        set_={
            "status": "sending",
            "attempts": ReminderSend.attempts + 1,
            "error": None,
            "sent_by": sent_by[:255],
            "phone": c.phone[:32],
            "name": c.name[:255],
            "updated_at": datetime.now(timezone.utc),
        },
        where=(ReminderSend.status == "failed") & (ReminderSend.attempts < MAX_ATTEMPTS),
    ).returning(ReminderSend.id)
    claimed = await db.scalar(stmt)
    await db.commit()
    return claimed


async def run(db: AsyncSession, ws: Workspace, *, dry_run: bool, sent_by: str, scheduled: bool = False) -> ReminderRunOut:
    async with _run_lock:
        row = await settings_row(db, ws)
        cfg = config_of(row)
        api_key = decrypt(ws.api_key_encrypted) if ws.api_key_encrypted else None
        if not api_key and not dry_run:
            raise getgabs.GetGabsError(f"No GetGabs API key for {ws.name}. Add it in Setup.")

        custs = await reseller.customers(cfg.include_free, fresh=True)
        today = now_ist().date()
        sent = await sends_by_period(db, ws, today)

        planned: list[tuple[Customer, int, int, list[str]]] = []
        for c in custs:
            hit = due(c, cfg, today, sent)
            if hit:
                left, step = hit
                planned.append((c, left, step, render_params(cfg, c, left)))
        planned.sort(key=lambda p: p[0].expires_at)

        ok = failed = 0
        if not dry_run:
            for c, left, step, params in planned:
                send_id = await _claim(db, ws, c, step, sent_by)
                if send_id is None:
                    continue
                # populate_existing: a retried row may already be loaded with its old values
                rec = await db.get(ReminderSend, send_id, populate_existing=True)
                try:
                    res = await getgabs.send_template(
                        api_key,
                        c.phone,
                        sender=cfg.sender,
                        template=cfg.template_name,
                        language=cfg.language,
                        body_params=params,
                        campaign_id=cfg.campaign_id,
                        receiver_name=c.name,
                    )
                    rec.status = "sent"
                    rec.message_id = str((res.get("messages") or [{}])[0].get("id") or "")[:255] or None
                    ok += 1
                except getgabs.GetGabsError as e:
                    rec.status = "failed"
                    rec.error = str(e)
                    failed += 1
                except Exception as e:  # never leave a row stuck on "sending"
                    log.exception("Reminder send crashed")
                    rec.status = "failed"
                    rec.error = f"Error: {e}"
                    failed += 1
                await db.commit()
                await asyncio.sleep(SEND_GAP)

        if dry_run:
            summary = f"{len(planned)} reminder(s) due ({len(custs)} customers checked)"
        elif not planned:
            summary = f"Nothing due ({len(custs)} customers checked)"
        else:
            summary = f"Sent {ok}" + (f", {failed} failed" if failed else "") + f" ({len(custs)} customers checked)"

        if not dry_run:
            row.last_run_at = datetime.now(timezone.utc)
            row.last_run_summary = summary if scheduled else f"{summary} — run by {sent_by}"
            if scheduled:
                row.last_run_on = today
            await db.commit()

        return ReminderRunOut(
            dry_run=dry_run,
            customers=len(custs),
            planned=[
                ReminderPlanned(
                    customer_id=c.id, name=c.name, phone=c.phone, expires_at=c.expires_at, days_left=left, step=step, params=params
                )
                for c, left, step, params in planned
            ],
            sent=ok,
            failed=failed,
            summary=summary,
        )


async def scheduler() -> None:
    """Background task: run the reminders once a day at the configured time."""
    retry_at: datetime | None = None
    while True:
        try:
            await asyncio.sleep(CHECK_EVERY)
            if retry_at and now_ist() < retry_at:
                continue
            async with SessionLocal() as db:
                ws = await find_workspace(db)
                if not ws:
                    continue
                row = await settings_row(db, ws)
                cfg = config_of(row)
                now = now_ist()
                if not cfg.enabled or row.last_run_on == now.date() or now < run_time(cfg, now.date()):
                    continue
                try:
                    result = await run(db, ws, dry_run=False, sent_by="Schedule", scheduled=True)
                    retry_at = None
                    log.info("Reminders: %s", result.summary)
                except (reseller.ResellerError, getgabs.GetGabsError) as e:
                    await db.rollback()
                    retry_at = now_ist() + RETRY_AFTER
                    row = await settings_row(db, ws)
                    row.last_run_at = datetime.now(timezone.utc)
                    row.last_run_summary = f"Failed, retrying in 15 minutes: {e}"
                    await db.commit()
                    log.warning("Reminders run failed: %s", e)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Reminder scheduler error")
            retry_at = now_ist() + RETRY_AFTER
