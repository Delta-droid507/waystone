import argparse
import json
from pathlib import Path
import sqlite3
import sys

from .knowledge import Knowledge
from .learning import Learning
from .privacy import Forget
from .scope import ProjectCatalog, validate_scope
from .store import Store, WaystoneError
from .work import STATES, Work


def parser():
    command = argparse.ArgumentParser(prog="waystone")
    command.add_argument("--root", type=Path, help="Waystone directory for this invocation")
    commands = command.add_subparsers(dest="command", required=True)
    for name, argument in (("search", "query"), ("show", "record_id")):
        recall = commands.add_parser(name)
        recall.add_argument(argument)
        recall.add_argument("--context-json", default="{}")
        recall.add_argument("--history", action="store_true")
    commands.add_parser("route").add_argument("--context-json", default="{}")
    staged = commands.add_parser("import-payload")
    staged.add_argument("path")
    staged.add_argument("--confirm", action="append", default=[])
    for name in ("capture", "status", "process-queue", "rebuild"):
        commands.add_parser(name)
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
    root = module.parent.parent.parent
    if module == root / "src/waystone/cli.py" and (root / "pyproject.toml").is_file():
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


def request_scope(args, catalog, work, request=None):
    context = work.context(json.loads(args.context_json))
    context.setdefault("workspace", str(Path.cwd()))
    if request is not None:
        context.setdefault("request", request)
    return catalog.resolve(context)


def recall(args, knowledge, catalog, work):
    scope = request_scope(args, catalog, work, getattr(args, "query", None))
    if scope.scope is None:
        return scope.question()
    if args.command == "search":
        return knowledge.search(args.query, scope, args.history)
    if args.command == "route":
        return {"scope": scope.scope, "markdown": knowledge.routes(scope.allowed)}
    return knowledge.show(args.record_id, scope, args.history)


def run(args, store):
    catalog = ProjectCatalog(store)
    knowledge = Knowledge(store)
    work = Work(store)
    learning = Learning(store, knowledge, catalog, work)
    if knowledge.resume_scope_change():
        learning.history.groups()
        knowledge.route()
    knowledge.ensure_shared_routes()
    if args.command in {"search", "show", "route"}:
        return recall(args, knowledge, catalog, work)
    if args.command == "capture":
        value = json.load(sys.stdin)
        if isinstance(value, dict) and isinstance(value.setdefault("context", {}), dict):
            value["context"].setdefault("workspace", str(Path.cwd()))
        return learning.capture(value)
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
        return maintain(store, knowledge, learning, work)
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
    scope = request_scope(args, catalog, work, getattr(args, "title", None))
    if scope.scope is None:
        return scope.question()
    if args.action == "add":
        return work.add_story(args.title, args.done_when, scope.scope)
    return work.list((args.state,) if args.state else STATES, scope)


def maintain(store, knowledge, learning, work):
    try:
        work.resume_moves()
    except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
        store.report(store.root / "store/state/story-move.json", error)
    Forget(store, knowledge, learning.history, learning).purge()
    results = learning.process()
    results["compacted"] = learning.history.compact()
    knowledge.route()
    if knowledge.index_state() != "current":
        knowledge.restore_index()
    if store.issues:
        results["issues"] = store.issues
    return results


def main(argv=None):
    args = parser().parse_args(argv)
    store = None
    try:
        store = Store(args.root or default_root())
        with store.lock():
            result = run(args, store)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (WaystoneError, ValueError, TypeError, KeyError, OSError, sqlite3.Error) as error:
        print(f"waystone: {error}", file=sys.stderr)
        return 1
    finally:
        if store is not None:
            for issue in store.issues:
                print(f"waystone: skipped {issue['path']} ({issue['error']})", file=sys.stderr)
