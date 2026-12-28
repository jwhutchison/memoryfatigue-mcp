---
name: change-value
description: Change a number or text in a running game, such as gold, XP, ammo or a stat, and undo it. Use when the user wants to set, edit, add or give something in a game's memory on Linux, Wine or Proton, after or together with finding it.
---

# Change a value in a running game

## Before you start

- Only for offline, single-player games. Changing an online game can get the account banned, and is unfair to others. If it
  isn't clear, ask.
- Ask the user to back up the save, once per game. A changed value is saved like any other, and undo can't fix a save.
- You need the address. Use the find-value skill, or a chain of pointers that was saved before.

## Steps

1. `read_value`, and check with the user that this is what the game shows.
2. `write_value` with that as `current`, and the `new` value. The user is asked to approve it, so don't ask separately. Say
   what you are about to change before you call it.
3. `read_value` again. The game can write its own value over it.
4. Ask the user whether the game shows it. Many games only redraw a number when it changes or a menu is opened.

If the user declines, stop and ask what they want instead. Don't try it in another way.

## Choosing a value

Stay well below the limit of the type, and prefer something the game could have reached by itself. Large jumps can break
quests, achievements, or the save. Don't change values that you only guess the meaning of.

## If it doesn't work

- **It changes back at once:** this address is a copy, or the game calculates it from something else. Try the other
  addresses that the scan found
- **It isn't `current` anymore:** the value changes all the time. Ask the user to pause the game
- **It works, but doesn't last,** like health or ammo: the code that changes it has to be patched, see the patch-code skill

## Undo

`undo_change` only works while the value is still what was written. If the user spent some of the gold since then, use
`write_value` to set what they want.
