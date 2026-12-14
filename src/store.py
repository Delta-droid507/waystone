from contextlib import contextmanager
from datetime import UTC, date, datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile


class WaystoneError(Exception):
    """An operation the user can correct or retry."""


def now():
    return datetime.now(UTC)


def iso_time():
    return now().isoformat(timespec="seconds")


def iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise WaystoneError("Expected a date in YYYY-MM-DD format")
    return date.fromisoformat(value).isoformat()


def fingerprint(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def identifier(value, label="ID"):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", value):
        raise WaystoneError(f"Invalid {label}")
    return value


def text_field(value, label, *, single_line=False):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise WaystoneError(f"{label} must be nonempty text")
    value = value.strip()
    if single_line and len(value.splitlines()) != 1:
        raise WaystoneError(f"{label} must fit on one line")
    return value


class Store:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve(strict=True)
        self.issues = []
        if not self.root.is_dir() or self.root.stat().st_uid != os.getuid():
            raise WaystoneError("The Waystone root must be a directory owned by the current user")

    def path(self, *parts):
        path = self.root.joinpath(*parts)
        try:
            relative = path.relative_to(self.root)
        except ValueError as exc:
            raise WaystoneError("Path must be inside the Waystone root") from exc
        current = self.root
        for part in relative.parts:
            if part == "..":
                raise WaystoneError("Parent traversal is not allowed in Waystone paths")
            current = current / part
            if current.is_symlink():
                raise WaystoneError("Symbolic links are not allowed in Waystone data paths")
            if current.exists() and current.stat().st_uid != os.getuid():
                raise WaystoneError("Waystone data must be owned by the current user")
        return path

    def initialize(self):
        self.root.chmod(0o700)
        for directory in ("workspace/work", "workspace/imports", "store/screenshots",
                          "store/knowledge", "store/queue", "store/state"):
            self.path(directory).mkdir(mode=0o700, parents=True, exist_ok=True)

    @contextmanager
    def lock(self, *, recall=False, skip_busy=False):
        lock_path = self.path("store/state", "writer.lock")
        flags = os.O_RDONLY
        if not recall or not lock_path.is_file() or self.root.stat().st_mode & 0o077:
            self.initialize()
            flags = os.O_CREAT | os.O_RDWR
        fd = os.open(lock_path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(fd, "rb") as lock:
            if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
                raise WaystoneError("The Waystone lock must be a regular file")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if skip_busy else 0))
            except BlockingIOError:
                yield False
                return
            yield True

    def read(self, path):
        path = self.path(path)
        if not path.is_file():
            raise WaystoneError(f"Expected a regular file at {path.relative_to(self.root)}")
        return path.read_text(encoding="utf-8")

    def json(self, path, *, default=None):
        path = self.path(path)
        if not path.exists():
            return default
        return json.loads(self.read(path))

    def write(self, path, contents):
        path = self.path(path)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(contents)
                file.flush()
                os.fsync(file.fileno())
                temporary.replace(path)
                sync_directory(path.parent)
            finally:
                temporary.unlink(missing_ok=True)

    def write_json(self, path, value):
        self.write(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")

    def remove(self, path):
        path = self.path(path)
        if path.exists():
            path.unlink()
            sync_directory(path.parent)

    def report(self, path, error):
        issue = {"path": str(Path(path).relative_to(self.root)), "error": type(error).__name__}
        if issue not in self.issues:
            self.issues.append(issue)

    def files(self, directory, pattern, *, tolerate_errors=False):
        directory = self.path(directory)
        for path in sorted(directory.rglob(pattern)):
            try:
                yield self.path(path)
            except (OSError, WaystoneError) as error:
                if not tolerate_errors:
                    raise
                self.report(path, error)


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
