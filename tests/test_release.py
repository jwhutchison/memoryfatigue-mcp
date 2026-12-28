import hashlib
import json
import os
import urllib.error

import pytest

from memoryfatigue_mcp import paths, release


class GitHub:
    """Fake releases"""

    def __init__(self, monkeypatch):
        self.releases = []
        self.files = {}
        self.requests = []
        self.is_offline = False
        monkeypatch.setattr(release, "_get", self.get)

    def add(self, tag, content=b"#!/bin/sh\n", **options):
        url = f"https://example.invalid/{tag}"
        self.files[url] = content
        asset = {
            "name": "fatigue",
            "browser_download_url": url,
            "digest": options.pop("digest", "sha256:" + hashlib.sha256(content).hexdigest()),
        }
        self.releases.append({"tag_name": tag, "draft": False, "prerelease": False, "assets": [asset], **options})

    def get(self, url, limit):
        self.requests.append(url)
        if self.is_offline:
            raise urllib.error.URLError("offline")
        return json.dumps(self.releases).encode() if url == release.RELEASES else self.files[url]


@pytest.fixture
def github(monkeypatch):
    return GitHub(monkeypatch)


def expire():
    os.utime(paths.executables() / ".checked", (0, 0))


def test_install_and_update(github):
    github.add("v2.1.0")
    path, warning = release.ensure()
    assert (path.name, warning, os.access(path, os.X_OK)) == ("fatigue-2.1.0", None, True)

    github.add("v2.1.10", b"new")
    github.add("v2.1.9", b"older")
    count = len(github.requests)
    assert release.ensure()[0] == path  # only once a day
    assert len(github.requests) == count
    expire()
    assert release.ensure()[0].read_bytes() == b"new"


def test_check_now(github):
    github.add("v2.1.0")
    release.ensure()
    github.add("v2.2.0")
    assert release.ensure(force_check=True)[0].name == "fatigue-2.2.0"


def test_unusable_releases(github):
    github.add("v2.1.0")
    github.add("v3.0.0")
    github.add("v2.0.0")
    github.add("v1.4")
    github.add("sekiro-v1.0")
    github.add("v2.3.0", draft=True)
    github.add("v2.4.0", prerelease=True)
    github.add("v2.5.0", digest=None)
    github.add("v2.6.0", assets=[])
    assert release.ensure()[0].name == "fatigue-2.1.0"


def test_offline(github):
    github.is_offline = True
    with pytest.raises(release.ReleaseError, match="Could not download"):
        release.ensure()
    github.is_offline = False
    github.add("v2.1.0")
    path, _ = release.ensure()
    github.is_offline = True
    expire()
    assert release.ensure() == (path, "Could not check for a new version: <urlopen error offline>")
    assert release.ensure() == (path, None)  # doesn't try again every time


def test_wrong_checksum(github):
    github.add("v2.1.0")
    path, _ = release.ensure()
    github.add("v2.2.0", digest="sha256:" + "0" * 64)
    result, warning = release.ensure(force_check=True)
    assert result == path
    assert "checksum" in warning
    assert [one.name for one in paths.executables().glob("fatigue-*")] == ["fatigue-2.1.0"]


def test_override(github, monkeypatch):
    monkeypatch.setenv("FATIGUE_PATH", "/bin/sh")
    assert str(release.ensure()[0]) == "/bin/sh"
    monkeypatch.setenv("FATIGUE_PATH", "/nope")
    with pytest.raises(release.ReleaseError):
        release.ensure()
    assert not github.requests
