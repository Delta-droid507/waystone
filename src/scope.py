from dataclasses import dataclass
from pathlib import Path
import re
import tomllib

from .store import WaystoneError, identifier


SHARED_SCOPES = frozenset({"general", "personal", "development"})


def project_scope(project_id):
    return f"projects/{identifier(project_id, 'project ID')}"


def validate_scope(value):
    if isinstance(value, str) and value in SHARED_SCOPES:
        return value
    if isinstance(value, str) and value.startswith("projects/"):
        return project_scope(value.split("/", 1)[1])
    raise WaystoneError("Unknown knowledge scope")


@dataclass(frozen=True)
class Resolution:
    scope: str | None
    evidence: tuple[str, ...] = ()
    candidates: tuple[str, ...] = ()

    @property
    def allowed(self):
        return SHARED_SCOPES | ({self.scope} if self.scope else set())

    def question(self):
        return {
            "status": "needs_clarification",
            "question": "Which project is this for?",
            "candidate_project_ids": list(self.candidates),
        }


class ProjectCatalog:
    def __init__(self, store):
        path = store.path("workspace/projects.toml")
        config = tomllib.loads(store.read(path)) if path.exists() else {}
        self.projects = {}
        self.roots = {}
        projects = config.get("projects", [])
        if not isinstance(projects, list):
            raise WaystoneError("Project catalog entries must be an array of tables")
        for project in projects:
            if not isinstance(project, dict):
                raise WaystoneError("Project catalog entries must be tables")
            key = identifier(project.get("id"), "project ID")
            if key in self.projects:
                raise WaystoneError("Duplicate project ID in projects.toml")
            aliases, roots = project.get("aliases", []), project.get("roots", [])
            name = project.get("name", key)
            if (not isinstance(aliases, list) or not isinstance(roots, list)
                    or any(not isinstance(value, str) or not value.strip()
                           for value in [name, *aliases, *roots])):
                raise WaystoneError("Project names, aliases, and roots must be nonempty text")
            self.projects[key] = {value.strip().casefold() for value in [key, name, *aliases]}
            for raw in roots:
                root = Path(raw).expanduser()
                if not root.is_absolute():
                    raise WaystoneError("Project catalog roots must be absolute")
                root = root.resolve()
                if root in self.roots:
                    raise WaystoneError("Duplicate root in projects.toml")
                self.roots[root] = key

    def workspace(self, raw):
        if not raw:
            return None
        path = Path(raw).expanduser()
        if not path.is_absolute():
            return None
        path = path.resolve()
        return next((self.roots[parent] for parent in (path, *path.parents) if parent in self.roots), None)

    def aliases(self, values):
        return {key for key, names in self.projects.items() if names.intersection(values)}

    def subject(self, request):
        clean = re.sub(
            r"""`[^`]*`|"[^"]*"|“[^”]*”|(?<!\w)'[^'\r\n]*'(?!\w)|‘[^’\r\n]*’|(?m:^\s*>.*$)""",
            " ", request,
        ).casefold()
        comparing = re.match(r"^\s*(compare|contrast|difference between)\b", clean)
        matches = set()
        for key, aliases in self.projects.items():
            for alias in aliases:
                quoted = re.escape(alias)
                reference = rf"(?<![\w-]){quoted}(?![\w-])"
                if comparing and re.search(reference, clean):
                    matches.add(key)
                elif re.search(rf"\b(?:project|repository|repo|for|in|about)\s+(?:the\s+)?{reference}|"
                               rf"^\s*(?:(?:find|recall|show|review|continue)\s+)?(?:the\s+)?{reference}\b|"
                               rf"{reference}\s+(?:project|repository|repo)\b", clean):
                    matches.add(key)
        return matches

    def resolve(self, context, *, proposed=None, confirmed=None):
        if not isinstance(context, dict):
            raise WaystoneError("Request context must be a JSON object")
        selected = confirmed or context.get("confirmed_project_id")
        if selected is not None:
            if identifier(selected, "confirmed project ID") not in self.projects:
                raise WaystoneError("Confirmed project is not in projects.toml")
            return Resolution(project_scope(selected), ("user confirmation",))
        if proposed is not None:
            proposed = validate_scope(proposed)
        explicit_shared = context.get("scope")
        if explicit_shared is not None:
            explicit_shared = validate_scope(explicit_shared)
        request = context.get("request", "")
        if not isinstance(request, str):
            raise WaystoneError("Context request must be text")
        workspace = self.workspace(context.get("workspace"))
        paths = context.get("evidence_paths", [])
        if not isinstance(paths, list):
            raise WaystoneError("Evidence paths must be an array")
        path_projects = {self.workspace(path) for path in paths} - {None}
        repository = context.get("repository")
        named = self.aliases({repository.casefold()}) if isinstance(repository, str) else set()
        subject = self.subject(request)
        story_scope = context.get("story_scope")
        evidence = {}
        for key in path_projects:
            evidence.setdefault(key, []).append("evidence path")
        for key in named | subject:
            evidence.setdefault(key, []).append("project reference")
        if isinstance(story_scope, str) and story_scope.startswith("projects/"):
            key = story_scope.split("/", 1)[1]
            if key in self.projects:
                evidence.setdefault(key, []).append("story")
        shared = explicit_shared or proposed
        if not evidence and shared in SHARED_SCOPES and not context.get("project_required") and not repository:
            return Resolution(shared, ("shared scope",))
        if workspace:
            evidence.setdefault(workspace, []).append("workspace")
        if len(evidence) == 1 and (not repository or named):
            key, reasons = next(iter(evidence.items()))
            return Resolution(project_scope(key), tuple(reasons))
        project_hint = isinstance(shared, str) and shared.startswith("projects/")
        mentions_project = re.search(r"\b(?:this|that|my|our|the)\s+(?:project|repo(?:sitory)?)\b", request, re.I)
        if evidence or project_hint or context.get("project_required") or repository or mentions_project:
            hinted = shared.split("/", 1)[1] if project_hint else None
            candidates = set(evidence) or ({hinted} if hinted in self.projects else set(self.projects))
            return Resolution(None, candidates=tuple(sorted(candidates)))
        return Resolution(shared if shared in SHARED_SCOPES else "general")
