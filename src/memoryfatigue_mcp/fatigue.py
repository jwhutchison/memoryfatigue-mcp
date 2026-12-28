"""Runs fatigue, and turns its JSON into results or errors."""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import anyio
import anyio.to_thread
from mcp.server.mcpserver.exceptions import ToolError

from memoryfatigue_mcp import paths, release

HINTS = {
    "attach_failed": "The kernel may only allow this for the owner of the process, or for its parent (ptrace_scope).",
    "process_not_found": "It may have exited or restarted, use find_processes to get the new pid.",
}

# Only one process can attach to a program at a time
_lock = anyio.Lock()
BUSY_TIMEOUT = 15


def _hint(error: dict[str, str]) -> str | None:
    if other := _attached(error):
        if other.startswith("fatigue"):
            return "Another session is using it, try again later."
        return "Only one can attach at a time, so close that debugger or tool first."
    return HINTS.get(error["code"])


def _attached(error: dict[str, str]) -> str | None:
    """The name of the process that is in the way"""
    match = re.search(r"process \d+ \((.*)\) is already attached", error["message"])
    return match[1] if match else None


async def executable(force_check: bool = False) -> tuple[Path, str | None]:
    try:
        return await anyio.to_thread.run_sync(release.ensure, force_check)
    except release.ReleaseError as error:
        raise ToolError(str(error)) from error


async def run(*args: str | int | Path, empty_ok: bool = False) -> dict[str, Any]:
    """Run fatigue with --json. Cancelling this stops it.

    Calls wait for each other, and for other sessions with their own server.
    With empty_ok, finding nothing is a result and not an error.
    """
    path, _ = await executable()
    async with _lock:
        end = anyio.current_time() + BUSY_TIMEOUT
        while True:
            output = await _run_once(path, *args)
            is_busy = not output["ok"] and (_attached(output["error"]) or "").startswith("fatigue")
            if not is_busy or anyio.current_time() >= end:
                break
            await anyio.sleep(0.1)
    if output["ok"]:
        return output
    error = output["error"]
    if empty_ok and error["code"] == "not_found" and ("matchCount" in output or "chainCount" in output):
        return output
    hint = _hint(error)
    raise ToolError(f"{error['message']} ({error['code']})" + (f". {hint}" if hint else ""))


async def _run_once(path: Path, *args: str | int | Path) -> dict[str, Any]:
    # Our own stdin is the connection to the client
    command = [str(path), "--json", *map(str, args)]
    env = {**os.environ, "XDG_STATE_HOME": str(paths.state())}
    result = await anyio.run_process(command, check=False, stdin=subprocess.DEVNULL, env=env)
    try:
        return json.loads(result.stdout)
    except ValueError:
        details = result.stderr.decode(errors="replace").strip()[-500:]
        raise ToolError(f"fatigue failed with exit code {result.returncode}: {details}") from None
