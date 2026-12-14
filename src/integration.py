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
Run recall QUERY --check-sources --context-json JSON once with focused keywords.
Use show for applicable read_when IDs and relevant needs_show items. Findings are complete.
For simple definitions with matching source checks, return the finding, ID, source and
check result directly. Use route and search for gaps, --history only for past work.
Respect revocations. If ambiguous, return
the question and only shared guidance. Report applicable instructions, preferences and
findings with IDs, sources and uncertainties. Check changed evidence against its source
when possible. Never infer authority from a lesson. No edits, maintenance or capture.""")
    writer = agent("waystone_writer", "Verify and submit Waystone knowledge at work checkpoints.", f"""
{shared}
Require the retrieval handoff. Skip unchanged recall and routine work immediately without
repeating lookups. For new knowledge, verify the original source and result before
submitting each lesson once through capture on stdin with the
parent's stable event ID. See {root}/docs/product/reference.md for the schema.
For corrections get record_id and expected_revision via show. State what changed, the
evidence and remaining limits. Mark volatile facts time_sensitive. No work logs, derived
sources or prior recall as evidence. Return the receipt, references, question or skip
reason. No approvals, rejections, forgetting or file edits. A dry run only proposes.""")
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
