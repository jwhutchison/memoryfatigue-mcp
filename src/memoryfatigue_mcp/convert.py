"""Turns a script from a cheat table into a patch file, or says why that isn't possible."""

import re
from dataclasses import dataclass, field

from memoryfatigue_mcp.assembler import AssembleError, Assembler, Instruction, data
from memoryfatigue_mcp.cheat_table import Entry, Place, Table, call_arguments, parse_address

IGNORED = r"(?:label|registersymbol|unregistersymbol|dealloc|aobscanmodule)"
ALIGNMENT = 16  # for movaps and others
END = "*end"  # where the hook ends, and jumps back


class ConvertError(Exception):
    pass


@dataclass
class Conversion:
    patch: str
    listing: list[str]
    notes: list[str]


@dataclass
class _Block:
    """What a script writes at one place"""

    place: Place | None  # None for new memory
    items: list[tuple[str, str]] = field(default_factory=list)  # (label or line, text)


def convert(table: Table, entry: Entry, source: str) -> Conversion:
    script = entry.script
    if not script:
        raise ConvertError(f"Entry {entry.id} is not a script")
    if script.problems:
        raise ConvertError(", ".join(script.problems))
    _check_sharing(table, entry)
    return _Converter(entry, source).run()


def _check_sharing(table: Table, entry: Entry) -> None:
    assert entry.script
    for symbol in entry.script.symbols:
        word = re.compile(rf"(?<!\w){re.escape(symbol)}(?!\w)", re.IGNORECASE)
        for other in table.entries:
            if other is entry or not other.script:
                continue
            if symbol.lower() in map(str.lower, [*other.script.symbols, *other.script.patterns]):
                continue  # has its own
            if any(word.search(line) for line in other.script.enable):
                raise ConvertError(f"it shares {symbol} with the script {other.id} ({other.name})")
    words = {word.lower() for line in entry.script.enable for word in re.findall(r"[a-zA-Z_]\w*", line)}
    own = {one.lower() for one in [*entry.script.symbols, *entry.script.patterns]}
    own |= {arguments[0].lower() for line in entry.script.enable if (arguments := call_arguments(line, r"\w+"))}
    for other in table.entries:
        for symbol in other.script.symbols if other.script and other is not entry else []:
            if symbol.lower() in words - own:
                raise ConvertError(f"it needs {symbol} from the script {other.id} ({other.name})")


class _Converter:
    def __init__(self, entry: Entry, source: str) -> None:
        assert entry.script
        self.entry, self.script, self.source = entry, entry.script, source
        self.memory: dict[str, _Block] = {}
        self.sites: list[_Block] = []
        self.labels: dict[str, str] = {}
        self.notes: list[str] = []
        self.listing: list[str] = []

    def run(self) -> Conversion:
        self._read()
        self.assembler = Assembler(self.labels | {name: name for name in self.memory})
        originals = {self._key(site.place): site.original for site in self.script.sites}
        if len(originals) != len(self.script.sites) or originals.keys() != {self._key(one.place) for one in self.sites}:
            raise ConvertError("the places that it changes and restores are not the same")
        patches = [self._patch(site, originals[self._key(site.place)]) for site in self.sites]
        modules = {(site.place.module or "").lower() for site in self.sites if site.place}
        if len(modules) != 1 or not (module := self.sites[0].place.module or "").lower().endswith(".exe"):
            raise ConvertError("it changes something other than the program itself")
        name = _clean(self.entry.name) or f"Entry {self.entry.id}"
        header = ["format = 1", f"name = {name}", f"source = {_clean(self.source)}, entry {_clean(self.entry.id)}", ""]
        text = "\n".join([*header, "[process]", f"status = {module}", "", "\n\n".join(patches)]) + "\n"
        return Conversion(text, self.listing, self.notes)

    @staticmethod
    def _key(place: Place | None) -> tuple[str, str, int]:
        assert place
        return (place.module or "").lower(), place.pattern or "", place.offset

    def _read(self) -> None:
        """Sort the lines by where they are written"""
        block: _Block | None = None
        for line in self.script.enable:
            for command in ("alloc", "globalalloc"):
                if arguments := call_arguments(line, command):
                    if arguments[0].lower() in self.memory:
                        raise ConvertError(f"it has {arguments[0]} twice")
                    self.memory[arguments[0].lower()] = _Block(None)
        anonymous = 0
        for line in self.script.enable:
            if call_arguments(line, IGNORED) or call_arguments(line, "(?:global)?alloc"):
                continue
            if match := re.fullmatch(r"([^:]+?)\s*:", line):
                name = match[1]
                if name.lower() in self.memory:
                    block = self.memory[name.lower()]
                    if block.items:
                        raise ConvertError(f"it writes to {name} twice")
                    continue
                place = parse_address(name, self.script.patterns)
                if place and (place.module or place.pattern):
                    block = _Block(place)
                    self.sites.append(block)
                    continue
                if block is None or not re.fullmatch(r"@@|[A-Za-z_.][\w.]*", name):
                    raise ConvertError(f"it writes to {name}, which is not supported")
                if name == "@@":
                    anonymous += 1
                    name = f"@{anonymous}"
                if name.lower() in self.labels:
                    raise ConvertError(f"it has {name} twice")
                self.labels[name.lower()] = name.lower()
                block.items.append(("label", name.lower()))
            elif block is None:
                raise ConvertError(f"{line!r} is not supported")
            else:
                line = re.sub(r"@f\b", f"@{anonymous + 1}", line, flags=re.IGNORECASE)
                line = re.sub(r"@b\b", f"@{anonymous}", line, flags=re.IGNORECASE)
                block.items.append(("line", line))
        for part in [*self.memory.values(), *self.sites]:
            for kind, line in part.items:
                missing = re.search(r"@\d+\b", line) if kind == "line" else None
                if missing and missing[0] not in self.labels:
                    raise ConvertError("it jumps to an @@ that doesn't exist, so the script itself is wrong")
        if not self.sites:
            raise ConvertError("it doesn't change any code")
        if len(self.sites) > 1 and any(block.items for block in self.memory.values()):
            raise ConvertError("it changes several places that share new code")

    def _patch(self, site: _Block, original: str) -> str:
        assert site.place
        length = len(original) // 2
        jump = self._hook_target(site)
        if jump is None:
            code = self._assemble(site.items, {})
            if len(code) > length:
                raise ConvertError("it writes more than it restores")
            original, change = original[: len(code) * 2], ("patch", code)
        else:
            target, back, size = jump
            if size != length:
                raise ConvertError(f"it replaces {size} bytes, but restores {length}")
            change = "hook", self._hook(target, back)
        lines = [f"[patch {_clean(self.entry.name) or self.entry.id}]"]
        if site.place.pattern:
            lines += [f"pattern = {site.place.pattern}", f"offset = {site.place.offset}"]
        else:
            lines += ["section = loaded", f"address = {site.place.offset:#x}"]
        return "\n".join([*lines, f"expect = {_hex(bytes.fromhex(original))}", f"{change[0]} = {_hex(change[1])}"])

    def _hook_target(self, site: _Block) -> tuple[str, str | None, int] | None:
        """If a site only jumps to new code: where to, the label after it, and how many bytes that replaces"""
        lines = [text for kind, text in site.items if kind == "line"]
        match = re.fullmatch(r"jmp (?:(?:near|far|long) )?(\S+)", lines[0], re.IGNORECASE) if lines else None
        inside = {text for block in self.memory.values() for kind, text in block.items if kind == "label"}
        target = match[1].lower() if match else ""
        if target not in self.memory and target not in inside:
            return None
        size = 5
        for line in lines[1:]:
            if not re.fullmatch(r"nop(?: \S+)?", line, re.IGNORECASE):
                raise ConvertError("it has code after the jump")
            size += len(self._instruction(line).code)
        labels = [text for kind, text in site.items if kind == "label"]
        if len(labels) > 1 or (labels and site.items[-1] != ("label", labels[0])):
            raise ConvertError("it returns to the middle of what it replaces")
        return target, labels[0] if labels else None, size

    def _hook(self, target: str, back: str | None) -> bytes:
        """The memory of the script as one piece. The part that the jump leads to is last."""
        start = next(name for name, block in self.memory.items() if name == target or ("label", target) in block.items)
        parts = [(name, block.items) for name, block in self.memory.items() if name != start and block.items]
        items: list[tuple[str, str]] = []
        if parts or start != target:
            items.append(("line", f"jmp {target}"))
        for name, content in [*parts, (start, self.memory[start].items)]:
            if any(kind == "line" and _directive(text) for kind, text in content):
                items.append(("align", ""))
            items += [("label", name), *content]
        for name, block in self.memory.items():
            if not block.items and name not in {start}:
                raise ConvertError(f"it doesn't say what is in {name}")
        ends = {back: END} if back else {}
        for name in self.script.symbols:
            if name.lower() in self.memory and name.lower() != start:
                self.notes.append(f"Other entries of the table that use {name} don't work with this")
        return self._assemble(items, ends)

    def _instruction(self, line: str) -> Instruction:
        try:
            return self.assembler.instruction(line)
        except AssembleError as error:
            raise ConvertError(str(error)) from None

    def _assemble(self, items: list[tuple[str, str]], ends: dict[str, str]) -> bytes:
        """The size of everything is known before the addresses are, because all jumps are long ones"""
        pieces: list[tuple[int, str, Instruction]] = []
        addresses: dict[str, int] = {}
        address = 0
        for kind, text in items:
            if kind == "label":
                addresses[text] = address
                continue
            if kind == "align":
                piece = Instruction(b"\x90" * (-address % ALIGNMENT))
            elif directive := _directive(text):
                try:
                    piece = Instruction(data(directive, text[2:]))
                except AssembleError as error:
                    raise ConvertError(str(error)) from None
            else:
                piece = self._instruction(text)
            pieces.append((address, text, piece))
            address += len(piece.code)
        self._check_data(items)

        def resolve(symbol: str) -> int:
            if symbol in ends:
                return address
            if symbol not in addresses:
                raise ConvertError(f"it uses {symbol}, which is somewhere else")
            return addresses[symbol]

        result = b""
        for start, text, piece in pieces:
            code = piece.at(start, resolve)
            if text:
                self.listing.append(f"{start:04X}  {_hex(code[:16])}{' ...' if len(code) > 16 else ''}  {text}")
            result += code
        return result

    @staticmethod
    def _check_data(items: list[tuple[str, str]]) -> None:
        """Bytes between instructions could be code that only works at its old address"""
        kinds: set[bool] = set()
        for kind, text in [*items, ("label", "")]:
            if kind == "line":
                kinds.add(bool(_directive(text)))
            elif kind == "label":
                if len(kinds) > 1:
                    raise ConvertError("it has bytes between its instructions")
                kinds = set()


def _directive(line: str) -> str | None:
    match = re.match(r"(d[bwdq])\s", line, re.IGNORECASE)
    return match[1].lower() if match else None


def _hex(code: bytes) -> str:
    return code.hex(" ").upper()


def _clean(text: str) -> str:
    text = "".join(char if char.isprintable() else " " for char in text)
    return " ".join(re.sub(r"[\[\]]", " ", text).split()).removeprefix("<= ")[:100].strip()
