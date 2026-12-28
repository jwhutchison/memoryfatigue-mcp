"""Changes to a program: what to write, the question for the user, and undo.

Nothing is written without the answer of the user to a question that shows exactly what changes. The checks run again
after the answer, and an answer only counts if the question is still the same.
"""

import hashlib
import math
import re
import struct
from pathlib import Path
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from memoryfatigue_mcp import fatigue, paths, processes

INTEGERS = {
    f"{sign}int{bits}": (0 if sign else -(1 << bits - 1), (1 << bits - (not sign)) - 1)
    for sign in ("", "u")
    for bits in (8, 16, 32, 64)
}
TEXT = {"utf8": "utf-8", "utf16": "utf-16-le"}
MAX_PATCH = 256 * 1024
MAX_SHOWN = 48  # bytes
BACKUP = "Back up your save first. Undo can't fix a save."


class Approval(BaseModel):
    """There is nothing to fill in, only to accept or decline."""


def clean(text: str, limit: int = 80) -> str:
    """Names come from programs and files, and must not be able to look like another part of the question."""
    text = "".join(char if char.isprintable() else "?" for char in text)
    return text if len(text) <= limit else text[:limit] + "..."


def show_hex(data: str) -> str:
    shown = " ".join(re.findall("..", data[: MAX_SHOWN * 2]))
    return shown if len(data) <= MAX_SHOWN * 2 else f"{shown} ... ({len(data) // 2} bytes)"


def _number(type: str, value: int | float | str) -> str:
    try:
        if type in INTEGERS:
            number = int(value, 0) if isinstance(value, str) else value
            low, high = INTEGERS[type]
            if number != int(number) or not low <= number <= high:
                raise ValueError
            return str(int(number))
        number = float(value)
        if not math.isfinite(number):
            raise ValueError
        struct.pack("<f" if type == "float" else "<d", number)
        return repr(number)
    except (ValueError, OverflowError):
        raise ToolError(f"{value!r} is not a valid {type}") from None


def encode(type: str, current: int | float | str, new: int | float | str) -> tuple[str, str, str, str]:
    """The arguments for --expect and --patch, and how to show them to the user."""
    if type not in TEXT:
        before, after = _number(type, current), _number(type, new)
        return f"{type}:{before}", f"{type}:{after}", before, after
    old, text = str(current).encode(TEXT[type]), str(new).encode(TEXT[type])
    if not old or len(text) > len(old):
        raise ToolError("The new text can't be longer than the current text, because something else is after it")
    return old.hex(), text.ljust(len(old), b"\0").hex(), repr(clean(str(current))), repr(clean(str(new)))


async def check_process(pid: int) -> None:
    if found := processes.anti_cheat(pid):
        raise ToolError(f"This program uses anti-cheat software ({clean(found)}), so this server doesn't change it")


def describe(process: dict[str, Any]) -> str:
    return f"{clean(process['name'])} (process {process['pid']})"


async def plan_patch(pid: int, patch: str, folder: Path) -> dict[str, Any]:
    """Check that a patch file fits, without changing anything."""
    output = await _apply(pid, patch, folder, "--dry-run")
    # With a pid, fatigue doesn't look at the program that the file is for
    if match := re.search(r"^\s*status\s*=\s*(.*?)\s*$", patch, re.MULTILINE):
        # The kernel only keeps the first 15 characters of a name
        wanted, name = match[1].lower(), output["process"]["name"].lower()
        if wanted[:15] != name[:15]:
            raise ToolError(f"This patch is for {match[1]}, not for {output['process']['name']}")
    return output


async def apply_patch(pid: int, patch: str, folder: Path) -> dict[str, Any]:
    return await _apply(pid, patch, folder, "--yes")


async def _apply(pid: int, patch: str, folder: Path, option: str) -> dict[str, Any]:
    if len(patch) > MAX_PATCH:
        raise ToolError("The patch file is too large")
    path = folder / f".patch-{hashlib.sha256(patch.encode()).hexdigest()[:32]}"
    path.write_text(patch)
    return await fatigue.run("--pid", pid, "--apply", path, option)


def patch_question(output: dict[str, Any], patch: str) -> str:
    lines = [f"Change {describe(output['process'])}?", f"Patch: {clean(output['name'] or 'without a name')}", ""]
    has_hook = False
    for one in output["patches"]:
        name = f"{clean(one['name'])}: " if one["name"] else ""
        if "hook" in one:
            has_hook = True
            # The memory for it can be in another place every time, so it isn't shown
            change = f"{show_hex(one['original'])} -> runs new code"
        else:
            change = f"{show_hex(one['original'])} -> {show_hex(one['patch'])}"
        lines.append(f"- {name}{one['address']}: {change}")
    lines += ["", f"Fingerprint of the patch file: {hashlib.sha256(patch.encode()).hexdigest()[:16]}"]
    if has_hook:
        lines += [
            "",
            "This runs new code inside of the program. Anti-cheat software looks for exactly that, and it can get you "
            "banned. Only do this offline.",
        ]
    lines += ["", BACKUP]
    return "\n".join(lines)


def undo_file(change: str) -> Path:
    try:
        path = paths.undo() / f"{paths.valid_name(change)}.mfpatch"
    except ValueError as error:
        raise ToolError(str(error)) from error
    if not path.exists():
        raise ToolError(f"There is no change {change!r}, use list_changes")
    return path


def _is_running(path: Path) -> bool:
    """Whether the exact process of an undo file still runs, even if its pid was used again."""
    values = dict(re.findall(r"^(pid|start-time|boot-id) = (.*)$", path.read_text(), re.MULTILINE))
    try:
        stat = Path(f"/proc/{int(values['pid'])}/stat").read_text()
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return stat.rpartition(")")[2].split()[19] == values["start-time"] and boot == values["boot-id"]
    except (OSError, KeyError, ValueError, IndexError):
        return False


def remove_old_undo_files() -> None:
    """They only work for one process, so they are useless after it exits."""
    for path in paths.undo().glob("*.mfpatch"):
        if not _is_running(path):
            path.unlink(missing_ok=True)


async def list_changes() -> list[dict[str, Any]]:
    changes = []
    for path in sorted(paths.undo().glob("*.mfpatch"), key=lambda path: path.stat().st_mtime, reverse=True)[:50]:
        if not _is_running(path):
            continue
        change: dict[str, Any] = {"change": path.stem}
        try:
            output = await fatigue.run("--undo", path, "--dry-run")
            change |= {
                "pid": output["pid"],
                "can_undo": True,
                "addresses": [one["address"] for one in output["changes"]],
            }
        except ToolError as error:
            change |= {"can_undo": False, "reason": str(error)}
        changes.append(change)
    return changes
