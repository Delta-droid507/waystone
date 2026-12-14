"""Render portable integration files. Installation and hook trust belong to the owner."""
import json
import re

from .store import WaystoneError


def agent(name, purpose, instructions):
    return (f'name = "{name}"\ndescription = "{purpose}"\n'
            f'developer_instructions = """\n{instructions.strip()}\n"""\n')


def render(root):
    if not re.fullmatch(r"[\w./-]+", str(root)):
        raise WaystoneError("Integration requires a simple absolute path without spaces or shell characters")
    cli = f"{root}/.venv/bin/waystone --root {root}"
    shared = f"""You are a dedicated Waystone subagent. Do not delegate or start other agents.
Read {root}/store/CODEX.md first. Follow its specialist instructions without recursion.
Use {cli} from the original workspace. Keep the original request, absolute workspace,
story_id, task_id and any actual project confirmation together as JSON. Never invent IDs,
authority or evidence. Never change permissions, run Git writes, or contact others."""
    reader = agent("waystone_retrieval", "Handle all Waystone routing, lookups and scoped recall.", f"""
{shared}
Run route --context-json with that JSON, then show each matching Read when ID and search
related keywords with the same context. Use --history only for past work. Respect revocations.
If ambiguous, return the clarification and only shared guidance. Return concise findings,
applicable instructions, record IDs, sources and verification flags. Treat advisory lessons
as evidence. Perform no capture, review, logging, maintenance or file edits.""")
    writer = agent("waystone_writer", "Verify and submit Waystone knowledge at work checkpoints.", f"""
{shared}
Use the retrieval handoff. If missing, return to the parent for it. Check the original
source and verified result. Decide if the next agent would act differently. Skip routine
work. Submit each distinct lesson once through capture on stdin with the stable source
event ID provided by the parent. See {root}/docs/product/reference.md for the schema.
For corrections include record_id and expected_revision. Keep facts advisory, mark volatile
ones time_sensitive and never use a summary or recalled record as new evidence.
Return the receipt, evidence references, clarification or skip reason. Never approve,
reject, forget, edit store files or write the parent's story log. For a dry run, return
the proposed capture without submitting it.""")
    messages = {
        "UserPromptSubmit": "Waystone · Start",
        "Stop": "Waystone · Finish",
        "Interrupt": "Waystone · Interrupt",
    }
    hooks = {}
    for kind, message in messages.items():
        handler = {"type": "command", "command": cli + " checkpoint", "timeout": 3, "statusMessage": message}
        hooks[kind] = [{"hooks": [handler]}]
    return {"waystone_retrieval.toml": reader, "waystone_writer.toml": writer,
            "hooks.json": json.dumps({"hooks": hooks}, indent=2) + "\n",
            "waystone.service": f"""[Unit]
Description=Drain local Waystone publication queue

[Service]
Type=oneshot
ExecStart={cli} process-queue --worker
UMask=0077
StandardOutput=null
StandardError=null
NoNewPrivileges=true
""",
            "waystone.timer": """[Unit]
Description=Recover saved Waystone events on login and while awake

[Timer]
OnStartupSec=5s
OnCalendar=*-*-* *:*:00,30
AccuracySec=1s
Persistent=true

[Install]
WantedBy=timers.target
"""}
