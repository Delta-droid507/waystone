"""Codex hook adapter. Discard prompts, responses, tool output and transcript paths."""
import re
from pathlib import Path

from .policy import evidence
from .store import WaystoneError, fingerprint, iso_time, text_field


PREFERENCE = re.compile(
    r"(?:from now on,? |always |please always |voortaan )"
    r"(?P<choice>(?:use (?:bullets|bullet points|headings|a formal tone|a casual tone)"
    r"|(?:reply|respond|write|answer) in (?:English|Dutch|German|French|Spanish)"
    r"|(?:antwoord|schrijf) in het (?:Nederlands|Engels))"
    r"(?: for (?:project updates|reports|summaries|emails))?)[.!]?", re.I)


def already_seen(store, session, ref, kind):
    state = store.json(store.path("store/state/checkpoints.json"), default={})
    cursor = state.get("sessions", {}).get(fingerprint(session), {})
    return fingerprint([ref, kind]) in cursor.get("seen", [])


def checkpoint(store, session, ref, kind, disposition):
    path = store.path("store/state/checkpoints.json")
    state = store.json(path, default={"sessions": {}, "gaps": 0})
    key = fingerprint(session)
    cursor = state["sessions"].get(key, {})
    token = fingerprint([ref, kind])
    if token in cursor.get("seen", []):
        return
    turn = fingerprint(ref)
    if kind == "UserPromptSubmit":
        if cursor.get("open"):
            state["gaps"] += 1
        cursor["open"] = turn
    if kind in {"Stop", "Interrupt"}:
        if cursor.pop("open", None) != turn or kind == "Interrupt":
            state["gaps"] += 1
    cursor["seen"] = [*cursor.get("seen", [])[-31:], token]
    cursor["last"] = {"kind": kind, "reference": token, "at": iso_time(), "disposition": disposition}
    state["sessions"][key] = cursor
    state["last"] = cursor["last"]
    store.write_json(path, state)


def handle_hook(learning, payload):
    kind = payload["hook_event_name"]
    if kind not in {"UserPromptSubmit", "Stop", "Interrupt"}:
        raise WaystoneError("Unsupported checkpoint")
    session = text_field(payload["session_id"], "Session")
    turn = text_field(payload["turn_id"], "Turn")
    ref = fingerprint([session, turn])
    disposition = "skipped:no_structured_lesson"
    if kind == "UserPromptSubmit":
        match = PREFERENCE.fullmatch(payload.get("prompt", "").strip())
        if match:
            source = ["codex:user#" + ref]
            choice = match["choice"]
            topic = "language"
            if choice.lower().startswith("use "):
                topic = "tone" if "tone" in choice.lower() else "formatting"
            suffix = choice.lower().partition(" for ")[2]
            title = "Preferred " + topic + (" for " + suffix if suffix else "")
            event = {"title": title, "lesson": choice[0].upper() + choice[1:] + ".",
                     "kind": "preference", "source_event_id": ref + "/preference", "observed_at": iso_time(),
                     "sources": source, "context": {"workspace": str(Path(payload["cwd"]).resolve())},
                     "evidence_type": "user_statement"}
            receipt = learning.live(event, evidence("prompt", "verified", source, []))
            disposition = receipt["status"]
    checkpoint(learning.store, session, ref, kind, disposition)
    return {}


def capture_status(store):
    state = store.json(store.path("store/state/checkpoints.json"), default={})
    return {"capture_mode": "best_effort", "last_checkpoint": state.get("last"),
            "capture_gaps": state.get("gaps", 0),
            "open_turns": sum("open" in cursor for cursor in state.get("sessions", {}).values())}
