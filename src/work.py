from dataclasses import dataclass
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from .scope import validate_scope
from .store import WaystoneError, identifier, iso_time, sync_directory, text_field


STATES = ("backlog", "active", "closed")


@dataclass(frozen=True)
class Story:
    path: Path
    metadata: dict

    @property
    def id(self):
        return self.metadata["id"]

    @property
    def state(self):
        return self.path.parent.name


class Work:
    def __init__(self, store):
        self.store = store

    def directory(self, state):
        if state not in STATES:
            raise WaystoneError("Unknown story state")
        return self.store.path("workspace/work", state)

    def get(self, story_id):
        identifier(story_id, "story ID")
        paths = [self.directory(state) / story_id for state in STATES]
        matches = [path for path in paths if self.store.path(path).is_dir()]
        if len(matches) != 1:
            raise WaystoneError("Expected one story with that ID")
        story = Story(matches[0], self.read_metadata(matches[0] / "story.md"))
        if story.metadata["id"] != story_id:
            raise WaystoneError("Story ID does not match its directory")
        return story

    def context(self, context):
        if not isinstance(context, dict):
            raise WaystoneError("Request context must be a JSON object")
        context = dict(context)
        context.pop("story_scope", None)
        task_id = context.get("task_id")
        if task_id:
            story_id = self.story_from_task(task_id)
            if context.get("story_id", story_id) != story_id:
                raise WaystoneError("Task and story IDs do not agree")
            story = self.get(story_id)
            self.task(story, task_id)
            context["story_scope"] = story.metadata["scope"]
        elif context.get("story_id"):
            context["story_scope"] = self.get(context["story_id"]).metadata["scope"]
        return context

    def read_metadata(self, path):
        line = self.store.read(path).partition("\n")[0]
        if not line.startswith("<!-- waystone-work ") or not line.endswith(" -->"):
            raise WaystoneError("Invalid Waystone work metadata")
        return json.loads(line[len("<!-- waystone-work "):-4])

    def write_metadata(self, path, metadata, body):
        header = json.dumps(metadata, ensure_ascii=False, sort_keys=True).replace("--", r"\u002d\u002d")
        self.store.write(path, f"<!-- waystone-work {header} -->\n{body}\n")

    def allocate(self, key, prefix, existing):
        path = self.store.path("store/state", "counters.json")
        counters = self.store.json(path, default={})
        number = max(counters.get(key, 1), max(existing, default=0) + 1)
        counters[key] = number + 1
        self.store.write_json(path, counters)
        return f"{prefix}{number}"

    def add_story(self, title, done_when, scope):
        title = text_field(title, "Story title", single_line=True)
        done_when = text_field(done_when, "Completion condition")
        validate_scope(scope)
        existing = [int(path.parent.name[1:]) for path in self.store.files(
                    "workspace/work", "story.md", tolerate_errors=True)
                    if re.fullmatch(r"u[0-9]+", path.parent.name)]
        story_id = self.allocate("stories", "u", existing)
        path = self.store.path(self.directory("backlog"), story_id)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        meta = {"id": story_id, "title": title, "scope": scope, "done_when": done_when}
        with TemporaryDirectory(prefix=".story-", dir=path.parent) as temp:
            staged = Path(temp) / story_id
            (staged / "tasks").mkdir(mode=0o700, parents=True)
            self.write_metadata(staged / "story.md", meta, f"# {title}\n\n## Completion condition\n\n{done_when}")
            self.store.write(staged / "log.md", "# Work log\n")
            if path.exists():
                raise WaystoneError("Destination already contains the story")
            staged.rename(path)
            sync_directory(path.parent)
        return self.show(story_id)

    def show(self, story_id):
        story = self.get(story_id)
        return {**story.metadata, "state": story.state, "path": str(story.path.relative_to(self.store.root)),
                "tasks": self.tasks(story)}

    def list(self, states, resolution):
        result = []
        for state in states:
            directory = self.directory(state)
            if not directory.exists():
                continue
            for path in sorted(directory.iterdir()):
                if not re.fullmatch(r"u[0-9]+", path.name):
                    continue
                try:
                    story = self.get(path.name)
                    validate_scope(story.metadata["scope"])
                except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
                    self.store.report(path, error)
                    continue
                if story.metadata["scope"] in resolution.allowed:
                    result.append({**story.metadata, "state": story.state})
        return result

    def move(self, story_id, target):
        self.resume_moves()
        story = self.get(story_id)
        if story.state == target:
            return self.show(story_id)
        if target == "closed" and any(not task["complete"] for task in self.tasks(story)):
            raise WaystoneError("Complete the story’s tasks before closing it")
        destination = self.directory(target) / story_id
        if destination.exists():
            raise WaystoneError("Destination already contains the story")
        marker = self.store.path("store/state", "story-move.json")
        entry = {"id": story_id, "from": story.state, "to": target, "event": uuid4().hex}
        self.store.write_json(marker, entry)
        self.resume_moves()
        return self.show(story_id)

    def resume_moves(self):
        marker = self.store.path("store/state", "story-move.json")
        move = self.store.json(marker)
        if not move:
            return
        story = self.get(move["id"])
        target = self.directory(move["to"]) / story.id
        if story.state == move["from"]:
            if target.exists():
                raise WaystoneError("Cannot resume story move because the destination exists")
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            story.path.rename(target)
            sync_directory(story.path.parent)
            sync_directory(target.parent)
        elif story.state != move["to"]:
            raise WaystoneError("The story moved since the recorded operation")
        self.add_log(story.id, {"change": f"Moved story from {move['from']} to {move['to']}."},
                     event_id=move["event"])
        self.store.remove(marker)

    @staticmethod
    def story_from_task(task_id):
        if not isinstance(task_id, str) or not re.fullmatch(r"u[0-9]+-t[0-9]+", task_id):
            raise WaystoneError("Invalid task ID")
        return task_id.split("-t", 1)[0]

    def task_path(self, story, task_id):
        if self.story_from_task(task_id) != story.id:
            raise WaystoneError("Task does not belong to this story")
        return self.store.path(story.path, "tasks", f"{task_id}.md")

    def task(self, story, task_id):
        path = self.task_path(story, task_id)
        task = self.read_metadata(path)
        # Keep the checkbox as the human-editable source of truth.
        text = self.store.read(path)
        task["complete"] = bool(re.search(r"^- \[[xX]\] Complete$", text, flags=re.MULTILINE))
        return task

    def tasks(self, story):
        return [self.task(story, path.stem) for path in self.store.files(story.path / "tasks", "*.md")
                if path.name != "README.template.md"]

    def add_task(self, story_id, title, evidence):
        story = self.get(story_id)
        title = text_field(title, "Task title", single_line=True)
        if story.state == "closed":
            raise WaystoneError("Reopen the story before adding a task")
        existing = [int(task["id"].split("-t")[1]) for task in self.tasks(story)]
        task_id = self.allocate(story_id, f"{story_id}-t", existing)
        evidence = [text_field(item, "Evidence link", single_line=True) for item in evidence]
        data = {"id": task_id, "title": title, "evidence": evidence}
        links = "\n".join(f"- {item}" for item in evidence)
        self.write_metadata(self.task_path(story, task_id), data, f"# {title}\n\n- [ ] Complete\n\n{links}".rstrip())
        return self.task(story, task_id)

    def complete(self, task_id):
        story = self.get(self.story_from_task(task_id))
        path = self.task_path(story, task_id)
        raw = self.store.read(path)
        if not re.search(r"^- \[[ xX]\] Complete$", raw, flags=re.MULTILINE):
            raise WaystoneError("The task needs a completion checkbox")
        self.store.write(path, re.sub(r"^- \[ \] Complete$", "- [x] Complete", raw, count=1, flags=re.MULTILINE))
        return self.task(story, task_id)

    def add_log(self, story_id, data, task_id=None, event_id=None):
        story = self.get(story_id)
        if task_id:
            self.task(story, task_id)
        if isinstance(data, str):
            data = {"change": data}
        if not isinstance(data, dict):
            raise WaystoneError("Pass a short work update or a JSON object")
        change = text_field(data.get("change"), "Work update", single_line=True)
        path = self.store.path(story.path, "log.md")
        contents = self.store.read(path) if path.exists() else "# Work log\n"
        marker = f" <!-- event {event_id} -->" if event_id else ""
        if marker and marker in contents:
            return {"status": "logged", "id": story.id}
        details = "".join(f" | {key} {text_field(data[key], key, single_line=True)}"
                          for key in ("evidence", "next") if key in data)
        line = f"- {iso_time()} | {task_id or 'story'} | {change}{details}"
        self.store.write(path, contents.rstrip() + "\n" + line + marker + "\n")
        return {"status": "logged", "id": story.id, "entry": line}

    def tail(self, story_id, limit):
        if limit < 1:
            raise WaystoneError("Log limit must be positive")
        path = self.get(story_id).path / "log.md"
        entries = [re.sub(r" <!-- event [a-f0-9]+ -->$", "", line)
                   for line in self.store.read(path).splitlines() if line.startswith("- ")]
        return entries[-limit:]
