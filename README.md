# MemoryFatigue MCP

An MCP server that lets Claude, or another AI agent, use [MemoryFatigue](https://github.com/jwhutchison/MemoryFatigue)
to find and change values in the memory of running programs on Linux. It is mostly for Windows games in Wine or Proton.

> [!CAUTION]
> Changing a game, or even reading its memory, can be detected and can get your accounts banned. Don't use this with online games or
> anything that has anti-cheat software. The
> [disclaimer of MemoryFatigue](https://github.com/jwhutchison/MemoryFatigue#disclaimer) applies here too.
>
> What this reads is sent to the AI model that you use. Only use it on programs where that is fine.

## Install

Needs 64-bit x86 Linux and [uv](https://docs.astral.sh/uv/). For Claude Code:

```sh
claude mcp add --scope user memoryfatigue -- uvx --from git+https://github.com/jwhutchison/memoryfatigue-mcp memoryfatigue-mcp
```

Or from a clone of this repository:

```sh
claude mcp add --scope user memoryfatigue -- uv run --directory ~/Projects/memoryfatigue-mcp memoryfatigue-mcp
```

Then ask something like "I have 2307 gold in the game that is running, find it".

## Changes need your approval

Before anything is written, the server asks you, and shows the program, the address, and what changes. The AI can't answer
for you, because the question goes from the server to the app and not through the AI. Without an app that can ask, nothing
is written. In Claude Code, an `Elicitation` hook of yours could answer automatically, so don't add one for this.

- Nothing is written if something else is there than what you were shown
- Every change can be undone while the program runs, unless the program changed the same place since then
- Programs with common anti-cheat software are refused. That list isn't complete, so don't rely on it

Undo can't fix a save, so back it up first.

## Tools

| Tool | |
|---|---|
| `find_processes` | Find a running game |
| `scan`, `narrow_scan`, `undo_narrow_scan`, `delete_scan` | Find a value by changing it in the game |
| `read_value`, `read_bytes` | Read an address, or follow pointers to it |
| `find_pointers`, `check_pointers` | Find a value again after a restart |
| `write_value` | Change a number or text |
| `check_patch`, `apply_patch` | Check or apply a [patch file](https://github.com/jwhutchison/MemoryFatigue/blob/main/docs/patch-files.md) |
| `list_changes`, `undo_change` | Undo |
| `list_cheat_table`, `read_cheat_script` | Look at a Cheat Engine table. Nothing in it is run |
| `check_cheat_table` | Check which scripts of a table fit the running game |
| `convert_cheat_script` | Turn a script of a table into a patch file |
| `find_pattern`, `list_modules` | Look at the code and the files of a program |
| `fatigue_version` | Show or update the copy of `fatigue` |

## Skills

The server also has [skills](https://modelcontextprotocol.io/extensions/skills/overview) that explain how to use the tools
together. Claude Code needs version 2.1.331 or later for them. The tools also work without.

| Skill | |
|---|---|
| `find-value` | Find a number or a health bar in a running game |
| `find-after-restart` | Turn an address into a chain of pointers that keeps working |
| `change-value` | Change a value, and what to do if it doesn't stay |
| `patch-code` | Write and use patch files, for things like unlimited ammo |
| `cheat-tables` | Use a Cheat Engine table (`.CT`) without Cheat Engine |

## The copy of fatigue

`fatigue` is downloaded from the [releases](https://github.com/jwhutchison/MemoryFatigue/releases) when it is first needed,
and its checksum is checked. After that, the server looks for a new 2.x release once a day. Another copy on your computer is
never used or changed, unless you set `FATIGUE_PATH` to use it.

| Files | |
|---|---|
| `~/.local/share/memoryfatigue-mcp/bin` | The copies of `fatigue` |
| `~/.local/share/memoryfatigue-mcp/pointers` | Saved chains of pointers |
| `~/.local/share/memoryfatigue-mcp/state` | Undo files. They are removed after the program exits |
| `~/.cache/memoryfatigue-mcp/scans` | Scans. They can be gigabytes, and are removed when the server stops |

## Cheat Engine tables

Most scripts that replace a few instructions with others can be converted to patch files. The result is the same for
`fatigue --apply`, so it also works without this server. These are refused, with the reason:

- Scripts that share data with other scripts, or use Lua
- Scripts that don't say what the original bytes are
- Instructions and commands that aren't known for sure

The code is assembled with [Keystone](https://www.keystone-engine.org), which is installed as a separate package. It is
licensed under the GPLv2, with an exception for open source software like this.

## Development

```sh
uv sync
uv run pytest       # needs a C compiler, and downloads fatigue unless FATIGUE_PATH is set
uv run ruff check
```
