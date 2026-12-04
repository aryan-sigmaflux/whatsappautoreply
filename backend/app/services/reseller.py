"""
Reseller API (app.sigmaflux.chat): the accounts signed up on our white-label domain and their
subscription plans. Read-only here: we never call the plan-update endpoint, which spends credits.

Auth is the X-Reseller-Api-Key header. Responses are {"status": bool, "data": ..., "message"}.
Rate limit: 60 requests a minute per IP (429 past that).
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

_client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
PER_PAGE = 100
MAX_PAGES = 100  # 10,000 accounts; a guard against a paging bug looping forever
CACHE_SECONDS = 60


class ResellerError(Exception):
    pass


@dataclass
class Customer:
    id: int
    name: str
    phone: str
    email: str
    plan: str  # display name, e.g. "Basic Annual"
    plan_code: str  # e.g. "basic_annual", "free"
    is_paid: bool
    expires_at: datetime | None
    is_expired: bool


def _customer(row: dict) -> Customer:
    plan = row.get("plan") or {}
    expires = plan.get("expires_at")
    try:
        expires_at = datetime.fromisoformat(expires) if expires else None
    except (TypeError, ValueError):
        expires_at = None
    return Customer(
        id=int(row["id"]),
        name=str(row.get("name") or "").strip(),
        phone="".join(ch for ch in str(row.get("phone") or "") if ch.isdigit()),
        email=str(row.get("email") or ""),
        plan=str(plan.get("name") or plan.get("plan") or ""),
        plan_code=str(plan.get("plan") or ""),
        is_paid=bool(plan.get("is_paid")),
        expires_at=expires_at,
        is_expired=bool(plan.get("is_expired")),
    )


async def _get(path: str, params: dict) -> dict:
    key = get_settings().reseller_api_key
    if not key:
        raise ResellerError("RESELLER_API_KEY is not set on the server")
    url = f"{get_settings().reseller_base_url.rstrip('/')}{path}"
    headers = {"X-Reseller-Api-Key": key, "Accept": "application/json"}
    for attempt in range(3):
        try:
            res = await _client.get(url, params=params, headers=headers)
        except httpx.HTTPError as e:
            raise ResellerError(f"Could not reach the reseller API: {e}") from e
        if res.status_code == 429 and attempt < 2:
            await asyncio.sleep(20)
            continue
        break
    try:
        body = res.json()
    except ValueError:
        body = {}
    if res.status_code >= 400 or not isinstance(body, dict) or not body.get("status"):
        message = body.get("message") if isinstance(body, dict) else None
        raise ResellerError(f"Reseller API error (HTTP {res.status_code}): {message or res.text[:300]}")
    return body


_cache: dict[bool, tuple[float, list[Customer]]] = {}
_lock = asyncio.Lock()


async def customers(include_free: bool = False, fresh: bool = False) -> list[Customer]:
    """Every main account (the ones that hold a plan), paid only unless include_free.
    Cached for a minute so opening the tab doesn't eat into the rate limit."""
    async with _lock:
        cached = _cache.get(include_free)
        if cached and not fresh and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        params: dict = {"role": "main", "per_page": PER_PAGE}
        if not include_free:
            params["paid"] = 1
        out: list[Customer] = []
        page = 1
        while page <= MAX_PAGES:
            body = await _get("/users", {**params, "page": page})
            out.extend(_customer(row) for row in body.get("data") or [] if row.get("id") is not None)
            last = int((body.get("pagination") or {}).get("last_page") or 1)
            if page >= last:
                break
            page += 1
        _cache[include_free] = (time.monotonic(), out)
        return out
