---
name: find-value
description: Find where a running game or program keeps a value, such as gold, XP, ammo, or a health bar without a number. Use when the user wants to find, watch or look up a number in a game's memory on Linux, Wine or Proton.
---

# Find a value in a running game

The idea: scan for the value, let the user change it in the game, and keep only the places that changed in the same way.

## Before you start

- Check that this is an offline, single-player game. If it is online or has anti-cheat software, explain that even reading
  can be detected and get the account banned, and stop unless the user has permission to test it.
- `find_processes` without a query lists Windows games. The game is usually the largest. Ask if it isn't clear which one.

## If the user can see the number

1. Ask what the number is now, and what it is called. Pausing the game helps, because then it can't change in between.
2. `scan` with `int32:<number>`. Most games use `int32` for whole numbers. Give the scan a short name.
3. Ask the user to change the number in the game, by spending or earning some, and to tell you the new one.
4. `narrow_scan` with the new number. Repeat 3 and 4 until the count stops going down, usually after 2 to 4 times.
5. If a few are left, read them again after another change. Some are copies that the game only uses to draw the number.

Use different numbers every time. Going back to an earlier number removes less.

## If there is no number

For a health bar, `scan` with only a type. Try `float` first, then `int32`. Then switch between these:

- `decreased` after taking damage, `increased` after healing
- `unchanged` after some time where nothing happened to it. Do this several times, because it removes the most

The file is as large as the memory of the game. Tell the user before you start, and use `delete_scan` when done.

## If nothing is found

Try these in order, and tell the user what you are trying:

1. The user read the number too early, or it changed again. Ask again. The scan is still as it was before
2. After a wrong step, `undo_narrow_scan`
3. Other types: `float:99.5..100.5` for a range around the number, then `int64`, `int16`, `double`
4. The game displays something different from what it stores, like 10 times as much, or a percentage
5. `unaligned`, which is slower
6. The game hides its values. Scan for only a type, and use `changed` and `unchanged`

## Several values at once

If the user can see numbers that belong together, such as strength 12, vitality 19 and level 40, one `scan` with
`int32:12,19,40` and `within: 256` often finds them without changing anything.

## When it is found

Read it with `read_value`, and say what it is now. The user should compare that to the game, so don't call it found before.
Games often keep a total next to the current number, such as all the gold that was ever earned. So if you name other values
that are close, say that they are guesses, and ask the user to compare them to the game.

An absolute address only works until the game restarts. A location like `game.exe+0x3C5A8` usually works until an update.
For anything else, offer to find it again after a restart with the find-after-restart skill. To change it, use the change-value skill.
