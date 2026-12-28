"""Where our files are. Everything is private to the user, because it can contain the memory of their programs."""

import fcntl
import os
import re
import shutil
import tempfile
from pathlib import Path

NAME = "memoryfatigue-mcp"


def _base(variable: str, default: str) -> Path:
    value = os.environ.get(variable, "")
    return (Path(value) if os.path.isabs(value) else Path.home() / default) / NAME


def private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def executables() -> Path:
    return private_dir(_base("XDG_DATA_HOME", ".local/share") / "bin")


def pointers() -> Path:
    """Chains of pointers are only useful after a restart, so these are kept."""
    return private_dir(_base("XDG_DATA_HOME", ".local/share") / "pointers")


def state() -> Path:
    """For fatigue, so that our undo files are separate from the ones of the user."""
    return private_dir(_base("XDG_DATA_HOME", ".local/share") / "state")


def undo() -> Path:
    return private_dir(state() / "fatigue" / "undo")


def valid_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise ValueError(f"{name!r} is not a valid name, use up to 64 letters, digits, - and _")
    return name


class ScanFolder:
    """A folder for the scans of one server. They can be gigabytes, and are useless once the game exits.

    Not in /tmp, because that is often in memory. The lock shows that the server is still running, so that the
    next one can remove what is left after a crash.
    """

    def __init__(self) -> None:
        root = private_dir(_base("XDG_CACHE_HOME", ".cache") / "scans")
        with open(root / "lock", "w") as root_lock:
            fcntl.flock(root_lock, fcntl.LOCK_EX)  # or another server could remove ours before it is locked
            for old in root.glob("session-*"):
                self._remove_if_unused(old)
            self.path = Path(tempfile.mkdtemp(prefix="session-", dir=root))
            self._lock = open(self.path / ".lock", "w")
            fcntl.flock(self._lock, fcntl.LOCK_EX)

    @staticmethod
    def _remove_if_unused(folder: Path) -> None:
        try:
            with open(folder / ".lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                shutil.rmtree(folder)
        except OSError:
            pass  # in use

    def file(self, name: str) -> Path:
        return self.path / valid_name(name)

    def close(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)
        self._lock.close()
