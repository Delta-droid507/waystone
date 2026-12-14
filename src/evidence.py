"""Recheck published sources without running commands or reading source text into recall."""
from . import policy


def check_reference(reference, workspace, root):
    try:
        quality, file = policy.inspect_source(reference, workspace, root)
        if file:
            return "present", file
        name, _, anchor = reference.partition("#")
        if quality == "uncertain" and anchor and policy.inspect_source(name, workspace, root)[1]:
            return "anchor missing", None
    except (OSError, ValueError, RuntimeError):
        pass
    return "unverified", None


def compare(meta, workspace, root):
    refs = meta["sources"]
    checks, files = {}, []
    digests = meta.get("source_digests", [])
    for index, ref in enumerate(refs):
        status, file = check_reference(ref, workspace, root)
        if file:
            files.append(file)
            if len(digests) == len(refs):
                status = "match" if file["digest"] == digests[index] else "changed"
        checks[ref] = status

    # Legacy publications kept only one fingerprint for the entire source set.
    if len(files) == len(refs):
        proof = policy.evidence("local", "verified", refs, files)
        if proof["evidence_fingerprint"] == meta["evidence_fingerprint"] and "changed" not in checks.values():
            return {"evidence": "Local files match the saved evidence. All cited anchors were found.",
                    "checks": dict.fromkeys(refs, "match")}
        message = "The source fingerprint changed. All cited anchors were found."
    else:
        message = "Some sources are unverified. A file or cited anchor could not be confirmed."
    affected = [ref for ref, status in checks.items() if status != "match"]
    return {"evidence": message, "checks": checks, "verification_required": True,
            "next_check": "Recheck the finding against " + ", ".join(affected) + " in the original workspace."}


def unchecked(reason):
    return {"evidence": reason, "verification_required": True}


def prepare_check(record, outcomes):
    meta = record.metadata
    if outcomes is None:
        return {"evidence": "Sources unchecked."}
    receipt = outcomes.get(meta.get("event_id"), {})
    if not receipt.get("record_revision") or not meta.get("evidence_fingerprint"):
        return unchecked("Sources unverified. No published file comparison is available.")
    if receipt["record_revision"] != record.revision:
        return unchecked("Record edited since publication. Verify the finding and source references.")
    if meta.get("reason") == "user_reported":
        return unchecked("The user reported this finding. The underlying claim has not been independently checked.")
    if meta.get("kind") == "preference":
        if meta.get("reason") == "persistent_preference":
            return {"evidence": "This preference was learned from the user's message."}
        if meta.get("decision_source") == "user":
            return {"evidence": "The user approved this preference."}
    if meta.get("decision_source") != "automatic" or meta.get("reason") not in {"verified_outcome", "owning_source"}:
        return unchecked("Sources unverified. This record lacks an automatic local evidence check.")
    return None
