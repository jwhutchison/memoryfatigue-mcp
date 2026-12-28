# The format of patch files

```ini
# Lines that start with # are comments. They can't follow a value
format = 1
name = Example game: enable autoloot
description = Pick up items without holding the button
source = https://example.com/where-this-came-from

[process]
status = game.exe

[patch autoloot]
section = .text
pattern = C6 86 ?? ?? 00 00 ?? F3 0F 10 8E
offset = 6
expect = 01
patch = 00
```

`format` comes first. Unknown, repeated or empty settings are errors. Numbers are decimal or `0x` hex.

| Setting in `[process]` | |
|---|---|
| `status` or `cmdline` | Name of the program, or part of its command. Exactly one |
| `map` | The file in the process to patch. Default is the program itself |

| Setting in `[patch name]` | |
|---|---|
| `section` | Default `.text`. `loaded` for an address in the whole file, like `game.exe+0x3C5A8` |
| `pattern`, `address` or `symbol` | Where to patch. Exactly one. `address` is relative to the section |
| `match` | Which match to use, from 1, if there is more than one |
| `offset` | Added to the pattern or symbol, can be negative |
| `follow` | Offsets of pointers to follow from there, like `0x10, 0x48` |
| `expect` | What must be there now. `??` is any byte |
| `patch` | What to write, or use `hook` |
| `hook` | Code to run instead of the bytes in `expect` |

`pattern`, `expect` and `patch` are hex, or a value like `int32:1337` or `float:0.5`. All patches in a file are applied, or
none of them. They can't overlap.

## Hooks

For when there is no room for the new code. Only for 64-bit programs. Everything in `expect` is replaced by a jump to the
code in `hook`, which gets its own memory and jumps back by itself.

- `expect` must be whole instructions, at least 5 bytes together. No other code may jump to the middle of them
- The replaced instructions don't run anymore. Repeat them in the hook if they are still needed
- Save and restore every register and flag that the hook changes, unless that is the point
- The address of the hook is different every time, so jumps and data have to stay inside of it. Jump over data
- After an undo, the memory of the hook stays until the program exits

```ini
# Multiply by 100 instead of adding 0x11223344
[patch multiply]
pattern = 89 F8 05 44 33 22 11
expect = 89 F8 05 44 33 22 11
hook = 6B C7 64
```

## Cheat Engine

- `aobscanmodule(name, game.exe, 8B 81 *)`: `pattern`, with `??` for `*`
- `"game.exe"+3C5A8`: `section = loaded` and `address = 0x3C5A8`. Cheat Engine numbers are hex without `0x`
- Offsets of pointers are listed from the bottom to the top. Turn them around for `follow`
- `alloc` with a `jmp`: a hook. Leave out the jumps, they are added
- `db` in the enable part is `patch`, and in the disable part `expect`

Scripts that use `globalalloc`, `registersymbol` for data, or Lua often need more than one patch file can do. Say so instead
of guessing.
