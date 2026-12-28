"""Runs fatigue, and turns its JSON into results or errors."""

import json
from pathlib import Path
from typing import Any

import anyio
import anyio.to_thread
from mcp.server.mcpserver.exceptions import ToolError

from memoryfatigue_mcp import release

HINTS = {
    "attach_failed": "The kernel may only allow this for the owner of the process, or for its parent (ptrace_scope).",
    "process_not_found": "It may have exited or restarted, use find_processes to get the new pid.",
}


async def executable(force_check: bool = False) -> tuple[Path, str | None]:
    try:
        return await anyio.to_thread.run_sync(release.ensure, force_check)
    except release.ReleaseError as error:
        raise ToolError(str(error)) from error


async def run(*args: str | int | Path, empty_ok: bool = False) -> dict[str, Any]:
    """Run fatigue with --json. Cancelling this stops it.

    With empty_ok, finding nothing is a result and not an error.
    """
    path, _ = await executable()
    result = await anyio.run_process([str(path), "--json", *map(str, args)], check=False, stdin=None)
    try:
        output = json.loads(result.stdout)
    except ValueError:
        details = result.stderr.decode(errors="replace").strip()[-500:]
        raise ToolError(f"fatigue failed with exit code {result.returncode}: {details}") from None
    if output["ok"]:
        return output
    error = output["error"]
    if empty_ok and error["code"] == "not_found" and ("matchCount" in output or "chainCount" in output):
        return output
    hint = HINTS.get(error["code"])
    raise ToolError(f"{error['message']} ({error['code']})" + (f". {hint}" if hint else ""))
