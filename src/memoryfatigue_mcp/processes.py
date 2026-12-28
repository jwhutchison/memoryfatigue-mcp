"""Finds programs that could be a game."""

import os
from pathlib import Path
from typing import TypedDict

# Parts of Wine that run next to every game
WINE_PROGRAMS = {
    "conhost.exe", "explorer.exe", "lsass.exe", "plugplay.exe", "rpcss.exe", "services.exe", "start.exe", "steam.exe",
    "svchost.exe", "tabtip.exe", "winedevice.exe", "wineboot.exe", "xalia.exe",
}  # fmt: skip


# Parts of file names. This only finds the common ones
ANTI_CHEAT = ("easyanticheat", "battleye", "beclient", "beservice", "nprotect", "gameguard", "xigncode", "equ8")


class Process(TypedDict):
    pid: int
    name: str
    program: str
    is_windows: bool
    memory_mb: int


def find(query: str = "", proc: Path = Path("/proc")) -> list[Process]:
    """Processes of this user, largest first. Without a query, only Windows programs that aren't part of Wine.

    Only shows the path of the program, because the arguments can contain passwords or tokens.
    """
    found: list[Process] = []
    for folder in proc.iterdir():
        if not folder.name.isdigit() or int(folder.name) == os.getpid():
            continue
        try:
            if folder.stat().st_uid != os.getuid():
                continue
            name = (folder / "comm").read_text(errors="replace").strip()
            program = (folder / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
            pages = int((folder / "statm").read_text().split()[1])
        except (OSError, IndexError, ValueError):
            continue  # exited
        if not program:
            continue
        file = program.replace("\\", "/").rsplit("/", 1)[-1]
        is_windows = file.lower().endswith(".exe") or name.lower().endswith(".exe")
        if query:
            if query.lower() not in program.lower() and query.lower() not in name.lower():
                continue
        elif not is_windows or file.lower() in WINE_PROGRAMS:
            continue
        memory = pages * os.sysconf("SC_PAGE_SIZE") >> 20
        found.append(Process(pid=int(folder.name), name=name, program=program, is_windows=is_windows, memory_mb=memory))
    return sorted(found, key=lambda process: -process["memory_mb"])


def anti_cheat(pid: int, proc: Path = Path("/proc")) -> str | None:
    """The file of anti-cheat software that is loaded in a process, if there is any that we know."""
    try:
        maps = (proc / str(pid) / "maps").read_text(errors="replace")
    except OSError:
        return None  # then fatigue can't use it either, and says why
    for line in maps.splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6 and any(name in fields[5].lower() for name in ANTI_CHEAT):
            return fields[5].rsplit("/", 1)[-1]
    return None
