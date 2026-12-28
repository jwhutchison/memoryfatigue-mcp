"""Downloads fatigue from its GitHub releases, and keeps our own copy of it.

The checksum is from GitHub too. It finds broken downloads, but can't tell if the release itself is bad.
"""

import fcntl
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from memoryfatigue_mcp import paths

RELEASES = "https://api.github.com/repos/jwhutchison/MemoryFatigue/releases?per_page=50"
ASSET = "fatigue"
MINIMUM = (2, 1, 0)  # another major version could have different options or output, and needs a new version of this too
CHECK_INTERVAL = 24 * 60 * 60
MAX_SIZE = 100 * 1024 * 1024

Version = tuple[int, int, int]


class ReleaseError(Exception):
    pass


@dataclass(frozen=True)
class Release:
    version: Version
    url: str
    sha256: str


def parse_version(tag: str) -> Version | None:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def is_supported(version: Version | None) -> bool:
    return version is not None and version >= MINIMUM and version[0] == MINIMUM[0]


def to_string(version: Version) -> str:
    return ".".join(map(str, version))


def _get(url: str, limit: int) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ReleaseError(f"{url} is larger than expected")
    return data


def newest() -> Release:
    """The newest release that this version of the server can use."""
    found = []
    for release in json.loads(_get(RELEASES, 10 * 1024 * 1024)):
        version = parse_version(release["tag_name"])
        if release["draft"] or release["prerelease"] or not is_supported(version):
            continue
        for asset in release["assets"]:
            digest = asset.get("digest") or ""
            if asset["name"] == ASSET and digest.startswith("sha256:"):
                found.append(Release(version, asset["browser_download_url"], digest.removeprefix("sha256:")))
    if not found:
        raise ReleaseError(f"There is no release of fatigue {MINIMUM[0]}.x with a checksum")
    return max(found, key=lambda release: release.version)


def installed(folder: Path) -> tuple[Version, Path] | None:
    """The newest copy that we have."""
    found = []
    for path in folder.glob("fatigue-*"):
        version = parse_version(path.name.removeprefix("fatigue-"))
        if is_supported(version):
            found.append((version, path))
    return max(found, default=None)


def _install(release: Release, folder: Path) -> Path:
    data = _get(release.url, MAX_SIZE)
    if hashlib.sha256(data).hexdigest() != release.sha256:
        raise ReleaseError(f"The checksum of the downloaded fatigue {to_string(release.version)} is wrong")
    path = folder / f"fatigue-{to_string(release.version)}"
    handle, temporary = tempfile.mkstemp(prefix=".download-", dir=folder)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        os.chmod(temporary, 0o700)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
    return path


def ensure(force_check: bool = False) -> tuple[Path, str | None]:
    """Our copy of fatigue, and a warning if we couldn't check for a newer one.

    Looks for a new release once a day. Without a connection, the copy that we have still works.
    """
    if override := os.environ.get("FATIGUE_PATH"):
        if not os.access(override, os.X_OK):
            raise ReleaseError(f"FATIGUE_PATH is {override}, which can't be run")
        return Path(override), None

    folder = paths.executables()
    with open(folder / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = installed(folder)
        checked = folder / ".checked"
        is_recent = checked.exists() and 0 <= time.time() - checked.stat().st_mtime < CHECK_INTERVAL
        if current and is_recent and not force_check:
            return current[1], None
        try:
            release = newest()
            if not current or release.version > current[0]:
                current = release.version, _install(release, folder)
        except (OSError, ValueError, KeyError, TypeError, ReleaseError) as error:
            if not current:
                raise ReleaseError(f"Could not download fatigue: {error}") from error
            if not force_check:
                checked.touch()  # or everything would be slow without a connection
            return current[1], f"Could not check for a new version: {error}"
        checked.touch()
        return current[1], None
