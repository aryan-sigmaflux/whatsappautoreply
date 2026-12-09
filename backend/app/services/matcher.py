"""
Picks the one trigger that answers an inbound message.

Priority, highest first (same as GetGabs):
  1. Equals   — the whole message equals a keyword
  2. Contains — the message contains a keyword (longest keyword wins)
  3. Any      — fallback for every message
Within a level, a trigger restricted to the message's source beats an
unrestricted one, and the oldest trigger breaks any remaining tie.
Matching ignores case and repeated whitespace.
"""

import json
from dataclasses import dataclass

from app.models import Trigger

_LEVEL = {"equals": 0, "contains": 1, "any": 2}


@dataclass
class Match:
    trigger: Trigger
    keyword: str | None
    reason: str


def normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def extract_text(payload: dict) -> str:
    """The text to match against. Button and list taps arrive as a JSON string
    in message_text; their visible title is what we match on."""
    raw = payload.get("message_text")
    if not isinstance(raw, str):
        return ""
    message_type = str(payload.get("message_type") or "").lower()
    if message_type in ("image", "video", "audio", "document", "sticker"):
        return ""  # message_text is the media URL
    if message_type not in ("button", "interactive") and not raw.lstrip().startswith("{"):
        return raw
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if not isinstance(data, dict):
        return raw
    interactive = data.get("interactive") or {}
    for candidate in (
        (data.get("button") or {}).get("text"),
        (data.get("button") or {}).get("payload"),
        (interactive.get("button_reply") or {}).get("title"),
        (interactive.get("list_reply") or {}).get("title"),
        (data.get("button_reply") or {}).get("title"),
        (data.get("list_reply") or {}).get("title"),
        data.get("text") if isinstance(data.get("text"), str) else (data.get("text") or {}).get("body"),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    return raw


@dataclass
class Tap:
    """A tap on a Quick Reply button or List row."""

    option_id: str | None  # the id we sent with the button/row, when GetGabs passes it on
    title: str


def extract_tap(payload: dict) -> Tap | None:
    """The tapped option, or None when the message isn't a button or list tap."""
    raw = payload.get("message_text")
    message_type = str(payload.get("message_type") or "").lower()
    if not isinstance(raw, str):
        return None
    data = None
    if raw.lstrip().startswith("{"):
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
    if isinstance(data, dict):
        interactive = data.get("interactive") if isinstance(data.get("interactive"), dict) else {}
        for reply in (
            interactive.get("button_reply"),
            interactive.get("list_reply"),
            data.get("button_reply"),
            data.get("list_reply"),
        ):
            if isinstance(reply, dict) and (reply.get("id") or reply.get("title")):
                option_id = reply.get("id")
                return Tap(str(option_id) if option_id else None, str(reply.get("title") or ""))
    if message_type in ("button", "interactive"):
        return Tap(None, extract_text(payload))
    return None


def sender(payload: dict) -> tuple[str, str]:
    """(contact number, profile name). A form submission names the contact in userInfo."""
    info = payload.get("userInfo") if isinstance(payload.get("userInfo"), dict) else {}
    raw = payload.get("message_from") or payload.get("profile_wa_id") or info.get("receiver") or ""
    contact = "".join(ch for ch in str(raw) if ch.isdigit())
    name = str(payload.get("profile_name") or info.get("profile_name") or "").strip()
    return contact, name


@dataclass
class FormReply:
    """A submitted WhatsApp Form (WhatsApp Flow)."""

    flow_id: str | None  # Meta's flow id, when the payload says which form it was
    flow_name: str
    reply_to: str | None  # id of the message whose form button was used
    answers: list[tuple[str, str]]

    def summary(self) -> str:
        parts = ", ".join(f"{k}: {v}" for k, v in self.answers)
        label = f"Form submitted: {self.flow_name}" if self.flow_name else "Form submitted"
        return f"{label} — {parts}" if parts else label


def _answer(value) -> str:
    if isinstance(value, list):
        return ", ".join(_answer(v) for v in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def _answers(data) -> list[tuple[str, str]]:
    entries = [data] if isinstance(data, dict) else data if isinstance(data, list) else []
    out = [(str(k), _answer(v)) for entry in entries if isinstance(entry, dict) for k, v in entry.items()]
    return out[:100]


def extract_form(payload: dict) -> FormReply | None:
    """The submitted form, or None when the payload isn't a form submission.

    Two shapes are understood:
    - GetGabs' form webhook: {userInfo: {receiver, profile_name}, flow_id, flow_name,
      targetedMsgId, data: [{field: [answers]}, ...]} (no message_id or direction).
    - Meta's nfm_reply, forwarded like other messages: message_text is a JSON string with
      interactive.nfm_reply.response_json (a JSON string of the answers + flow_token).
    """
    if isinstance(payload.get("userInfo"), dict) and ("flow_id" in payload or "data" in payload):
        return FormReply(
            flow_id=str(payload.get("flow_id") or "").strip() or None,
            flow_name=str(payload.get("flow_name") or "").strip(),
            reply_to=str(payload.get("targetedMsgId") or payload.get("targeted_message_id") or "") or None,
            answers=_answers(payload.get("data")),
        )
    raw = payload.get("message_text")
    if not isinstance(raw, str) or "nfm_reply" not in raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    interactive = data.get("interactive") if isinstance(data.get("interactive"), dict) else {}
    nfm = interactive.get("nfm_reply") or data.get("nfm_reply")
    if not isinstance(nfm, dict):
        return None
    response = nfm.get("response_json")
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except ValueError:
            response = {}
    if not isinstance(response, dict):
        response = {}
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    reply_to = context.get("id") or payload.get("targeted_message_id")
    return FormReply(
        flow_id=None,
        flow_name=str(nfm.get("name") or "").strip() if nfm.get("name") != "flow" else "",
        reply_to=str(reply_to) if reply_to else None,
        answers=_answers({k: v for k, v in response.items() if k != "flow_token"}),
    )


def find_match(triggers: list[Trigger], text: str, source: str | None) -> Match | None:
    message = normalize(text)
    source_norm = normalize(source or "")
    best: tuple[tuple, Match] | None = None

    for t in triggers:
        if not t.is_active:
            continue
        if t.source:
            if not source_norm or normalize(t.source) not in source_norm:
                continue

        keyword = None
        if t.match_type == "equals":
            keyword = next((k for k in t.keywords if normalize(k) == message and message), None)
            if keyword is None:
                continue
            reason = f'Message equals "{keyword}"'
            kw_len = 0
        elif t.match_type == "contains":
            hits = [k for k in t.keywords if normalize(k) and normalize(k) in message]
            if not hits:
                continue
            keyword = max(hits, key=lambda k: len(normalize(k)))
            reason = f'Message contains "{keyword}"'
            kw_len = len(normalize(keyword))
        elif t.match_type == "any":
            reason = "Any message (no keyword matched)"
            kw_len = 0
        else:
            continue

        if t.source:
            reason += f' · source "{t.source}"'
        rank = (_LEVEL[t.match_type], 0 if t.source else 1, -kw_len, t.created_at)
        if best is None or rank < best[0]:
            best = (rank, Match(t, keyword, reason))

    return best[1] if best else None
