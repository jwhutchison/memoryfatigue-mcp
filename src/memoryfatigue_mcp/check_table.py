"""Checks whether the scripts of a cheat table fit the program that is running. Only reads."""

from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from memoryfatigue_mcp import fatigue
from memoryfatigue_mcp.cheat_table import Entry, Place


class Checker:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self._found: dict[tuple[str | None, str], list[int]] = {}

    async def find(self, place: Place) -> list[int]:
        """Absolute addresses of a pattern. Many scripts search for the same one."""
        assert place.pattern and place.module
        key = place.module.lower(), place.pattern
        if key not in self._found:
            self._found[key] = []
            for section in (".text", "loaded"):  # almost always code
                output = await fatigue.run(
                    "--pid", self.pid, "--map", place.module, "--section", section, "--pattern", place.pattern,
                    empty_ok=True,
                )  # fmt: skip
                if output["matchCount"]:
                    start = int(output["region"]["start"], 16)
                    self._found[key] = [start + int(match, 16) for match in output["matches"]]
                    break
        return self._found[key]

    async def read(self, place: Place, size: int) -> tuple[str, str]:
        """The address and the bytes that are there"""
        if place.pattern:
            arguments = ["--absolute", hex((await self.find(place))[0] + place.offset)]
        elif place.module:
            arguments = ["--map", place.module, "--section", "loaded", "--address", hex(place.offset)]
        else:
            arguments = ["--absolute", hex(place.offset)]
        output = await fatigue.run("--pid", self.pid, *arguments, "--read", size)
        return output["address"], output["bytes"]

    async def check(self, entry: Entry) -> dict[str, Any]:
        """Whether a script fits: yes, no, or unknown with the reason"""
        assert entry.script
        result = {"id": entry.id, "name": entry.name}
        try:
            for name, place in entry.script.patterns.items():
                count = len(await self.find(place))
                if count != 1:
                    reason = f"the pattern of {name} was found {count} times" if count else f"{name} was not found"
                    return result | {"fits": "no" if not count else "unknown", "reason": reason}
            addresses = []
            for site in entry.script.sites:
                address, data = await self.read(site.place, len(site.original) // 2)
                if data != site.original:
                    return result | {"fits": "no", "reason": f"{address} is {data}, not {site.original}"}
                addresses.append(address)
        except ToolError as error:
            if "(not_found)" in str(error) or "(memory)" in str(error):
                return result | {"fits": "no", "reason": str(error)}
            raise
        if entry.script.problems:
            return result | {"fits": "unknown", "reason": ", ".join(entry.script.problems)}
        return result | {"fits": "yes", "addresses": addresses}
