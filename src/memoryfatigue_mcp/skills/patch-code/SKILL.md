---
name: patch-code
description: Write, check and apply MemoryFatigue patch files, which change the code of a running game, for things like unlimited ammo, god mode or autoloot. Use for .mfpatch files, byte patterns and code hooks, or when changing a value once isn't enough.
---

# Change the code of a running game

A patch file says where to find some bytes and what to write there. `references/patch-files.md` has the format. Read it
before you write one.

## Before you start

- Only for offline, single-player games. Changed code is what anti-cheat software looks for, and hooks are the easiest to
  notice. The server refuses programs with anti-cheat software that it knows, but it doesn't know all of them.
- Ask the user to back up the save.
- Wrong code crashes the game. Tell the user to save first.

## Steps

1. Get the bytes from a source that you can name, such as the user or a page they gave you, and put it in `source`. Never
   make up a pattern or an address. For a Cheat Engine script, use the
   cheat-tables skill. For other code, use a real assembler, and never do it by hand.
2. Write the patch file. Always use `expect`.
3. `check_patch`. It changes nothing. If a pattern is found more than once, make it longer.
4. Explain to the user what the patch does, in one or two sentences.
5. `apply_patch`. The user is asked to approve it, so don't ask separately.
6. Ask the user to test it in the game, including that nothing else changed. For example, god mode that also works for
   enemies.
7. Tell them that it only lasts until the game exits, and that `undo_change` removes it before that. Offer to save the
   patch file, as `<name>.mfpatch`. They can use it without you: `fatigue --apply <name>.mfpatch`

If the user declines, stop and ask what they want instead.

## If it doesn't fit

- **Not found:** the game was probably updated, or this is for another version. Don't loosen the pattern until it fits,
  because it could then match other code
- **Expected different bytes:** the patch may be applied already. See `list_changes`
