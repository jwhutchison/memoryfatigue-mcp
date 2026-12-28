---
name: find-after-restart
description: Turn the address of a value in a game into a chain of pointers that still works after the game restarts. Use when an address was found and the user wants to find it again later, or a saved chain needs to be checked or stopped working.
---

# Find a value again after a restart

Most values are in a different place every time a game runs. A chain starts at a place that doesn't change, like
`game.exe+0x3D5AAC0`, and follows pointers from there. The tools find every possible chain. Almost all of them only work by
chance, and restarting the game shows which ones don't.

## Steps

1. You need the address of the value while the game is running. Use the find-value skill if you don't have it.
2. `find_pointers` with that address, and a name like `sekiro-xp`. The first results are the shortest chains, and the right
   one is often one of the first few.
3. Ask the user to restart the game, load the same save, and tell you what the value is now.
4. `find_processes` again, because the pid is different.
5. `check_pointers` with `value`, like `int32:20316`, and a new name like `sekiro-xp-2`.
6. If the value is small or common, like 0 or 1, many wrong chains fit too. Ask the user to change it first.
7. Restart and check again until the count stops going down, usually after 1 to 3 times. Restarting the whole computer once
   removes a few more.

Prefer a chain that is short, starts in the game's own file, and has small offsets. Then try it with `read_value`:
location `sekiro.exe+0x3d5aac0`, follow `["0x8", "0x160"]`.

## If there are no chains

- Larger `max_offset`, like `0x4000`. Do this first
- Then a larger `depth`, like 8. Both are slower and find more wrong ones
- The value may be a copy. Try the other addresses that the scan found

## Neighbors

Values that belong together are usually close. If the last offset is `0x160` for XP, reading 64 values of `int32` from
offset `0x40` can show the other stats. Tell the user which of them are guesses until they have compared them to the game.

## After an update of the game

The start of a chain usually moves, but the offsets often stay the same. Find the value and its pointers again, and look for
a chain with the same offsets.
