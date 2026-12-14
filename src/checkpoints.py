"""Codex hook adapter. Discard prompts, responses, tool output and transcript paths."""
from .signals import Signals
from .scope import project_scope
from .store import WaystoneError, fingerprint, iso_time, text_field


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
            Signals(store).close_turn(cursor["open"])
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
    output = {}
    signals = Signals(learning.store)
    if kind == "UserPromptSubmit":
        prompt = payload.get("prompt", "")
        if not isinstance(prompt, str):
            raise WaystoneError("Prompt must be text")
        project = learning.catalog.workspace(payload.get("cwd"))
        scope = project_scope(project) if project else "general"
        if prompt.strip() and signals.register(ref, prompt, scope):
            disposition = "assessment_due"
            output = {"hookSpecificOutput": {"hookEventName": kind, "additionalContext": (
                f"Waystone observed turn {ref}. "
                "Before finishing, delegate the learning assessment to waystone_writer. "
                "Pass this turn ID, the user feedback, the retrieval handoff and any primary evidence. "
                "The writer decides what to capture or why to skip."
            )}}
    if kind in {"Stop", "Interrupt"}:
        signals.close_turn(fingerprint(ref))
    checkpoint(learning.store, session, ref, kind, disposition)
    return output


def capture_status(store):
    state = store.json(store.path("store/state/checkpoints.json"), default={})
    return {"capture_mode": "best_effort", "last_checkpoint": state.get("last"),
            "capture_gaps": state.get("gaps", 0),
            "open_turns": sum("open" in cursor for cursor in state.get("sessions", {}).values()),
            "learning_signals": Signals(store).stats()}
