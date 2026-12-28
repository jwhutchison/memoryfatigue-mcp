import os
import shutil
import subprocess

import pytest
from mcp.client.client import Client
from mcp.extensions.skills.client import SkillsClientExtension

from memoryfatigue_mcp import release
from memoryfatigue_mcp.server import mcp


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
def fatigue_path(tmp_path_factory):
    """The real fatigue, downloaded once"""
    if path := os.environ.get("FATIGUE_PATH"):
        return path
    folder = tmp_path_factory.mktemp("data")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_DATA_HOME", str(folder))
        return str(release.ensure()[0])


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    """Never touch the real files of the user"""
    monkeypatch.delenv("FATIGUE_PATH", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return tmp_path


class Game:
    def __init__(self, path):
        # Without rseq, because the kernel changes that memory at any time
        env = {**os.environ, "GLIBC_TUNABLES": "glibc.pthread.rseq=0"}
        self.process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        self.address = self.process.stdout.readline().strip()
        self.pid = self.process.pid

    def set_gold(self, value):
        self.process.stdin.write(f"{value}\n")
        self.process.stdin.flush()
        assert self.process.stdout.readline() == "ok\n"

    def shoot(self):
        self.process.stdin.write("s\n")
        self.process.stdin.flush()
        return int(self.process.stdout.readline())

    def stop(self):
        self.process.kill()
        self.process.communicate()


@pytest.fixture(scope="session")
def game_path(tmp_path_factory):
    compiler = shutil.which("cc") or pytest.fail("The tests need a C compiler")
    path = tmp_path_factory.mktemp("game") / "game.exe"  # so that it is found like a Windows game
    source = os.path.join(os.path.dirname(__file__), "game.c")
    subprocess.run([compiler, "-O1", "-g", source, "-o", path], check=True)
    return path


@pytest.fixture
def start_game(game_path):
    games = []

    def start():
        games.append(Game(game_path))
        return games[-1]

    yield start
    for game in games:
        game.stop()


@pytest.fixture
def connect(fatigue_path, monkeypatch):
    monkeypatch.setenv("FATIGUE_PATH", fatigue_path)
    return lambda **options: Client(mcp, extensions=[SkillsClientExtension()], **options)
