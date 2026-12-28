import subprocess
import time
from xml.sax.saxutils import escape

import pytest

from memoryfatigue_mcp import cheat_table
from memoryfatigue_mcp.cheat_table import Place, parse_address, parse_number, parse_pattern, parse_script

PATTERN = """[ENABLE]
{ Game   : game.exe
  db 11 22 in a comment }
aobscanmodule(shoot,game.exe,89 F8 83 E8 ** 90) // should be unique
alloc(newmem,$1000,shoot)
label(code)
registersymbol(shoot)
newmem:
  mov eax,edi
  jmp return
shoot+02:
  jmp newmem
return:
[DISABLE]
shoot+02:
  db 83 E8 11 90 90
/* shoot+99:
  db 00 */
unregistersymbol(shoot)
dealloc(newmem)
"""
OTHER_VERSION = PATTERN.replace("db 83 E8 11", "db 83 E8 12")
NOT_FOUND = PATTERN.replace("89 F8 83", "89 F8 84")
SYMBOL = "[ENABLE]\nalloc(pPlayer,8)\nregistersymbol(pPlayer)\npPlayer:\ndq 0\n[DISABLE]\ndealloc(pPlayer)\n"
LUA = "{$lua}\nos.execute('touch /tmp/never')\n[ENABLE]\n[DISABLE]\n"


def entry(id, name, script=None, type=None, address=None, offsets=(), children="", extra=""):
    parts = [f"<ID>{id}</ID>", f'<Description>"{escape(name)}"</Description>', extra]
    if script:
        parts.append(f"<AssemblerScript>{escape(script)}</AssemblerScript>")
    if address:
        parts.append(f"<VariableType>{type}</VariableType><Address>{escape(address)}</Address>")
    if offsets:
        parts.append("<Offsets>" + "".join(f"<Offset>{one}</Offset>" for one in offsets) + "</Offsets>")
    if children:
        parts.append(f"<CheatEntries>{children}</CheatEntries>")
    return f"<CheatEntry>{''.join(parts)}</CheatEntry>"


def table(*entries, extra=""):
    content = (
        f'<CheatTable CheatEngineTableVersion="45"><CheatEntries>{"".join(entries)}</CheatEntries>{extra}</CheatTable>'
    )
    return b"\xef\xbb\xbf" + ('<?xml version="1.0" encoding="utf-8"?>\n' + content).encode()


def values(*entries):
    return {one.id: one.value for one in cheat_table.parse(table(*entries)).entries}


def test_numbers_are_hex():
    assert [parse_number(one) for one in ("10", "#10", "$10", "0x10", "-10", "270F")] == [16, 10, 16, 16, -16, 0x270F]
    assert [parse_number(one) for one in ("", "xyz", "10+", "#1F")] == [None] * 4


def test_addresses():
    assert parse_address('"sekiro.exe"+66DA63') == Place(0x66DA63, "sekiro.exe")
    assert parse_address("my-game.exe+10-#4") == Place(12, "my-game.exe")
    assert parse_address("game.exe") == Place(0, "game.exe")
    assert parse_address("143B49D10") == Place(0x143B49D10)
    assert parse_address("Shoot+3", {"shoot": Place(0, "game.exe", "90")}) == Place(3, "game.exe", "90")
    for text in ("pPlayer", "pPlayer+8", "[game.exe+8]", "game.exe+rax", "game.exe+8*4", ""):
        assert parse_address(text) is None


def test_patterns():
    assert parse_pattern("89 f8 ** * ? ?? 90") == "89 F8 ?? ?? ?? ?? 90"
    assert parse_pattern("89F8**90") == "89 F8 ?? 90"
    for text in ("4? 89", "89 F", "?? **", "", "xx 11", "89F"):
        assert parse_pattern(text) is None


def test_pointers():
    found = values(
        entry(1, "xp", type="4 Bytes", address='"game.exe"+3D5AAC0', offsets=("160", "8")),
        entry(2, "player", type="4 Bytes", address="game.exe+100", offsets=("0", "10"), children=(
            entry(3, "health", type="Float", address="+18", children=entry(4, "next", type="Byte", address="+2"))
            + entry(5, "weapon", type="2 Bytes", address="+20", offsets=("7C",))
        )),
        entry(6, "fixed", type="4 Bytes", address="game.exe+200", children=entry(7, "a", type="4 Bytes", address="+4")),
        entry(8, "negative", type="4 Bytes", address="game.exe+200", offsets=("-8",)),
        entry(9, "expression", type="4 Bytes", address="game.exe+200", offsets=("eax*4",)),
    )  # fmt: skip
    assert (found["1"].place, found["1"].follow, found["1"].type) == (Place(0x3D5AAC0, "game.exe"), [8, 0x160], "int32")
    assert (found["3"].place, found["3"].follow, found["3"].type) == (Place(0x100, "game.exe"), [0x10, 0x18], "float")
    assert (found["4"].follow, found["4"].type) == ([0x10, 0x1A], "uint8")
    assert found["5"].follow == [0x10, 0x20, 0x7C]
    assert found["2"].follow == [0x10, 0]  # not changed by its children
    assert found["7"].place == Place(0x204, "game.exe")
    for id in "89":
        assert found[id].place is None and found[id].problem


def test_values_that_can_not_be_found():
    result = cheat_table.parse(table(
        entry(1, "make", script=SYMBOL),
        entry(2, "player", type="4 Bytes", address="pPlayer", offsets=("0",),
              children=entry(3, "health", type="4 Bytes", address="+8")),
        entry(4, "leftover", type="4 Bytes", address="7FFF92AFE20"),
        entry(5, "strange", type="Custom", address="game.exe+1"),
        entry(6, "group", children=entry(7, "lost", type="4 Bytes", address="+8")),
    ))  # fmt: skip
    found = {one.id: one.value for one in result.entries}
    assert found["2"].place is None and found["3"].place is None
    assert found["2"].needs == found["3"].needs == "pPlayer"
    assert result.scripts_with("pplayer") == ["1"]
    assert "absolute" in found["4"].problem and "Custom" in found["5"].problem and "relative" in found["7"].problem
    assert result.find("3").groups == ["player"]


def test_scripts():
    script = parse_script(PATTERN)
    assert script.problems == []
    assert script.patterns == {"shoot": Place(0, "game.exe", "89 F8 83 E8 ?? 90")}
    assert [(one.place.offset, one.original) for one in script.sites] == [(2, "83E8119090")]
    fixed = parse_script(
        '[ENABLE]\n"game.exe"+10:\njmp x\n[DISABLE]\ndealloc(x)\n"game.exe"+10:\ndb 89 1\ndb 7C\n//ret\n'
    )
    assert [(one.place, one.original) for one in fixed.sites] == [(Place(0x10, "game.exe"), "89017C")]
    for text, problem in (
        (LUA, "Lua"), ("[ENABLE]\nluacall(x())\n" + PATTERN, "Lua"), (SYMBOL, "original bytes"),
        (PATTERN.replace("89 F8 83", "8? F8 83"), "not supported"),
        (PATTERN.replace("shoot+02:\n  db", "other+02:\n  db"), "other+02"),
        (PATTERN.replace("aobscanmodule(shoot,game.exe,", "aobscan(shoot,"), "outside"), ("nonsense", "original bytes"),
    ):  # fmt: skip
        assert problem in ", ".join(parse_script(text).problems)


def test_comments():
    text = (
        "[ENABLE]\na // {\nb {x\n//}c\n/* { */ d\n{$lua}\nx = {1}\n{$asm}\ne\n"
        "{$lua}\n// }\n[DISABLE]\nf {never closed\ng"
    )
    script = parse_script(text)
    assert (script.enable, script.disable, script.uses_lua) == (["a", "b c", "d", "e"], ["f"], True)


@pytest.mark.parametrize("part", [
    "{", "/*", "//", "{$lua}", "{$lua}\n", ":", "a:\n", "aobscanmodule(", "a-", "+1", " ", '"', "db 1 ", "*/", "}", "[",
])  # fmt: skip
def test_hostile_scripts_are_not_slow(part):
    text = part * (400_000 // len(part))
    start = time.monotonic()
    parse_script(f"[ENABLE]\n{text}\n[DISABLE]\n{text}\n")
    parse_address(text[:1000])
    assert time.monotonic() - start < 3


def test_unusual_files(tmp_path):
    for data in (
        b"", b"MZ\x00\x01", b"<html></html>", b"<CheatTable>",
        b'<!DOCTYPE x [<!ENTITY a "aaaa">]><CheatTable>&a;</CheatTable>',
    ):  # fmt: skip
        with pytest.raises(cheat_table.TableError):
            cheat_table.parse(data)
    nested = b"<CheatEntries><CheatEntry>" * 5000 + b"</CheatEntry></CheatEntries>" * 5000
    assert len(cheat_table.parse(b"<CheatTable>" + nested + b"</CheatTable>").entries) == 5000
    secret = tmp_path / "secret.txt"
    secret.write_text("password")
    for path in (secret, tmp_path / "missing.CT", tmp_path):
        with pytest.raises(cheat_table.TableError) as error:
            cheat_table.load(str(path))
        assert "password" not in str(error.value)


@pytest.fixture
def path(tmp_path, game_path):
    symbols = subprocess.run(["nm", game_path], check=True, capture_output=True, text=True).stdout
    fixed = next(line.split()[0].lstrip("0") for line in symbols.splitlines() if line.endswith(" D fixed"))
    file = tmp_path / "my table.CT"
    file.write_bytes(table(
        entry(1, "Combat", children=entry(2, "Unlimited ammo", PATTERN) + entry(3, "Old ammo", OTHER_VERSION)),
        entry(4, "Missing", NOT_FOUND), entry(5, "Player", SYMBOL), entry(6, "Script", LUA),
        entry(7, "Common", PATTERN.replace("89 F8 83 E8 ** 90", "00 00")),
        entry(8, "Fixed number", type="4 Bytes", address=f'"game.exe"+{fixed}'),
        entry(9, "Health", type="4 Bytes", address="pPlayer+8"),
        extra="<LuaScript>os.execute('touch /tmp/never')</LuaScript>",
    ))  # fmt: skip
    return str(file)


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


@pytest.mark.anyio
async def test_list(connect, path):
    async with connect() as client:
        result = await call(client, "list_cheat_table", path=path)
        assert (result["count"], result["table_has_lua"]) == (9, True)
        found = {one["id"]: one for one in result["entries"]}
        assert found["2"] == {"id": "2", "name": "Unlimited ammo", "group": "Combat", "kind": "script"}
        assert found["1"]["kind"] == "group" and found["9"]["scripts"] == ["5"] and "location" not in found["9"]
        combat = await call(client, "list_cheat_table", path=path, query="combat")
        assert [one["id"] for one in combat["entries"]] == ["1", "2", "3"]
        page = await call(client, "list_cheat_table", path=path, kind="value", skip=1, limit=1)
        assert (page["count"], [one["id"] for one in page["entries"]]) == (2, ["9"])
        assert (await call(client, "read_cheat_script", path=path, id="2"))["script"] == PATTERN
        for arguments in ({"path": path, "id": "1"}, {"path": path, "id": "x"}, {"path": "/etc/passwd", "id": "1"}):
            assert (await client.call_tool("read_cheat_script", arguments)).is_error


@pytest.mark.anyio
async def test_check(connect, start_game, path):
    game = start_game()
    async with connect() as client:
        result = await call(client, "check_cheat_table", pid=game.pid, path=path)
        found = {one["id"]: one for one in result["scripts"]}
        assert {id: one["fits"] for id, one in found.items()} == {
            "2": "yes", "3": "no", "4": "no", "5": "unknown", "6": "unknown", "7": "unknown"
        }  # fmt: skip
        assert result["counts"] == {"yes": 1, "no": 2, "unknown": 3}
        assert "not found" in found["4"]["reason"] and "times" in found["7"]["reason"] and "Lua" in found["6"]["reason"]
        assert "83E8119090, not 83E8129090" in found["3"]["reason"]
        code = await call(client, "read_bytes", pid=game.pid, location=found["2"]["addresses"][0], size=5)
        assert code["bytes"] == "83E8119090"
        only = await call(client, "check_cheat_table", pid=game.pid, path=path, ids=["3"])
        assert [one["id"] for one in only["scripts"]] == ["3"]
        assert game.shoot() == 1000 - 0x11

        listed = await call(client, "list_cheat_table", path=path, query="fixed")
        value = await call(client, "read_value", pid=game.pid, location=listed["entries"][0]["location"], type="int32")
        assert value["values"] == [4243]
        gone = await client.call_tool("check_cheat_table", {"pid": 2**22 + 1, "path": path})
        assert gone.is_error  # and not "no" for everything
