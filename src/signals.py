"""Track turn assessments without retaining conversation text."""
from collections import Counter

from .policy import evidence
from .store import WaystoneError, fingerprint, iso_time


SKIP_REASONS = ("routine", "one_off", "already_known", "insufficient_evidence", "ambiguous", "no_learning")
LIMIT = 256


class Signals:
    def __init__(self, store):
        self.store = store
        self.path = store.path("store/state", "learning-signals.json")

    def read(self):
        return self.store.json(self.path, default={"entries": {}, "expired": 0})

    def register(self, reference, prompt, scope):
        state = self.read()
        entries = state["entries"]
        if reference in entries:
            return entries[reference]["status"] == "pending"
        if len(entries) >= LIMIT:
            key = min(entries, key=lambda key: (entries[key]["status"] == "pending", entries[key]["observed_at"]))
            if entries.pop(key)["status"] == "pending":
                state["expired"] += 1
        entries[reference] = {"scope": scope, "status": "pending", "observed_at": iso_time(),
                              "prompt_fingerprint": fingerprint(prompt.strip())}
        self.store.write_json(self.path, state)
        return True

    def get(self, reference):
        if not isinstance(reference, str) or len(reference) != 64 or set(reference) - set("0123456789abcdef"):
            raise WaystoneError("Invalid learning signal ID")
        entry = self.read()["entries"].get(reference)
        if entry is None:
            raise WaystoneError("No learning signal with that ID")
        return {"id": reference, **entry}

    def update(self, reference, **fields):
        state = self.read()
        entry = state["entries"].get(reference)
        if entry is not None and entry["status"] == "pending":
            entry.update(fields)
            self.store.write_json(self.path, state)

    def close_turn(self, reference_hash):
        for reference, entry in self.read()["entries"].items():
            if fingerprint(reference) == reference_hash and entry["status"] == "pending":
                self.update(reference, turn_ended=True)
                break

    def stats(self):
        state = self.read()
        entries = state["entries"].values()
        counts = Counter(entry["status"] for entry in entries)
        return {"pending": counts["pending"], "assessed": counts["assessed"], "expired": state["expired"],
                "unassessed": sum(entry.get("turn_ended", False) and entry["status"] == "pending"
                                  for entry in entries)}


def verify_scope(signal, scope):
    known = signal["scope"]
    if known != "general" and scope is not None and known != scope:
        raise WaystoneError("Learning signal scope differs from the finding")


def prompt_evidence(signal, value):
    prompt = value.pop("user_prompt")
    if not isinstance(prompt, str) or not prompt.strip() or fingerprint(prompt.strip()) != signal["prompt_fingerprint"]:
        raise WaystoneError("User statement did not match the observed turn")
    if value.get("evidence_type") != "user_statement":
        raise WaystoneError("Use user_statement for evidence from the observed user prompt")
    # Scope comes from the original workspace and structured context supplied by the writer.
    # Words in an attributed user report are evidence of the statement, not a scope selector.
    value["context"]["request"] = ""
    value["sources"] = ["codex:user#" + signal["id"]]
    return evidence("prompt", "verified", value["sources"], [])


def assess(learning, args):
    signals = Signals(learning.store)
    item = signals.get(args.signal_id)
    if args.skip:
        signals.update(args.signal_id, status="assessed", reason=args.skip)
        item = signals.get(args.signal_id)
    return {key: value for key, value in item.items() if key != "prompt_fingerprint"}
