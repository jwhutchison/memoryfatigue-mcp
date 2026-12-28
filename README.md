# MemoryFatigue MCP

An MCP server that lets Claude, or another AI agent, use [MemoryFatigue](https://github.com/jwhutchison/MemoryFatigue)
to find and read values in the memory of running programs on Linux. It is mostly for Windows games in Wine or Proton.

**It can only read for now.** It can't change anything in a program.

> [!CAUTION]
> Even reading the memory of a game can be detected, and can get your accounts banned. Don't use this with online games or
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

## Tools

| Tool | |
|---|---|
| `find_processes` | Find a running game |
| `scan`, `narrow_scan`, `undo_narrow_scan`, `delete_scan` | Find a value by changing it in the game |
| `read_value`, `read_bytes` | Read an address, or follow pointers to it |
| `find_pointers`, `check_pointers` | Find a value again after a restart |
| `find_pattern`, `list_modules` | Look at the code and the files of a program |
| `fatigue_version` | Show or update the copy of `fatigue` |

## Skills

The server also has [skills](https://modelcontextprotocol.io/extensions/skills/overview) that explain how to use the tools
together. Claude Code needs version 2.1.331 or later for them. The tools also work without.

| Skill | |
|---|---|
| `find-value` | Find a number or a health bar in a running game |
| `find-after-restart` | Turn an address into a chain of pointers that keeps working |

## The copy of fatigue

`fatigue` is downloaded from the [releases](https://github.com/jwhutchison/MemoryFatigue/releases) when it is first needed,
and its checksum is checked. After that, the server looks for a new 2.x release once a day. Another copy on your computer is
never used or changed, unless you set `FATIGUE_PATH` to use it.

| Files | |
|---|---|
| `~/.local/share/memoryfatigue-mcp/bin` | The copies of `fatigue` |
| `~/.local/share/memoryfatigue-mcp/pointers` | Saved chains of pointers |
| `~/.cache/memoryfatigue-mcp/scans` | Scans. They can be gigabytes, and are removed when the server stops |

## Development

```sh
uv sync
uv run pytest       # needs a C compiler, and downloads fatigue unless FATIGUE_PATH is set
uv run ruff check
```
