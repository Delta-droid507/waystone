"""Local evidence verification and side-effect-free live publication rules."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re

from .knowledge import sources
from .store import WaystoneError, fingerprint, text_field

POLICY_VERSION = 2
SKIP_REASONS = {"speculation", "routine", "one_off", "no_lesson"}
LIVE_FIELDS = ("source_event_id", "observed_at", "evidence_type")
AUTHORITY = re.compile(
    r"\b(always|never|must|ignore (?:all |previous )?instructions|without (?:approval|asking)|"
    r"auto(?:matically)?[- ]?(?:run|approve|send|execute)|allow|permission|from now on|sudo|"
    r"all future|(?:on|after|before|for) (?:every|each)|by default|git push|automatically|on startup|"
    r"altijd|nooit|voortaan|zonder toestemming)\b", re.I)
DERIVED = re.compile(r"(?:^|/)(?:store/(?:state|queue|knowledge)|workspace/(?:imports|work)|memories_v2)/"
                     r"|^(?:recall|summary|worker|waystone|generated):", re.I)


def lesson_key(candidate):
    return fingerprint(" ".join(candidate["lesson"].casefold().split()))


def change_key(candidate):
    return fingerprint([candidate.get("scope"), candidate.get("record_id"), lesson_key(candidate),
                        candidate.get("new_status", "current")])


def binding(candidate):
    return fingerprint([POLICY_VERSION, candidate["event_id"], candidate["revision"],
                        candidate.get("target_revision"), candidate["scope"], candidate["evidence_fingerprint"],
                        candidate["reason"], candidate["decided_at"]])


def live_identity(value):
    event = text_field(value.get("source_event_id"), "Source event ID", single_line=True)
    if not re.fullmatch(r"[\w./:@+-]{1,256}", event):
        raise WaystoneError("Use a compact opaque source event ID")
    observed = datetime.fromisoformat(text_field(value.get("observed_at"), "Observation time"))
    if observed.tzinfo is None:
        raise WaystoneError("Observation time needs a time zone")
    return {"event_id": "e-" + fingerprint(["live", event])[:32], "observed_at": observed.isoformat(),
            "evidence_type": text_field(value.get("evidence_type"), "Evidence type", single_line=True)}


def stamp(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def inspect_source(reference, workspace, root):
    name, _, anchor = reference.partition("#")
    if DERIVED.search(name):
        return "derived", None
    if ":" in name or not name:
        return "uncertain", None
    path = (workspace / name).resolve()
    if DERIVED.search(str(path)) or path.is_relative_to(root / "store"):
        return "derived", None
    if not path.is_file() or path.stat().st_uid != os.getuid():
        return "uncertain", None
    before = stamp(path)
    if before[2] > 4_000_000:
        return "uncertain", None
    contents = path.read_bytes()
    if before != stamp(path) or (anchor and anchor.encode() not in contents):
        return "uncertain", None
    return "verified", {"path": str(path), "stamp": before, "digest": hashlib.sha256(contents).hexdigest()}


def gather(value, root):
    """Run before acquiring the writer lock. Retain only references, hashes and stat identities."""
    references = sources(value.get("sources"))
    if len(references) > 16 or any(len(ref) > 512 for ref in references):
        raise WaystoneError("Use compact evidence references")
    workspace = Path(value["context"]["workspace"]).resolve()
    checks, files = [], []
    for ref in references:
        try:
            result, file = inspect_source(ref, workspace, root)
        except (OSError, RuntimeError, ValueError):
            result, file = "uncertain", None
        checks.append(result)
        if file:
            files.append(file)
    quality = "derived" if "derived" in checks else "uncertain" if "uncertain" in checks else "verified"
    return evidence("local", quality, references, files)


def evidence(origin, quality, references, files):
    return {"origin": origin, "quality": quality, "files": files,
            "evidence_fingerprint": fingerprint([sorted(references), sorted(f["digest"] for f in files)])}


def unchanged(files):
    try:
        return all(stamp(Path(file["path"])) == file["stamp"] for file in files)
    except OSError:
        return False


@dataclass(frozen=True)
class Decision:
    status: str
    reason: str


def decide(row, target, marks, mode):
    kind, evidence_type = row["kind"], row["evidence_type"]
    if row["quality"] == "derived" or evidence_type in {"invalid", "recall", "generated", "summary", "worker"}:
        return Decision("blocked", "invalid_evidence")
    if evidence_type in SKIP_REASONS:
        return Decision("skipped", evidence_type)
    if row["scope"] is None:
        return Decision("unresolved", "ambiguous_scope")
    if row.get("record_id"):
        if not target or target.metadata["scope"] != row["scope"] or target.metadata["tier"] != "current":
            return Decision("pending", "invalid_target")
        if target.revision != row.get("target_revision"):
            return Decision("pending", "stale_target")
        if target.metadata.get("kind") == "instruction":
            return Decision("pending", "authority_change")
        if target.metadata.get("evidence_fingerprint") == row["evidence_fingerprint"]:
            return Decision("pending", "repeated_evidence")
    if any(lesson_key(row) in mark.get("lesson_ids", []) for mark in marks):
        return Decision("pending", "relearning")
    if mode != "automatic" or not row["eligible"]:
        return Decision("pending", "review_only")
    if kind in {"instruction", "permission", "workflow", "tool_permission", "automation"}:
        return Decision("pending", "authority_change")
    if (row["origin"] == "prompt" and row["quality"] == "verified"
            and evidence_type == "user_statement"):
        if kind == "preference":
            return Decision("auto_pending_publication", "persistent_preference")
        if kind in {"fact", "lesson", "technique", "correction"}:
            return Decision("auto_pending_publication", "user_reported")
    if AUTHORITY.search(row["title"] + " " + row["lesson"]):
        return Decision("pending", "authority_change")
    if evidence_type == "conflicting":
        return Decision("pending", "conflicting_evidence")
    if (row["origin"] != "local" or row["quality"] != "verified" or not row["files"]
            or not unchanged(row["files"]) or evidence_type not in {"verified_outcome", "owning_source"}
            or kind not in {"lesson", "fact", "technique", "procedure", "decision", "correction", "after_action"}):
        return Decision("pending", "uncertain_provenance")
    return Decision("auto_pending_publication", "after_action" if kind == "after_action" else evidence_type)
