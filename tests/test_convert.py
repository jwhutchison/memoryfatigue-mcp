import pytest
from mcp_types import ElicitResult
from test_cheat_table import entry, table

from memoryfatigue_mcp import cheat_table
from memoryfatigue_mcp.assembler import AssembleError, Assembler, data, number
from memoryfatigue_mcp.convert import ConvertError, convert

# These are the same as what the GNU assembler makes of them
INSTRUCTIONS = """
mov [rcx+7C],270F                 C7 41 7C 0F 27 00 00
mov [rcx+08],#20                  C7 41 08 14 00 00 00
cmp [rcx+50],0                    83 79 50 00
cmp [rbx+74],FFFFFFFF             83 7B 74 FF
cmp byte ptr [rax],1              80 38 01
cmp word ptr [rax],8000           66 81 38 00 80
mov eax,[rcx+00000134]            8B 81 34 01 00 00
mov [rbp-10],r9                   4C 89 4D F0
lea rcx,[rdi+00007B50]            48 8D 8F 50 7B 00 00
mov [rsi+08],(float)9             C7 46 08 00 00 10 41
movss xmm0,[rax+00000164]         F3 0F 10 80 64 01 00 00
movaps [rsp+50],xmm1              0F 29 4C 24 50
mulps xmm9,[r13+r12*8+10]         47 0F 59 4C E5 10
sub eax,#-256                     2D 00 FF FF FF
add rax,FFFFFFFFFFFFFFFF          48 83 C0 FF
mov cl,99                         B1 99
shr rcx,35                        48 C1 E9 35
xor edx,edx                       31 D2
inc [rax]                         FF 00
push rbx                          53
push [rcx+8]                      FF 71 08
cmovl eax,ecx                     0F 4C C1
int 3                             CC
ret                               C3
nop 5                             90 90 90 90 90
jmp rax                           FF E0
"""
REFUSED = """
mov cl,199 | mov al,-81 | mov [rax],1FFFFFFFF | add rax,FFFFFFFF | mov [rax+80000000],eax | shr eax,40 | mov eax,-80000001
mov eax,[143B49D10] | mov eax,[other] | jmp other | call 140001000 | mov eax,other | lea eax,[eax+4] | mov rax,[rax+rbx*3]
movzx eax,[rcx] | mov [rax],[rbx] | foo eax | syscall | int 80 | loop code | mov eax | mov eax,ebx,ecx | mov eax,rbx
mov eax,1; ret | mov eax,[rax | mov eax,'a' | mov eax,[var+rax] | mov eax,var | mov [rax],var | add rax,var | cmp 5,eax
rep movsb | lock inc [rax] | mov eax,fs:[30] | movss xmm0,(float)1 | nop 0 | mov eax,xmm0 | ret 8 | mov rax,var+9999
"""


@pytest.mark.parametrize("line", INSTRUCTIONS.strip().splitlines())
def test_instructions(line):
    text, expected = line[:34].strip(), line[34:]
    assert Assembler({}).instruction(text).code.hex(" ").upper() == expected


@pytest.mark.parametrize("line", [one.strip() for one in REFUSED.replace("\n", "|").split("|") if one.strip()])
def test_unknown_instructions_are_refused(line):
    with pytest.raises(AssembleError):
        Assembler({"var": "var", "code": "code"}).instruction(line)


def test_references():
    assembler = Assembler({"var": "var"})
    for text, expected in (
        ("mov [var],rcx", "48 89 0D F9 0F 00 00"), ("cmp [var+4],5", "83 3D FD 0F 00 00 05"),
        ("mov rbx,var", "48 8D 1D F9 0F 00 00"), ("jne var", "0F 85 FA 0F 00 00"), ("jmp short var", "E9 FB 0F 00 00"),
    ):  # fmt: skip
        assert assembler.instruction(text).at(0x1000, lambda name: 0x2000).hex(" ").upper() == expected


def test_data():
    assert data("dd", "(float)3 #16,10") == bytes.fromhex("000040401000000010000000")
    assert data("db", "48 8d,FF -1") == bytes.fromhex("488DFFFF")
    assert data("dq", "(double)1") == bytes.fromhex("000000000000F03F")
    assert number("(int)16") == 16
    for directive, text in (
        ("db", "100"),
        ("db", "'a'"),
        ("dd", "name"),
        ("dd", ""),
        ("dq", "(float)1"),
        ("dd", "(double)1"),
    ):
        with pytest.raises(AssembleError):
            data(directive, text)


def script(code, site="  jmp newmem\n  nop 2\nreturn:", more="", original="89 F8 83 E8 11 90 90", at="shoot"):
    return f"""[ENABLE]
aobscanmodule(shoot,game.exe,89 F8 83 E8 11 90 90 C3)
alloc(newmem,$1000,shoot)
label(code)
label(return)
{more}
newmem:
{code}
{at}:
{site}
registersymbol(shoot)
[DISABLE]
{at}:
  db {original}
unregistersymbol(shoot)
dealloc(newmem)
"""


# What shoot(1000) returns, which is 1000 - 0x11 without a change
WORKING = {
    "number": (script("  mov eax,#1337\n  jmp return"), [1337]),
    "without a jump at the end": (script("  mov eax,#1337"), [1337]),
    "data": (script("  mov eax,edi\n  sub eax,[cost]\n  jmp return", more="alloc(cost,4)\ncost:\n  dd #5"), [995]),
    "data after the code": (script("  mov eax,edi\n  sub eax,[cost]\n  jmp return\ncost:\n  dd 5"), [995]),
    "address": (script("push rbx\nmov rbx,cost\nmov eax,edi\nadd eax,[rbx+4]\npop rbx\njmp return\ncost:\ndd 1 2"), [1002]),
    "counter": (script("  inc [n]\n  mov eax,[n]\n  jmp return", more="alloc(n,4)\nn:\n  dd 0"), [1, 2, 3]),
    "conditions": (script("cmp edi,#1000\nje @f\nmov eax,1\njmp return\n@@:\nmov eax,2\ntest eax,eax\njne return\nint 3"), [2]),
    "backward": (script("xor eax,eax\n@@:\nadd eax,3\ncmp eax,#10\njl @b\njmp return"), [12]),
    "entry in the middle": (script("  mov eax,1\n  jmp return\ncode:\n  mov eax,2\n  jmp return", "jmp code\nnop 2\nreturn:"), [2]),
    "floats": (
        script(
            "cvtsi2ss xmm0,edi\nmulss xmm0,[half]\nmovaps xmm1,[all]\naddss xmm0,xmm1\ncvttss2si eax,xmm0\njmp return",
            more="alloc(half,4)\nhalf:\ndd (float)0.5\nalloc(all,16)\nall:\ndd (float)7 0 0 0",
        ),
        [507],
    ),
    "only bytes": (script("", "  db 00", original="11", at="shoot+04"), [1000]),
    "instructions in place": (script("", "  sub eax,1", original="83 E8 11", at="shoot+02"), [999]),
}  # fmt: skip


def conversion(text, *others):
    result = cheat_table.parse(table(entry(1, "<= Ammo [test]\nx = 1", text), *others))
    return convert(result, result.find("1"), "my table.CT")


@pytest.mark.anyio
@pytest.mark.parametrize("name", WORKING)
async def test_converted_scripts_work(connect, start_game, tmp_path, name):
    text, expected = WORKING[name]
    path = tmp_path / "table.CT"
    path.write_bytes(table(entry(1, "Ammo", text)))
    game = start_game()

    async def accept(context, params):
        return ElicitResult(action="accept", content={})

    async def call(tool, **arguments):
        result = await client.call_tool(tool, arguments)
        assert not result.is_error, result.content
        return result.structured_content

    async with connect(elicitation_callback=accept) as client:
        assert (await call("check_cheat_table", pid=game.pid, path=str(path)))["counts"]["yes"] == 1
        patch = (await call("convert_cheat_script", path=str(path), id="1"))["patch"]
        assert game.shoot() == 1000 - 0x11
        change = (await call("apply_patch", pid=game.pid, patch=patch))["change"]
        assert [game.shoot() for _ in expected] == expected
        await call("undo_change", change=change)
        assert game.shoot() == 1000 - 0x11


def test_patch_file():
    result = conversion(script("mov eax,5\njmp return"))
    assert (
        result.patch
        == """format = 1
name = Ammo test x = 1
source = my table.CT, entry 1

[process]
status = game.exe

[patch Ammo test x = 1]
pattern = 89 F8 83 E8 11 90 90 C3
offset = 0
expect = 89 F8 83 E8 11 90 90
hook = B8 05 00 00 00 E9 00 00 00 00
"""
    )
    assert result.listing == ["0000  B8 05 00 00 00  mov eax,5", "0005  E9 00 00 00 00  jmp return"]
    fixed = script("mov eax,5\njmp return", at='"game.exe"+1A0')
    assert "section = loaded\naddress = 0x1a0\nexpect" in conversion(fixed).patch


GOOD = "mov eax,5\njmp return"
REASONS = {
    "restores 5": script(GOOD, original="89 F8 83 E8 11"),
    "after the jump": script(GOOD, "jmp newmem\nmov eax,1\nreturn:"),
    "to the middle": script(GOOD, "jmp newmem\nreturn:\nnop 2"),
    "more than it restores": script("", "mov eax,1", original="89 F8"),
    "not the same": script(GOOD).replace("[DISABLE]\nshoot:", "[DISABLE]\nshoot+1:"),
    "somewhere else": script("mov eax,5\njmp elsewhere", more="").replace(
        "nop 2\nreturn:", "nop 2\nelsewhere:\nreturn:"
    ),
    "between its instructions": script("mov eax,edi\ndb 48 8D 05 00 00 00 00\njmp return"),
    "readmem": script("readmem(shoot,7)\njmp return"),
    "createthread": script(GOOD, more="createthread(newmem)"),
    "Lua": script("luacall(x())\n" + GOOD),
    "is in other": script("mov rax,other\n" + GOOD, more="alloc(other,8)"),
    "twice": script("code:\nmov eax,5\ncode:\njmp return"),
    "@@": script("je @f\njmp return"),
    "doesn't fit": script("mov cl,0199\njmp return"),
    "program itself": script(GOOD).replace("game.exe", "other.dll"),
}


@pytest.mark.parametrize("reason", REASONS)
def test_refused(reason):
    with pytest.raises(ConvertError) as error:
        conversion(REASONS[reason])
    if reason not in ("somewhere else", "readmem", "createthread"):
        assert reason in str(error.value)


def test_scripts_that_share_data():
    maker = script(GOOD, more="globalalloc(player,8)")
    user = script("mov rbx,player\njmp return")
    with pytest.raises(ConvertError, match="shares player with the script 2"):
        conversion(maker, entry(2, "User", user))
    with pytest.raises(ConvertError, match="needs player from the script 2"):
        conversion(user, entry(2, "Maker", maker))
    own = script("mov [health],rcx\n" + GOOD, more="alloc(health,8)\nregistersymbol(health)\nhealth:\ndq 0")
    assert conversion(own, entry(2, "The same", own)).notes == [
        "Other entries of the table that use health don't work with this"
    ]
