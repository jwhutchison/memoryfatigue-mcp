import json
import re

import anyio
import pytest
from mcp.extensions.skills.client import SkillsClient, SkillsClientExtension
from mcp.server.mcpserver.exceptions import ToolError

from memoryfatigue_mcp import fatigue, paths

pytestmark = pytest.mark.anyio


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


async def fails(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert result.is_error, result.structured_content
    return result.content[0].text


async def test_find_a_number(connect, start_game, folders):
    game = start_game()
    async with connect() as client:
        found = await call(client, "find_processes")
        assert game.pid in [one["pid"] for one in found["processes"]]

        first = await call(client, "scan", pid=game.pid, query="int32:230799", name="gold")
        assert first["count"] >= 1
        game.set_gold(246201)
        now = await call(client, "narrow_scan", name="gold", condition="246201")
        assert [(one["address"], one["value"]) for one in now["matches"]] == [(game.address, "246201")]
        assert now["step"] == 2

        # A wrong number doesn't lose anything
        nothing = await call(client, "narrow_scan", name="gold", condition="5")
        assert nothing["count"] == 0
        assert "still 1 match" in nothing["note"]
        game.set_gold(-7)
        assert (await call(client, "narrow_scan", name="gold", condition="-7"))["count"] == 1
        assert (await call(client, "undo_narrow_scan", name="gold"))["step"] == 2

        await call(client, "delete_scan", name="gold")
        assert "Available: none" in await fails(client, "narrow_scan", name="gold", condition="changed")
        await call(client, "scan", pid=game.pid, query="int32:-7", name="other")
        assert list(folders.glob("cache/**/other"))
    assert not list(folders.glob("cache/**/session-*"))  # nothing is left


async def test_find_a_bar_without_a_number(connect, start_game):
    game = start_game()
    async with connect() as client:
        await call(client, "scan", pid=game.pid, query="int32", name="bar", limit=1)
        for value, condition in ((230000, "decreased"), (230000, "unchanged"), (240000, "increased")):
            game.set_gold(value)
            result = await call(client, "narrow_scan", name="bar", condition=condition, limit=1000)
        assert game.address in [one["address"] for one in result["matches"]]
        assert result["count"] < 10


async def test_nothing_found(connect, start_game):
    game = start_game()
    async with connect() as client:
        result = await call(client, "scan", pid=game.pid, query="int64:0x1234567812345678", name="nothing")
        assert (result["count"], result["matches"]) == (0, [])


async def test_find_after_restart(connect, start_game):
    game = start_game()
    async with connect() as client:
        found = await call(client, "find_pointers", pid=game.pid, address=game.address, name="gold")
        assert found["count"] >= 1
        assert "another name" in await fails(client, "find_pointers", pid=game.pid, address=game.address, name="gold")
        game.stop()

        game = start_game()
        game.set_gold(987654)
        checked = await call(
            client, "check_pointers", pid=game.pid, name="gold", save_as="gold-2", value="int32:987654", limit=1000
        )
        chain = next(one for one in checked["chains"] if one["follow"] == ["0x18", "0x40"])
        assert chain["location"].startswith("game.exe+0x")
        value = await call(
            client, "read_value", pid=game.pid, type="int32", **{k: chain[k] for k in ("location", "follow")}
        )
        assert value == {"address": game.address, "values": [987654]}

        nothing = await call(client, "check_pointers", pid=game.pid, name="gold", save_as="gold-3", value="int32:1")
        assert (nothing["count"], nothing["name"]) == (0, None)
        assert "either" in await fails(client, "check_pointers", pid=game.pid, name="gold", save_as="gold-4")


async def test_read(connect, start_game):
    game = start_game()
    base = int(game.address, 16)
    async with connect() as client:

        async def read(offset, type, **options):
            arguments = {"pid": game.pid, "location": hex(base + offset), "type": type, **options}
            return (await call(client, "read_value", **arguments))["values"]

        assert await read(4, "float") == [87.5]
        assert await read(8, "int64") == [str(0x7E57ED0123456789)]  # would be rounded as a number
        assert await read(16, "utf8", count=16) == ["Wolf"]
        raw = await call(client, "read_bytes", pid=game.pid, location=game.address, size=4)
        assert raw["bytes"] == (230799).to_bytes(4, "little").hex().upper()

        pattern = await call(client, "find_pattern", pid=game.pid, pattern="DE AD BE ?? 13 37", section=".data")
        assert pattern["count"] == 1
        raw = await call(client, "read_bytes", pid=game.pid, location=pattern["addresses"][0], size=8)
        assert raw["bytes"] == "DEADBEEF1337CAFE"
        nothing = await call(client, "find_pattern", pid=game.pid, pattern="DE AD BE EF 00 00 00")
        assert nothing == {"count": 0, "addresses": []}
        modules = await call(client, "list_modules", pid=game.pid, query="game.exe")
        assert modules["count"] == 1


async def test_parallel_calls_wait_for_each_other(connect, start_game):
    """Only one process can attach to a program at a time, and models like to read several things at once"""
    game = start_game()
    results = []
    async with connect() as client:

        async def read():
            results.append(await call(client, "read_value", pid=game.pid, location=game.address, type="int32"))

        async with anyio.create_task_group() as group:
            for _ in range(12):
                group.start_soon(read)
    assert [one["values"] for one in results] == [[230799]] * 12


async def test_waits_for_another_server(monkeypatch, tmp_path):
    """Another session can be reading the same game"""
    busy = {
        "code": "attach_failed",
        "message": "Failed to attach to process 1: process 2 (fatigue-2.1.0) is already attached to it",
    }
    count = tmp_path / "count"
    script = tmp_path / "fatigue"
    script.write_text(
        f"""#!/bin/sh
echo x >> '{count}'
if [ $(wc -l < '{count}') -lt 3 ]; then echo '{json.dumps({"ok": False, "error": busy})}'; else echo '{{"ok":true}}'; fi
"""
    )
    script.chmod(0o700)
    monkeypatch.setenv("FATIGUE_PATH", str(script))
    assert await fatigue.run() == {"ok": True}
    assert count.read_text().count("x") == 3

    monkeypatch.setattr(fatigue, "BUSY_TIMEOUT", 0.3)
    script.write_text(f"#!/bin/sh\necho '{json.dumps({'ok': False, 'error': busy})}'\n")
    with pytest.raises(ToolError, match="Another session"):
        await fatigue.run()
    # A debugger can stay forever, so there is no point in waiting
    script.write_text(script.read_text().replace("fatigue-2.1.0", "gdb"))
    with pytest.raises(ToolError, match="debugger"):
        await fatigue.run()


async def test_errors(connect, start_game):
    game = start_game()
    async with connect() as client:
        assert "not in the memory" in await fails(client, "read_bytes", pid=game.pid, location="0x10", size=4)
        assert "find_processes" in await fails(client, "read_bytes", pid=2**22 + 1, location="0x10", size=4)
        for location in ("gold", "game.exe+nope", "-5", "", "game.exe+-0x5"):
            assert "not a valid address" in await fails(client, "read_bytes", pid=game.pid, location=location, size=4)
        for name in ("../gold", "/tmp/gold", ".lock", "", "a b"):
            assert "not a valid name" in await fails(client, "scan", pid=game.pid, query="int32:1", name=name)


async def test_can_not_write(connect, start_game):
    """Text from the model can't become another option of fatigue"""
    game = start_game()
    async with connect() as client:
        for option in ("--patch", "--undo", "--apply=x"):
            assert "not a valid value" in await fails(client, "scan", pid=game.pid, query=option, name="x")
            assert "not a valid value" in await fails(
                client, "read_bytes", pid=game.pid, location=f"{option}+0x10", size=4
            )
        tools = (await client.list_tools()).tools
        assert not [tool.name for tool in tools if re.search("write|patch|hook|apply", tool.name)]


async def test_skills_name_real_tools(connect):
    async with connect() as client:
        skills: SkillsClient = client.extension(SkillsClientExtension)
        found = (await skills.list_skills()).skills
        assert {skill.uri for skill in found} == {
            "skill://find-value/SKILL.md", "skill://find-after-restart/SKILL.md"
        }  # fmt: skip
        tools = {tool.name for tool in (await client.list_tools()).tools}
        for skill in found:
            text = (await skills.read_file(skill, skill.uri)).text
            used = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", text)) - {"max_offset"}
            assert used
            assert used <= tools


def test_scans_of_a_crashed_server_are_removed(folders):
    running = paths.ScanFolder()
    crashed = paths.ScanFolder()
    crashed.file("big").write_text("x")
    crashed._lock.close()
    new = paths.ScanFolder()
    assert running.path.exists() and new.path.exists() and not crashed.path.exists()
    assert running.path.stat().st_mode & 0o777 == 0o700
    running.close()
    new.close()
