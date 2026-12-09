import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

# ── Auth ─────────────────────────────────────────────


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    name: str


class TokenOut(BaseModel):
    access_token: str
    user: UserOut


# ── Workspaces ───────────────────────────────────────


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    # Omit (or null) to keep the stored key; empty string clears it.
    api_key: str | None = None
    is_active: bool = True


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    is_active: bool
    # This is the account that sends renewal reminders (shows the Reminders tab).
    has_reminders: bool = False
    has_api_key: bool
    api_key_masked: str | None
    webhook_url: str
    last_webhook_at: datetime | None
    created_at: datetime


class TestSendIn(BaseModel):
    to: str = Field(min_length=6, max_length=20)
    text: str = Field(min_length=1, max_length=4096)


# ── Trigger responses ────────────────────────────────
# Limits follow WhatsApp's own; GetGabs passes these payloads straight through.

MediaType = Literal["image", "video", "audio", "document"]


class Header(BaseModel):
    type: Literal["none", "text", "image", "video", "document"] = "none"
    text: str | None = Field(default=None, max_length=60)
    url: str | None = None
    filename: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.type == "text" and not (self.text or "").strip():
            raise ValueError("Header text is required")
        if self.type in ("image", "video", "document") and not self.url:
            raise ValueError("Header media file is required")
        return self


class TextResponse(BaseModel):
    body: str = Field(min_length=1, max_length=4096)


class FileResponse(BaseModel):
    media_type: MediaType
    url: str = Field(min_length=1)
    filename: str | None = None
    caption: str | None = Field(default=None, max_length=1024)


class ReplyButton(BaseModel):
    id: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=20)


class QuickReplyResponse(BaseModel):
    header: Header = Header()
    body: str = Field(min_length=1, max_length=1024)
    footer: str | None = Field(default=None, max_length=60)
    buttons: list[ReplyButton] = Field(min_length=1, max_length=3)


class CtaUrlResponse(BaseModel):
    header: Header = Header()
    body: str = Field(min_length=1, max_length=1024)
    footer: str | None = Field(default=None, max_length=60)
    display_text: str = Field(min_length=1, max_length=20)
    url: str = Field(min_length=1)


class ListRow(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=24)
    description: str | None = Field(default=None, max_length=72)


class ListSection(BaseModel):
    title: str = Field(min_length=1, max_length=24)
    rows: list[ListRow] = Field(min_length=1)


class ListResponse(BaseModel):
    header_text: str | None = Field(default=None, max_length=60)
    body: str = Field(min_length=1, max_length=1024)
    footer: str | None = Field(default=None, max_length=60)
    button_text: str = Field(min_length=1, max_length=20)
    sections: list[ListSection] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def _check(self):
        if sum(len(s.rows) for s in self.sections) > 10:
            raise ValueError("A list can have at most 10 rows in total")
        return self


class LocationResponse(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    name: str | None = None
    address: str | None = None


class FlowRefResponse(BaseModel):
    """A trigger that starts a flow instead of sending one message."""

    flow_id: uuid.UUID


def _clean_meta_flow_id(value: str) -> str:
    value = (value or "").strip()
    if not value.isdigit() or len(value) > 32:
        raise ValueError("The Flow ID is the number WhatsApp gives the flow, e.g. 1304845874860945")
    return value


def _clean_screen(value: str | None) -> str | None:
    value = (value or "").strip()
    if value and not all(ch.isalnum() or ch == "_" for ch in value):
        raise ValueError("The screen ID has only letters, digits and underscores, e.g. WELCOME_SCREEN")
    return value or None


class WhatsAppFormResponse(BaseModel):
    """Sends a WhatsApp Flow (Meta's in-chat form). flow_id is Meta's id for the flow; it,
    flow_name and screen are copied from the WhatsApp Forms tab when the form is picked."""

    flow_id: str
    flow_name: str | None = Field(default=None, max_length=255)
    # The screen the form opens on; empty lets WhatsApp open the flow's first screen.
    screen: str | None = Field(default=None, max_length=128)
    header: Header = Header()
    body: str = Field(min_length=1, max_length=1024)
    footer: str | None = Field(default=None, max_length=60)
    button_text: str = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _check(self):
        self.flow_id = _clean_meta_flow_id(self.flow_id)
        self.screen = _clean_screen(self.screen)
        return self


RESPONSE_MODELS: dict[str, type[BaseModel]] = {
    "text": TextResponse,
    "file": FileResponse,
    "quick_reply": QuickReplyResponse,
    "cta_url": CtaUrlResponse,
    "list": ListResponse,
    "location": LocationResponse,
    "flow": FlowRefResponse,
    "whatsapp_form": WhatsAppFormResponse,
}

ResponseType = Literal["text", "file", "quick_reply", "cta_url", "list", "location", "flow", "whatsapp_form"]
MatchType = Literal["equals", "contains", "any"]


# ── Triggers ─────────────────────────────────────────


class TriggerIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    match_type: MatchType
    keywords: list[str] = []
    source: str | None = Field(default=None, max_length=64)
    response_type: ResponseType
    response: dict
    is_active: bool = True

    @model_validator(mode="after")
    def _check(self):
        self.keywords = list(dict.fromkeys(k.strip() for k in self.keywords if k.strip()))
        if self.match_type == "any":
            self.keywords = []
        elif not self.keywords:
            raise ValueError("Add at least one keyword")
        self.source = (self.source or "").strip() or None
        # Normalise the payload through its model so only known fields are stored.
        self.response = RESPONSE_MODELS[self.response_type].model_validate(self.response).model_dump(
            mode="json", exclude_none=True
        )
        return self


class TriggerStatusIn(BaseModel):
    is_active: bool


class BulkDeleteIn(BaseModel):
    ids: list[uuid.UUID]


class TriggerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    match_type: str
    keywords: list[str]
    source: str | None
    response_type: str
    response: dict
    is_active: bool
    created_at: datetime
    updated_at: datetime
    created_by: UserOut | None
    updated_by: UserOut | None


class TryMessageIn(BaseModel):
    message: str = Field(default="", max_length=4096)
    message_type: Literal["text", "button", "media"] = "text"
    source: str | None = None


class TryMessageOut(BaseModel):
    trigger: TriggerOut | None
    matched_keyword: str | None
    reason: str


# ── Flows ────────────────────────────────────────────


class FlowNode(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["start", "send", "buttons", "list", "question", "form"]
    position: dict = {}
    data: dict = {}


class FlowEdge(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    source: str
    target: str
    sourceHandle: str | None = None


class FlowGraph(BaseModel):
    nodes: list[FlowNode] = Field(max_length=300)
    edges: list[FlowEdge] = Field(default=[], max_length=1000)


class FlowCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None


class FlowImportIn(BaseModel):
    """A flow uploaded as JSON in the Flow Builder. It is saved as a Draft."""

    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    graph: FlowGraph


class FlowIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    status: Literal["active", "draft"] = "draft"
    graph: FlowGraph


class FlowTriggerRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    match_type: str
    keywords: list[str]
    is_active: bool


class FlowSummaryOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    status: str
    node_count: int
    triggers: list[FlowTriggerRef]
    created_at: datetime
    updated_at: datetime
    created_by: UserOut | None
    updated_by: UserOut | None


class FlowOut(FlowSummaryOut):
    graph: dict


class SimulateIn(BaseModel):
    graph: FlowGraph
    # The node waiting for a reply; null starts the flow from the top.
    waiting_node_id: str | None = None
    message: str = Field(default="", max_length=4096)
    # Set when the tester taps a button/row (on any message, not only the waiting one).
    option_id: str | None = Field(default=None, max_length=200)
    # Set when the tester submits the WhatsApp Form sent by this step.
    submitted_node_id: str | None = Field(default=None, max_length=64)


class SimulateOutput(BaseModel):
    node_id: str
    response_type: str
    response: dict


class SimulateOut(BaseModel):
    outputs: list[SimulateOutput]
    waiting_node_id: str | None
    note: str | None = None


# ── WhatsApp Forms ───────────────────────────────────
# WhatsApp Flows (Meta's in-chat forms) published in the GetGabs account, added by their id.


class WhatsAppFormIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    flow_id: str
    screen: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _check(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Give the form a name")
        self.flow_id = _clean_meta_flow_id(self.flow_id)
        self.screen = _clean_screen(self.screen)
        return self


class WhatsAppFormOut(BaseModel):
    id: uuid.UUID
    name: str
    flow_id: str
    screen: str | None
    # Triggers and flows that send this form ("Trigger: X", "Flow: Y").
    used_by: list[str]
    created_at: datetime
    updated_at: datetime


class FormTestIn(BaseModel):
    to: str = Field(min_length=6, max_length=20)


# ── Chats ────────────────────────────────────────────


class ChatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    contact: str
    name: str
    last_inbound_at: datetime | None
    last_message_at: datetime
    last_preview: str
    # The contact wrote in the last 24 hours, so a message can be sent by hand.
    window_open: bool = False
    window_closes_at: datetime | None = None


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    direction: str
    kind: str
    content: dict
    sent_by: str | None
    error: str | None
    created_at: datetime


class ChatDetailOut(BaseModel):
    chat: ChatOut
    messages: list[ChatMessageOut]


class WebhookLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    contact: str
    name: str
    message_type: str
    text: str
    payload: dict
    status: str
    result: str | None
    created_at: datetime


class ChatSendIn(BaseModel):
    """A message typed in the Chats tab: text, or a file with an optional caption."""

    response_type: Literal["text", "file"]
    response: dict

    @model_validator(mode="after")
    def _check(self):
        self.response = RESPONSE_MODELS[self.response_type].model_validate(self.response).model_dump(
            mode="json", exclude_none=True
        )
        return self


# ── Reminders ────────────────────────────────────────
# Renewal reminders: WhatsApp templates sent to reseller customers before their plan expires.

# Placeholders a template parameter can use.
REMINDER_VARIABLES = ("{{name}}", "{{expiry_date}}", "{{days_left}}", "{{plan}}", "{{phone}}")


class ReminderConfig(BaseModel):
    enabled: bool = False
    # Send a reminder this many days before expiry (0 = the day it expires).
    days_before: list[int] = Field(default_factory=lambda: [15, 7, 1, 0], min_length=1, max_length=10)
    # Time of day (IST) the daily run starts.
    send_time: str = Field(default="10:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    template_name: str = Field(default="renewal_template", min_length=1, max_length=255)
    language: str = Field(default="en_US", min_length=2, max_length=16)
    sender: str = Field(default="919082583422", max_length=20)
    campaign_id: str = Field(default="", max_length=255)
    # The template's body variables {{1}}, {{2}}, ... in order.
    body_params: list[str] = Field(default_factory=lambda: ["{{name}}", "{{expiry_date}}"], max_length=10)
    # Also remind accounts on the Free plan (off: paid plans only).
    include_free: bool = False

    @model_validator(mode="after")
    def _check(self):
        if any(d < 0 or d > 365 for d in self.days_before):
            raise ValueError("Days before expiry must be between 0 and 365")
        self.days_before = sorted(set(self.days_before), reverse=True)
        self.sender = "".join(ch for ch in self.sender if ch.isdigit())
        if not self.sender:
            raise ValueError("Sender number is required")
        self.template_name = self.template_name.strip()
        self.campaign_id = self.campaign_id.strip()
        self.body_params = [p.strip() for p in self.body_params]
        if any(not p for p in self.body_params):
            raise ValueError("Template variables can't be empty")
        return self


class ReminderStateOut(BaseModel):
    config: ReminderConfig
    has_reseller_key: bool
    has_api_key: bool
    last_run_at: datetime | None
    last_run_summary: str | None
    # When the schedule runs next (null while it's off).
    next_run_at: datetime | None
    variables: list[str] = list(REMINDER_VARIABLES)


class ReminderSendOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    name: str
    phone: str
    plan: str
    expires_at: datetime
    days_before: int
    status: str
    attempts: int
    error: str | None
    sent_by: str
    created_at: datetime
    updated_at: datetime


class ReminderCustomerOut(BaseModel):
    id: int
    name: str
    phone: str
    email: str
    plan: str
    is_paid: bool
    expires_at: datetime | None
    is_expired: bool
    days_left: int | None
    # The step due now and not sent yet (what the next run sends), else null.
    due_step: int | None
    # Why this customer is never reminded (no phone, free plan, ...), else null.
    skip_reason: str | None
    sent_steps: list[int]


class ReminderRunIn(BaseModel):
    # True: only report who would get a reminder, send nothing.
    dry_run: bool = False


class ReminderPlanned(BaseModel):
    customer_id: int
    name: str
    phone: str
    expires_at: datetime
    days_left: int
    step: int
    params: list[str]


class ReminderRunOut(BaseModel):
    dry_run: bool
    customers: int
    planned: list[ReminderPlanned]
    sent: int
    failed: int
    summary: str


class ReminderTestIn(BaseModel):
    to: str = Field(min_length=6, max_length=20)
    # The settings being edited (not yet saved), so a test checks exactly what will be sent.
    config: ReminderConfig
