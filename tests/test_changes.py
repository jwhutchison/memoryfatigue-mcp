import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import ElicitResult

from memoryfatigue_mcp import changes, paths, processes

pytestmark = pytest.mark.anyio

GAME_PATCH = """format = 1
name = Unlimited ammo
[process]
status = game.exe
[patch shoot]
symbol = shoot
"""
AMMO = GAME_PATCH + "offset = 2\nexpect = 83 E8 11\npatch = 83 E8 00\n"
HOOK = GAME_PATCH + "expect = 89 F8 83 E8 11\nhook = B8 39 05 00 00\n"  # mov eax, 1337


class User:
    """Answers the questions"""

    def __init__(self, action="accept"):
        self.action = action
        self.questions = []
        self.before_answer = lambda: None

    async def __call__(self, context, params):
        self.questions.append(params.message)
        self.before_answer()
        return ElicitResult(action=self.action, content={} if self.action == "accept" else None)


@pytest.fixture
def user():
    return User()


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


async def fails(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert result.is_error, result.structured_content
    return result.content[0].text


async def gold(client, game):
    return (await call(client, "read_value", pid=game.pid, location=game.address, type="int32"))["values"][0]


def write(game, current=230799, new=5, type="int32"):
    return {"pid": game.pid, "location": game.address, "type": type, "current": current, "new": new}


async def test_write_and_undo(connect, start_game, user, folders):
    game = start_game()
    async with connect(elicitation_callback=user) as client:
        result = await call(client, "write_value", **write(game))
        assert await gold(client, game) == 5
        assert user.questions == [
            f"Change game.exe (process {game.pid})?\n\nint32 at {game.address}: 230799 -> 5\n\n{changes.BACKUP}"
        ]
        listed = await call(client, "list_changes")
        assert listed["changes"] == [
            {"change": result["change"], "pid": game.pid, "can_undo": True, "addresses": [game.address]}
        ]
        await call(client, "undo_change", change=result["change"])
        assert await gold(client, game) == 230799
        assert "05 00 00 00 -> 8F 85 03 00" in user.questions[1]
        assert (await call(client, "list_changes"))["count"] == 0
        assert "no change" in await fails(client, "undo_change", change=result["change"])
    assert not list(folders.glob("state/**/*.mfpatch"))  # the user's own undo files


@pytest.mark.parametrize("action", ["decline", "cancel"])
async def test_declined(connect, start_game, action):
    game = start_game()
    user = User(action)
    async with connect(elicitation_callback=user) as client:
        assert (await call(client, "write_value", **write(game)))["changed"] is False
        assert (await call(client, "apply_patch", pid=game.pid, patch=AMMO))["changed"] is False
        assert await gold(client, game) == 230799
        assert game.shoot() == 1000 - 0x11
        assert len(user.questions) == 2


async def test_undo_declined(connect, start_game, user):
    game = start_game()
    async with connect(elicitation_callback=user) as client:
        change = (await call(client, "write_value", **write(game)))["change"]
        user.action = "decline"
        assert (await call(client, "undo_change", change=change))["changed"] is False
        assert await gold(client, game) == 5


async def test_nothing_is_written_without_a_way_to_ask(connect, start_game):
    game = start_game()
    async with connect() as client:
        for tool, arguments in (("write_value", write(game)), ("apply_patch", {"pid": game.pid, "patch": AMMO})):
            with pytest.raises(MCPError, match="elicitation"):
                await client.call_tool(tool, arguments)
        assert await gold(client, game) == 230799
        assert game.shoot() == 1000 - 0x11


async def test_model_can_not_approve(connect, start_game):
    game = start_game()
    user = User("decline")
    async with connect(elicitation_callback=user) as client:
        for approval in ({}, {"action": "accept", "data": {}}, True):
            result = await client.call_tool("write_value", {**write(game), "approval": approval})
            assert result.is_error or result.structured_content["changed"] is False
        assert await gold(client, game) == 230799
        schema = next(tool for tool in (await client.list_tools()).tools if tool.name == "write_value").input_schema
        assert "approval" not in schema["properties"]


async def test_changed_while_asking(connect, start_game, user):
    game = start_game()
    user.before_answer = lambda: game.set_gold(77)
    async with connect(elicitation_callback=user) as client:
        assert "Expected different bytes" in await fails(client, "write_value", **write(game))
        assert await gold(client, game) == 77


async def test_wrong_current_value_does_not_ask(connect, start_game, user):
    game = start_game()
    async with connect(elicitation_callback=user) as client:
        assert "Expected different bytes" in await fails(client, "write_value", **write(game, current=1))
        for bad in (
            {"new": 2**31}, {"new": "1..5"}, {"new": "1,2"}, {"new": 1.5}, {"new": "x"}, {"current": "0..999999"},
            {"new": "nan", "type": "float"}, {"new": 1e300, "type": "float"}, {"new": -1, "type": "uint32"},
        ):  # fmt: skip
            assert "not a valid" in await fails(client, "write_value", **write(game, **bad))
        assert not user.questions
        assert await gold(client, game) == 230799


async def test_types(connect, start_game, user):
    game = start_game()
    base = int(game.address, 16)
    async with connect(elicitation_callback=user) as client:
        for offset, type, current, new in (
            (4, "float", 87.5, 0.1), (8, "int64", str(0x7E57ED0123456789), "-2"), (16, "utf8", "Wolf", "Owl"),
        ):  # fmt: skip
            place = {"pid": game.pid, "location": hex(base + offset), "type": type}
            await call(client, "write_value", **place, current=current, new=new)
            value = (await call(client, "read_value", **place, count=16 if type == "utf8" else 1))["values"][0]
            assert value == (pytest.approx(new) if type == "float" else -2 if type == "int64" else new)
        name = {"pid": game.pid, "location": hex(base + 16), "type": "utf8", "current": "Owl"}
        assert "longer" in await fails(client, "write_value", **name, new="Owls")
        await call(client, "write_value", **name, new="a\nb")
        assert "'Owl' -> 'a?b'\n" in user.questions[-1]  # can't add lines to the question


async def test_patch(connect, start_game, user):
    game = start_game()
    async with connect(elicitation_callback=user) as client:
        checked = await call(client, "check_patch", pid=game.pid, patch=AMMO)
        assert (checked["fits"], checked["patches"][0]["original"]) == (True, "83E811")
        assert not user.questions and game.shoot() == 1000 - 0x11

        change = (await call(client, "apply_patch", pid=game.pid, patch=AMMO))["change"]
        assert game.shoot() == 1000
        assert "Unlimited ammo" in user.questions[0] and "83 E8 11 -> 83 E8 00" in user.questions[0]
        assert "banned" not in user.questions[0] and changes.BACKUP in user.questions[0]
        assert "Expected different bytes" in await fails(client, "apply_patch", pid=game.pid, patch=AMMO)
        await call(client, "undo_change", change=change)
        assert game.shoot() == 1000 - 0x11


async def test_hook(connect, start_game, user):
    game = start_game()
    async with connect(elicitation_callback=user) as client:
        change = (await call(client, "apply_patch", pid=game.pid, patch=HOOK))["change"]
        assert game.shoot() == 1337
        assert len(user.questions) == 1 and "banned" in user.questions[0]
        await call(client, "undo_change", change=change)
        assert game.shoot() == 1000 - 0x11


async def test_wrong_patch(connect, start_game, user):
    game = start_game()
    async with connect(elicitation_callback=user) as client:
        for patch, message in (
            (AMMO.replace("game.exe", "other.exe"), "is for other.exe"),
            (AMMO.replace("83 E8 11", "11 22 33"), "Expected"),
            ("nonsense", "Invalid patch file"), (AMMO + "typo = 1\n", "Invalid patch file"),
        ):  # fmt: skip
            assert message in await fails(client, "apply_patch", pid=game.pid, patch=patch)
        assert not user.questions
        assert game.shoot() == 1000 - 0x11


async def test_anti_cheat_is_refused(connect, start_game, user, monkeypatch, tmp_path):
    maps = tmp_path / "7" / "maps"
    maps.parent.mkdir()
    maps.write_text(
        "7f0000000000-7f0000001000 r-xp 00000000 00:20 5   /games/My Game/EasyAntiCheat_x64.dll\n"
        "7f01-7f02 rw-p 0 00:00 0\n"
    )
    assert processes.anti_cheat(7, tmp_path) == "EasyAntiCheat_x64.dll"
    maps.write_text("7f0000000000-7f0000001000 r-xp 00000000 00:20 5   /games/game.exe\n")
    assert processes.anti_cheat(7, tmp_path) is None

    game = start_game()
    monkeypatch.setattr(processes, "anti_cheat", lambda pid: "BEClient.dll")
    async with connect(elicitation_callback=user) as client:
        assert "anti-cheat" in await fails(client, "write_value", **write(game))
        assert "anti-cheat" in await fails(client, "apply_patch", pid=game.pid, patch=AMMO)
        assert not user.questions


async def test_old_undo_files_are_removed(connect, start_game, user):
    game = start_game()
    async with connect(elicitation_callback=user) as client:
        old = (await call(client, "write_value", **write(game)))["change"]
        game.stop()
        assert (await call(client, "list_changes"))["count"] == 0
        game = start_game()
        new = (await call(client, "write_value", **write(game)))["change"]
        assert [path.stem for path in paths.undo().iterdir()] == [new] != [old]


def test_names_can_not_fake_the_question():
    text = changes.clean("game\nChange nothing?\x1b[2J" + "x" * 200)
    assert "\n" not in text and "\x1b" not in text and len(text) < 90
