import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from . import integration, policy
from .checkpoints import already_seen, checkpoint, handle_hook
from .operations import FAILURES, Operations
from .knowledge import Knowledge
from .learning import Learning
from .privacy import Forget
from .recall import Answer, recall
from .scope import ProjectCatalog, validate_scope
from .signals import SKIP_REASONS, Signals, assess, prompt_evidence
from .store import Store, WaystoneError, iso_time, now
from .work import STATES, Work


LOOKUPS = {"route", "recall", "explain", "search", "show"}


def parser():
    command = argparse.ArgumentParser(prog="waystone")
    command.add_argument("--root", type=Path, help="Waystone directory for this invocation")
    commands = command.add_subparsers(dest="command", required=True)
    for name in sorted(LOOKUPS):
        lookup = commands.add_parser(name)
        lookup.add_argument("--context-json", default="{}")
        if name in {"show", "explain"}:
            lookup.add_argument("record_id")
        if name in {"search", "recall"}:
            lookup.add_argument("query")
        if name in {"search", "show"}:
            lookup.add_argument("--history", action="store_true")
        if name in {"explain", "recall"}:
            lookup.add_argument("--check-sources", action=argparse.BooleanOptionalAction,
                                default=name == "explain", help="Recheck published files from this workspace")
    staged = commands.add_parser("import-payload")
    staged.add_argument("path")
    staged.add_argument("--confirm", action="append", default=[])
    for name in ("capture", "status", "checkpoint", "integration", "rebuild"):
        commands.add_parser(name)
    signal = commands.add_parser("signal")
    signal.add_argument("signal_id")
    signal.add_argument("--skip", choices=SKIP_REASONS)
    commands.add_parser("report").add_argument("issue", choices=["missed", "wrong"])
    commands.add_parser("mode").add_argument("mode", choices=["automatic", "review-only"])
    resolve = commands.add_parser("resolve")
    resolve.add_argument("event_id")
    resolve.add_argument("project_id")
    commands.add_parser("process-queue").add_argument("--worker", action="store_true")
    commands.add_parser("forget").add_argument("record_id")
    rescope = commands.add_parser("rescope")
    rescope.add_argument("record_id")
    rescope.add_argument("scope")
    review = commands.add_parser("review").add_subparsers(dest="action", required=True)
    review.add_parser("list")
    for action in ("show", "approve", "renew", "reject"):
        item = review.add_parser(action)
        item.add_argument("event_id")
        if action == "approve":
            item.add_argument("--revision", required=True)
    work_commands(commands)
    return command


def work_commands(commands):
    story = commands.add_parser("story").add_subparsers(dest="action", required=True)
    listing = story.add_parser("list")
    listing.add_argument("--state", choices=STATES)
    listing.add_argument("--context-json", default="{}")
    new = story.add_parser("add")
    new.add_argument("title")
    new.add_argument("--done-when", required=True)
    new.add_argument("--context-json", default="{}")
    story.add_parser("show").add_argument("story_id")
    move = story.add_parser("move")
    move.add_argument("story_id")
    move.add_argument("state", choices=STATES)
    task = commands.add_parser("task").add_subparsers(dest="action", required=True)
    task.add_parser("complete").add_argument("task_id")
    add_task = task.add_parser("add")
    add_task.add_argument("story_id")
    add_task.add_argument("title")
    add_task.add_argument("--evidence", action="append", default=[])
    log = commands.add_parser("log").add_subparsers(dest="action", required=True)
    add_log = log.add_parser("add")
    add_log.add_argument("story_id")
    add_log.add_argument("--task")
    tail = log.add_parser("tail")
    tail.add_argument("story_id")
    tail.add_argument("--limit", type=int, default=3)


def default_root():
    module = Path(__file__).resolve()
    root = module.parent.parent
    if module == root / "src/cli.py" and (root / "pyproject.toml").is_file():
        return root
    raise WaystoneError("Cannot locate the installation root. Use --root to select the Waystone directory")


def confirmations(options):
    result = {}
    for value in options:
        entry, separator, project = value.partition("=")
        if not separator or not entry or not project or entry in result:
            raise WaystoneError("Each --confirm must be a distinct entry-id=project-id")
        result[entry] = project
    return result


def request_context(args, work, request=None):
    context = work.context(json.loads(args.context_json))
    context.setdefault("workspace", str(Path.cwd()))
    if request is not None:
        context.setdefault("request", request)
    return context


def lookup(args, knowledge, catalog, work, learning):
    context = request_context(args, work, getattr(args, "query", None))
    scope = catalog.resolve(context)
    if scope.scope is None:
        return scope.question()
    if args.command == "search":
        return knowledge.search(args.query, scope, args.history)
    if args.command == "route":
        return {"scope": scope.scope, "markdown": knowledge.routes(scope.allowed)}
    if args.command in {"recall", "explain"}:
        answer = Answer(learning.outcomes() if args.check_sources else None)
        if args.command == "explain":
            answer.result = answer.describe(knowledge.get(args.record_id, scope, False), full=True)
        else:
            answer.result = recall(knowledge, scope, args.query, context, answer)
        return answer
    return knowledge.show(args.record_id, scope, args.history)


def run(args, store):
    if args.command == "integration":
        return integration.render(store.root)
    catalog = ProjectCatalog(store)
    knowledge = Knowledge(store)
    work = Work(store)
    learning = Learning(store, knowledge, catalog, work)
    if args.command == "report":
        learning.ops.count("feedback", args.issue)
        return learning.ops.read()["feedback"]
    if args.command == "mode":
        return learning.ops.mode(args.mode)
    if args.command == "checkpoint":
        return handle_hook(learning, args.value)
    if args.command == "signal":
        return assess(learning, args)
    if args.command == "resolve":
        return learning.resolve_live(args.event_id, args.project_id)
    if args.command == "status":
        return learning.status()
    if args.command == "capture" and isinstance(args.value, dict) and "user_prompt" in args.value:
        signal = Signals(store).get(args.value.get("signal_id"))
        args.proof = prompt_evidence(signal, args.value)
    if args.command == "capture" and args.proof:
        session = os.environ.get("CODEX_SESSION_ID") or os.environ.get("CODEX_THREAD_ID")
        event = policy.live_identity(args.value)
        if session and event["evidence_type"] in policy.SKIP_REASONS and already_seen(
                store, session, event["event_id"], "capture"):
            return {"status": "skipped", "disposition": "skipped", "reason": event["evidence_type"],
                    "event_id": event["event_id"], "scope": args.value.get("scope")}
        result = learning.live(args.value, args.proof, signal_id=args.value.get("signal_id"))
        if session:
            checkpoint(store, session, result["event_id"], "capture", result["status"])
        return result
    if knowledge.resume_scope_change():
        learning.history.groups()
        knowledge.route()
    knowledge.ensure_shared_routes()
    if args.command in LOOKUPS:
        return lookup(args, knowledge, catalog, work, learning)
    if args.command == "capture":
        return learning.capture(args.value)
    if args.command == "import-payload":
        return learning.import_payload(args.path, confirmations(args.confirm))
    if args.command == "rebuild":
        return {"indexed": knowledge.restore_index()}
    if args.command == "forget":
        return Forget(store, knowledge, learning.history, learning).apply(args.record_id)
    if args.command == "rescope":
        scope = validate_scope(args.scope)
        if scope.startswith("projects/") and scope.split("/", 1)[1] not in catalog.projects:
            raise WaystoneError("The target project is not in the project catalog")
        learning.finish_earlier_publication(args.record_id)
        result = knowledge.rescope(args.record_id, scope)
        learning.history.groups()
        knowledge.route()
        knowledge.restore_index()
        return result
    if args.command == "review":
        actions = {
            "list": lambda: learning.review_list(),
            "show": lambda: learning.review_show(args.event_id),
            "approve": lambda: learning.approve(args.event_id, args.revision),
            "renew": lambda: learning.renew(args.event_id),
            "reject": lambda: learning.reject(args.event_id),
        }
        return actions[args.action]()
    if args.command == "process-queue":
        return maintain(store, knowledge, learning, work, args.worker)
    if args.command == "story":
        return stories(args, catalog, work)
    if args.command == "task":
        if args.action == "complete":
            return work.complete(args.task_id)
        return work.add_task(args.story_id, args.title, args.evidence)
    if args.command == "log":
        if args.action == "tail":
            return work.tail(args.story_id, args.limit)
        raw = sys.stdin.read()
        return work.add_log(args.story_id, json.loads(raw) if raw.lstrip().startswith("{") else raw, args.task)
    return learning.status()


def stories(args, catalog, work):
    if args.action == "show":
        return work.show(args.story_id)
    if args.action == "move":
        return work.move(args.story_id, args.state)
    scope = catalog.resolve(request_context(args, work, getattr(args, "title", None)))
    if scope.scope is None:
        return scope.question()
    if args.action == "add":
        return work.add_story(args.title, args.done_when, scope.scope)
    return work.list((args.state,) if args.state else STATES, scope)


def maintain(store, knowledge, learning, work, worker):
    ops = learning.ops
    state = ops.read()
    knowledge.revocations()
    learning.outcomes()
    ops.failures()
    if state["paused"]:
        knowledge.restore_index()
        ops.healthy()
    results = learning.process(worker=worker)
    today = now().date().isoformat()
    if not worker or (state.get("maintenance") != today and not ops.failures()):
        work.resume_moves()
        Forget(store, knowledge, learning.history, learning).purge()
        results["compacted"] = learning.history.compact()
        knowledge.route()
        if knowledge.index_state() != "current":
            knowledge.restore_index()
        ops.update(maintenance=today)
    if store.issues:
        results["issues"] = store.issues
    if any(row.get("reason") == "publication_failed" for row in results["processed"]):
        if knowledge.index_state() != "current":
            knowledge.restore_index()
    ops.update(last_successful_drain=iso_time(), consecutive_failures=0)
    return results


def prepare(args, store):
    if args.command not in {"capture", "checkpoint"}:
        return
    args.value = json.load(sys.stdin)
    args.proof = None
    if args.command == "capture" and isinstance(args.value, dict):
        context = args.value.setdefault("context", {})
        if not isinstance(context, dict):
            raise WaystoneError("Expected a context object")
        context.setdefault("workspace", str(Path.cwd()))
        if "user_prompt" in args.value:
            if not all(field in args.value for field in policy.LIVE_FIELDS):
                raise WaystoneError("User statements require all live capture fields")
        elif any(field in args.value for field in policy.LIVE_FIELDS):
            args.proof = policy.gather(args.value, store.root)


def main(argv=None):
    args = parser().parse_args(argv)
    store = None
    try:
        store = Store(args.root or default_root())
        prepare(args, store)
        with store.lock(recall=args.command in LOOKUPS,
                        skip_busy=getattr(args, "worker", False)) as acquired:
            if not acquired:
                print(json.dumps({"status": "busy", "processed": []}))
                return 0
            try:
                result = run(args, store)
            except FAILURES as error:
                if args.command == "process-queue":
                    Operations(store).failed_drain(error)
                raise
        # Evidence I/O belongs outside the store lock.
        if isinstance(result, Answer):
            result = result.render(store.root, Path.cwd())
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (WaystoneError, ValueError, TypeError, KeyError, OSError, sqlite3.Error) as error:
        print(f"waystone: {error}", file=sys.stderr)
        return 1
    finally:
        if store is not None:
            for issue in store.issues:
                print(f"waystone: skipped {issue['path']} ({issue['error']})", file=sys.stderr)
