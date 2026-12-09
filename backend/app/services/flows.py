"""
Flow engine: walks a flow graph. Pure functions — no database, no sending — so the
webhook and the builder's Test panel run exactly the same logic.

Node types (node["data"] shape):
  start     {}                                         one per flow, output "next"
  send      {response_type, response}                  text | file | cta_url | location, output "next"
  buttons   {response: QuickReplyResponse}             waits; one output per button id + "default"
  list      {response: ListResponse}                   waits; one output per row id + "default"
  question  {body, cases: [{id, match_type, keywords}]} waits; one output per case id + "default"
  form      {response: WhatsAppFormResponse}           sends a WhatsApp Form and waits; outputs
                                                       "submitted" + "default" (typed instead)

Edges are React Flow edges; sourceHandle is the output name ("next", an option id or "default").
Sending nodes chain straight through to the next node; a waiting node sends its message
and stops until the contact replies. A node with nothing connected ends the flow.
"""

import secrets
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.schemas import RESPONSE_MODELS, FlowGraph, ListResponse, QuickReplyResponse, WhatsAppFormResponse
from app.services.matcher import normalize

WAITING = {"buttons", "list", "question", "form"}
SEND_TYPES = {"text", "file", "cta_url", "location"}
# Stops a loop of sending nodes from messaging a customer forever.
MAX_STEPS = 25

_LABEL = {
    "start": "Trigger",
    "send": "Send Message",
    "buttons": "Quick Reply",
    "list": "Interactive List",
    "question": "Question",
    "form": "WhatsApp Form",
}
_SEND_LABEL = {"text": "Send Message", "file": "Media / File", "cta_url": "CTA URL Button", "location": "Location"}


@dataclass
class Step:
    outputs: list[dict] = field(default_factory=list)  # {node_id, response_type, response}
    waiting: str | None = None


def _buttons(node: dict) -> list[dict]:
    return ((node.get("data") or {}).get("response") or {}).get("buttons") or []


def _rows(node: dict) -> list[dict]:
    sections = ((node.get("data") or {}).get("response") or {}).get("sections") or []
    return [row for s in sections for row in (s.get("rows") or [])]


def _cases(node: dict) -> list[dict]:
    return (node.get("data") or {}).get("cases") or []


def handles(node: dict) -> list[str]:
    kind = node.get("type")
    if kind in ("start", "send"):
        return ["next"]
    if kind == "form":
        return ["submitted", "default"]
    if kind == "buttons":
        options = _buttons(node)
    elif kind == "list":
        options = _rows(node)
    elif kind == "question":
        options = _cases(node)
    else:
        return []
    return [o["id"] for o in options if o.get("id")] + ["default"]


def start_node(graph: dict) -> dict | None:
    return next((n for n in graph.get("nodes", []) if n.get("type") == "start"), None)


def next_target(graph: dict, node_id: str, handle: str) -> str | None:
    for e in graph.get("edges", []):
        if e.get("source") == node_id and (e.get("sourceHandle") or "next") == handle:
            return e.get("target")
    return None


def message_for(node: dict) -> tuple[str, dict] | None:
    data = node.get("data") or {}
    kind = node.get("type")
    if kind == "send" and data.get("response_type") in SEND_TYPES:
        return data["response_type"], data.get("response") or {}
    if kind == "buttons":
        return "quick_reply", data.get("response") or {}
    if kind == "list":
        return "list", data.get("response") or {}
    if kind == "question" and (data.get("body") or "").strip():
        return "text", {"body": data["body"]}
    if kind == "form":
        return "whatsapp_form", data.get("response") or {}
    return None


def run(graph: dict, node_id: str | None) -> Step:
    """Send from node_id onwards until a node waits for a reply or the path ends."""
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    step = Step()
    for _ in range(MAX_STEPS):
        node = nodes.get(node_id) if node_id else None
        if node is None:
            return step
        if msg := message_for(node):
            step.outputs.append({"node_id": node["id"], "response_type": msg[0], "response": msg[1]})
        if node["type"] in WAITING:
            step.waiting = node["id"]
            return step
        node_id = next_target(graph, node["id"], "next")
    return step


def start(graph: dict) -> Step:
    s = start_node(graph)
    return run(graph, next_target(graph, s["id"], "next")) if s else Step()


def _options(node: dict) -> list[dict]:
    kind = node.get("type")
    return _buttons(node) if kind == "buttons" else _rows(node) if kind == "list" else []


def choose(node: dict, text: str) -> str | None:
    """Which option of a waiting node this reply picks, if any."""
    kind = node.get("type")
    message = normalize(text)
    if not message:
        return None
    if kind in ("buttons", "list"):
        for o in _options(node):
            if normalize(o.get("title") or "") == message or o.get("id") == text.strip():
                return o["id"]
        return None
    if kind == "question":
        for case in _cases(node):
            keywords = [normalize(k) for k in case.get("keywords") or [] if normalize(k)]
            if case.get("match_type") == "contains":
                hit = any(k in message for k in keywords)
            else:
                hit = message in keywords
            if hit:
                return case["id"]
    return None


def option_by_id(graph: dict, option_id: str | None) -> tuple[str, str] | None:
    """(node id, option id) of the Quick Reply button or List row with this id, anywhere in the flow.

    Option ids are unique, so this finds the exact message a contact tapped, even an old one
    they scrolled back up to."""
    if not option_id:
        return None
    for node in graph.get("nodes", []):
        if any(o.get("id") == option_id for o in _options(node)):
            return node["id"], option_id
    return None


def option_by_title(graph: dict, title: str, skip: str | None = None) -> tuple[str, str] | None:
    """Like option_by_id, for taps that arrive without an id: only when exactly one button or
    row in the flow (other than on step `skip`) has this title, so a shared "Back" never guesses."""
    message = normalize(title)
    if not message:
        return None
    hits = [
        (node["id"], o["id"])
        for node in graph.get("nodes", [])
        if node.get("id") != skip
        for o in _options(node)
        if o.get("id") and normalize(o.get("title") or "") == message
    ]
    return hits[0] if len(hits) == 1 else None


def form_step(graph: dict, waiting_id: str | None, flow_id: str | None) -> str | None:
    """The WhatsApp Form step a submission belongs to: the waiting step, when it sent this
    form (or the submission doesn't say which form it was); otherwise the only step in the
    flow that sends this form, so submitting an older form message still continues."""
    def sends(node: dict | None) -> bool:
        if not node or node.get("type") != "form":
            return False
        sent = str(((node.get("data") or {}).get("response") or {}).get("flow_id") or "")
        return not flow_id or sent == flow_id

    nodes = graph.get("nodes", [])
    waiting = next((n for n in nodes if n.get("id") == waiting_id), None) if waiting_id else None
    if sends(waiting):
        return waiting_id
    if not flow_id:
        return None
    hits = [n["id"] for n in nodes if sends(n)]
    return hits[0] if len(hits) == 1 else None


# ── Validation ─────────────────────────────────────


class FlowInvalid(ValueError):
    pass


def _describe(node: dict) -> str:
    data = node.get("data") or {}
    text = (data.get("response") or {}).get("body") or data.get("body") or ""
    text = " ".join(text.split())
    label = _SEND_LABEL.get(data.get("response_type"), _LABEL["send"]) if node["type"] == "send" else _LABEL.get(node["type"], node["type"])
    return f'{label} "{text[:30]}…"' if len(text) > 30 else f'{label} "{text}"' if text else label


def _first_error(e: ValidationError) -> str:
    err = e.errors()[0]
    where = ".".join(str(p) for p in err["loc"])
    return f"{err['msg'].removeprefix('Value error, ')}" + (f" ({where})" if where else "")


def clean_graph(graph: FlowGraph, strict: bool) -> dict:
    """Drop dangling edges and, when strict (saving as Active), check every node is complete.

    Raises FlowInvalid with a message naming the broken node.
    """
    nodes = [n.model_dump() for n in graph.nodes]
    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        raise FlowInvalid("Two steps have the same id")
    if sum(1 for n in nodes if n["type"] == "start") != 1:
        raise FlowInvalid("A flow needs exactly one Trigger step")

    for node in nodes:
        data = node["data"] or {}
        if node["type"] == "send":
            rtype = data.get("response_type")
            if rtype not in SEND_TYPES:
                raise FlowInvalid(f"{_describe(node)}: pick a message type")
        if not strict:
            continue
        try:
            if node["type"] == "send":
                data["response"] = RESPONSE_MODELS[data["response_type"]].model_validate(
                    data.get("response") or {}
                ).model_dump(mode="json", exclude_none=True)
            elif node["type"] in ("buttons", "list"):
                model = QuickReplyResponse if node["type"] == "buttons" else ListResponse
                data["response"] = model.model_validate(data.get("response") or {}).model_dump(
                    mode="json", exclude_none=True
                )
                titles = [normalize(o["title"]) for o in (_buttons(node) if node["type"] == "buttons" else _rows(node))]
                if len(titles) != len(set(titles)):
                    raise FlowInvalid(f"{_describe(node)}: options need different titles")
            elif node["type"] == "form":
                data["response"] = WhatsAppFormResponse.model_validate(data.get("response") or {}).model_dump(
                    mode="json", exclude_none=True
                )
            elif node["type"] == "question":
                if not (data.get("body") or "").strip():
                    raise FlowInvalid(f"{_describe(node)}: write the question")
                if len(data["body"]) > 4096:
                    raise FlowInvalid(f"{_describe(node)}: the question is longer than 4096 characters")
                for case in _cases(node):
                    case["keywords"] = [k.strip() for k in case.get("keywords") or [] if k.strip()]
                    if not case["keywords"]:
                        raise FlowInvalid(f"{_describe(node)}: every reply option needs a keyword")
        except ValidationError as e:
            raise FlowInvalid(f"{_describe(node)}: {_first_error(e)}") from e
        node["data"] = data

    by_id = {n["id"]: n for n in nodes}
    edges: dict[tuple[str, str], dict] = {}
    for e in graph.edges:
        src, dst = by_id.get(e.source), by_id.get(e.target)
        handle = e.sourceHandle or "next"
        if not src or not dst or dst["type"] == "start" or handle not in handles(src):
            continue
        # One connection per output; the later one wins.
        edges[(e.source, handle)] = {"id": e.id, "source": e.source, "sourceHandle": handle, "target": e.target}

    cleaned = {"nodes": nodes, "edges": list(edges.values())}
    if strict and not next_target(cleaned, start_node(cleaned)["id"], "next"):
        raise FlowInvalid("Connect the Trigger to the first step")
    return cleaned


def new_graph() -> dict:
    return {"nodes": [{"id": "start", "type": "start", "position": {"x": 0, "y": 0}, "data": {}}], "edges": []}


# ── Import ─────────────────────────────────────────

_COLUMN = 380  # px between step columns (a step is 288px wide in the builder)
_GAP = 40


def _height(node: dict) -> int:
    """Rough on-canvas height of a step, so laid-out steps don't overlap."""
    kind = node.get("type")
    if kind == "start":
        return 110
    if kind == "form":
        return 250
    if kind in ("buttons", "list", "question"):
        options = len(_buttons(node) if kind == "buttons" else _rows(node) if kind == "list" else _cases(node))
        return 220 + 34 * options
    return 190


def layout(graph: dict) -> None:
    """Place every step left to right as a tree from the Trigger, each option's path below
    the one before. Steps that can't be reached go in a column at the end."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    children: dict[str, list[str]] = {}
    for n in graph["nodes"]:
        out = [next_target(graph, n["id"], h) for h in handles(n)]
        children[n["id"]] = [t for t in out if t in nodes]

    placed: dict[str, tuple[int, float]] = {}
    cursor = 0.0

    def place(node_id: str, depth: int) -> float:
        nonlocal cursor
        placed[node_id] = (depth, 0)
        kids = [c for c in children[node_id] if c not in placed]
        ys = [place(c, depth + 1) for c in kids]
        if ys:
            y = (ys[0] + ys[-1]) / 2
            cursor = max(cursor, y + _height(nodes[node_id]) + _GAP)
        else:
            y = cursor
            cursor += _height(nodes[node_id]) + _GAP
        placed[node_id] = (depth, y)
        return y

    start = start_node(graph)
    if start:
        place(start["id"], 0)
    last = max((d for d, _ in placed.values()), default=-1) + 1
    y = 0.0
    for n in graph["nodes"]:
        if n["id"] not in placed:
            placed[n["id"]] = (last, y)
            y += _height(n) + _GAP
    for n in graph["nodes"]:
        depth, y = placed[n["id"]]
        n["position"] = {"x": depth * _COLUMN, "y": round(y)}


def _has_position(node: dict) -> bool:
    pos = node.get("position") or {}
    return all(isinstance(pos.get(k), (int, float)) for k in ("x", "y"))


def prepare_import(graph: FlowGraph) -> dict:
    """An uploaded graph, ready to save as a new flow.

    Every button, row and case gets a fresh id (taps are found by option id across all
    Active flows, so importing the same file twice must not share ids); connections follow.
    When any step has no position, the whole flow is laid out automatically. Raises
    FlowInvalid like clean_graph(strict=True)."""
    raw = graph.model_dump()
    renamed: dict[tuple[str, str], str] = {}
    for node in raw["nodes"]:
        data = node.get("data") or {}
        options = (
            _buttons(node) if node["type"] == "buttons"
            else _rows(node) if node["type"] == "list"
            else _cases(node) if node["type"] == "question"
            else []
        )
        prefix = {"buttons": "btn", "list": "row", "question": "case"}.get(node["type"], "opt")
        for o in options:
            if not isinstance(o, dict):
                continue
            new = f"{prefix}-{secrets.token_hex(6)}"
            if o.get("id"):
                renamed[(node["id"], str(o["id"]))] = new
            o["id"] = new
        node["data"] = data
    for e in raw["edges"]:
        handle = e.get("sourceHandle") or "next"
        e["sourceHandle"] = renamed.get((e["source"], handle), handle)

    cleaned = clean_graph(FlowGraph.model_validate(raw), strict=True)
    if not all(_has_position(n) for n in cleaned["nodes"]):
        layout(cleaned)
    return cleaned
