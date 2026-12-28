"""Reads Cheat Engine tables (.CT). Nothing in a table is ever run.

Only the parts that are needed to find things are understood. For anything else there is a reason, not a guess.
"""

import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

MAX_SIZE = 64 * 1024 * 1024
MAX_LINE = 1000
COMMENT_START = re.compile(r"//|/\*|\{\$lua\}|\{", re.IGNORECASE)
LUA_END = re.compile(r"\{\$asm\}|^[ \t]*\[(?:enable|disable)\]", re.IGNORECASE | re.MULTILINE)
TYPES = {
    "byte": "uint8", "2 bytes": "int16", "4 bytes": "int32", "8 bytes": "int64", "float": "float", "double": "double",
}  # fmt: skip


class TableError(Exception):
    pass


@dataclass
class Place:
    """Where something is: in a file, at a pattern, or at an absolute address"""

    offset: int = 0
    module: str | None = None
    pattern: str | None = None


@dataclass
class Site:
    """A place that a script changes, and the bytes that it puts back"""

    place: Place
    original: str


@dataclass
class Script:
    text: str
    enable: list[str]
    disable: list[str]
    uses_lua: bool
    patterns: dict[str, Place] = field(default_factory=dict)
    sites: list[Site] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)
    """Names that other entries can use while the script is enabled"""
    problems: list[str] = field(default_factory=list)


@dataclass
class Value:
    type: str
    address: str
    place: Place | None = None
    follow: list[int] = field(default_factory=list)
    size: int | None = None
    problem: str | None = None
    needs: str | None = None
    """The symbol that a script has to define first"""


@dataclass
class Entry:
    id: str
    name: str
    groups: list[str]
    script: Script | None = None
    value: Value | None = None


@dataclass
class Table:
    entries: list[Entry]
    has_lua: bool

    def find(self, id: str) -> Entry:
        for entry in self.entries:
            if entry.id == id:
                return entry
        raise TableError(f"There is no entry with the ID {id!r}")

    def scripts_with(self, symbol: str) -> list[str]:
        return [one.id for one in self.entries if one.script and symbol.lower() in map(str.lower, one.script.symbols)]


def load(path: str) -> Table:
    file = Path(path).expanduser()
    if file.suffix.lower() != ".ct":  # so that this can't be used to read other files
        raise TableError("A cheat table has to be a .CT file")
    try:
        if not file.is_file():
            raise TableError(f"There is no file {path}")
        if file.stat().st_size > MAX_SIZE:
            raise TableError("The cheat table is too large")
        data = file.read_bytes()
    except OSError as error:
        raise TableError(f"Could not read {path}: {error.strerror}") from error
    return parse(data)


def parse(data: bytes) -> Table:
    # Tables never have one, and it could define things that grow without end
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise TableError("This isn't a normal cheat table")
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError) as error:
        raise TableError(f"This isn't a cheat table, or it is damaged or protected: {error}") from error
    if root.tag != "CheatTable":
        raise TableError("This isn't a cheat table")
    entries: list[Entry] = []
    # Not recursive, because the depth is up to the file
    stack = [(one, [], None) for one in reversed(root.findall("CheatEntries/CheatEntry"))]
    while stack:
        element, groups, parent = stack.pop()
        name = (element.findtext("Description") or "").strip().removeprefix('"').removesuffix('"').strip()
        entry = Entry(element.findtext("ID") or f"#{len(entries) + 1}", name, groups)
        text = element.findtext("AssemblerScript")
        if text and text.strip():
            entry.script = parse_script(text)
        elif (element.findtext("Address") or "").strip():
            entry.value = _parse_value(element, parent)
        entries.append(entry)
        children = element.findall("CheatEntries/CheatEntry")
        stack += [(one, [*groups, name], entry.value) for one in reversed(children)]
    return Table(entries, bool((root.findtext("LuaScript") or "").strip()))


def parse_number(text: str) -> int | None:
    """Numbers are hex, except with a #"""
    match = re.fullmatch(r"([+-]?)\s*(?:#(\d+)|(?:0x|\$)?([0-9A-Fa-f]+))", text.strip())
    if not match:
        return None
    number = int(match[2]) if match[2] else int(match[3], 16)
    return -number if match[1] == "-" else number


def parse_address(text: str, patterns: dict[str, Place] | None = None) -> Place | None:
    """An address like "game.exe"+66DA63, name+3 or 143B49D10. None if it needs something else."""
    # File names can have a dash in them
    match = re.fullmatch(r'\s*(?:"([^"]+)"|([^"]+?\.(?:exe|dll|bin)|[^"+\-]+))\s*([+-].*)?', text, re.IGNORECASE)
    if not match:
        return None
    offset = 0
    rest = (match[3] or "").strip()
    if rest and re.fullmatch(r"(?:[+-]\s*[#$\w]+\s*)+", rest) is None:
        return None
    for part in re.findall(r"[+-]\s*[#$\w]+", rest):
        number = parse_number(part)
        if number is None:
            return None
        offset += number
    name = (match[1] or match[2]).strip()
    for known, place in (patterns or {}).items():
        if known.lower() == name.lower():
            return Place(place.offset + offset, place.module, place.pattern)
    if re.search(r"\.(exe|dll|bin)$", name, re.IGNORECASE):
        return Place(offset, module=name)
    number = parse_number(name) if not match[1] else None
    return Place(number + offset) if number is not None else None


def parse_pattern(text: str) -> str | None:
    """Bytes with ?? for any byte. None if it can't be written like that."""
    result = []
    for token in text.split():
        parts = [token] if len(token) == 1 else re.findall("..", token)
        if len(token) > 1 and len(token) % 2:
            return None
        for part in parts:
            if re.fullmatch(r"[0-9A-Fa-f]{2}", part):
                result.append(part.upper())
            elif re.fullmatch(r"[?*]{1,2}", part):
                result.append("??")
            else:
                return None  # such as 4?, for half a byte
    return " ".join(result) if any(one != "??" for one in result) else None


def _parse_value(element: ElementTree.Element, parent: Value | None) -> Value:
    kind = (element.findtext("VariableType") or "").strip()[:100]
    address = (element.findtext("Address") or "").strip()[:MAX_LINE]
    value = Value(TYPES.get(kind.lower(), ""), address)
    if kind == "String":
        value.type = "utf16" if element.findtext("Unicode") == "1" else "utf8"
        value.size = parse_length(element.findtext("Length"))
    elif kind == "Array of byte":
        value.type = "bytes"
        value.size = parse_length(element.findtext("ByteLength"))
    elif not value.type:
        value.problem = f"the type {kind!r} is not supported"

    if address[0] in "+-":  # relative to the entry that it is in
        offset = parse_number(address)
        if parent is None or offset is None:
            value.problem = "it is relative to something that has no address"
            return value
        if parent.place is None:
            value.problem = parent.problem
            value.needs = parent.needs
            return value
        value.follow = list(parent.follow)
        value.place = Place(parent.place.offset, parent.place.module)
        if value.follow:
            value.follow[-1] += offset
        else:
            value.place.offset += offset
    else:
        value.place = parse_address(address)
        if value.place is None:
            value.problem = f"{address!r} only exists while a script of the table is enabled in Cheat Engine"
            value.needs = re.sub(r"\W.*", "", address.strip('[" '))
            return value

    # The last one comes first
    offsets = [parse_number(one.text or "") for one in reversed(element.findall("Offsets/Offset"))]
    if None in offsets:
        value.problem, value.place = "an offset is calculated", None
        return value
    value.follow += [offset for offset in offsets if offset is not None]
    if not value.place.module and not value.problem:
        value.problem = "it is an absolute address, which is usually only right on the computer of the author"
    if value.place.offset < 0 or any(offset < 0 for offset in value.follow):
        value.problem, value.place = "negative offsets are not supported", None
    return value


def parse_length(text: str | None) -> int | None:
    return int(text) if text and text.strip().isdecimal() and int(text) else None


def _clean_lines(text: str) -> tuple[list[str], bool]:
    """Lines without comments, and whether there was Lua.

    Goes through the text once, because a script could be made to be slow otherwise.
    """
    kept = []
    uses_lua = False
    position = 0
    for match in COMMENT_START.finditer(text):
        start = match.start()
        if start < position:
            continue  # inside of the last one
        kept.append(text[position:start])
        kind = match[0].lower()
        if kind == "//":
            end = text.find("\n", start)
        elif kind == "/*":
            end = text.find("*/", start)
            end += 2 if end >= 0 else 0
        elif kind == "{$lua}":
            uses_lua = True
            after = LUA_END.search(text, match.end())
            end = after.start() if after else -1
        else:  # {comment}, or a setting like {$asm}
            end = text.find("}", start)
            end += 1 if end >= 0 else 0
        kept.append(" " if kind != "{$lua}" else "\n")
        position = end if end >= 0 else len(text)
        if position == len(text):
            break
    kept.append(text[position:])
    lines = [" ".join(line.split()) for line in "".join(kept).splitlines()]
    lines = [line for line in lines if line]
    return lines, uses_lua or any(line.lower().startswith("luacall") for line in lines)


def call_arguments(line: str, name: str) -> list[str] | None:
    match = re.fullmatch(rf"{name}\s*\((.*)\)\s*", line, re.IGNORECASE)
    return [one.strip() for one in match[1].split(",")] if match else None


def parse_script(text: str) -> Script:
    lines, uses_lua = _clean_lines(text)
    script = Script(text, [], [], uses_lua)
    if any(len(line) > MAX_LINE for line in lines):
        lines = [line for line in lines if len(line) <= MAX_LINE]
        script.problems.append("it has a line that is too long")
    part: list[str] = script.enable  # what is before [ENABLE] is for both
    for line in lines:
        if line.lower() == "[enable]":
            part = script.enable
        elif line.lower() == "[disable]":
            part = script.disable
        else:
            part.append(line)
    if uses_lua:
        script.problems.append("it uses Lua")

    for line in script.enable:
        if arguments := call_arguments(line, "aobscanmodule"):
            pattern = parse_pattern(",".join(arguments[2:])) if len(arguments) > 2 else None
            if pattern is None:
                script.problems.append(f"the pattern of {arguments[0]} is not supported")
            else:
                script.patterns[arguments[0]] = Place(module=arguments[1].strip('"'), pattern=pattern)
        elif arguments := call_arguments(line, r"aobscan(?:region|ex)?"):
            script.problems.append(f"{arguments[0]} is searched outside of the files of the program")
        elif arguments := call_arguments(line, "(?:registersymbol|globalalloc)"):
            script.symbols.append(arguments[0])

    for label, data in _labels(script.disable):
        original = _bytes(data)
        if original is None:
            continue
        place = parse_address(label, script.patterns)
        if place is None:
            script.problems.append(f"it restores {label}, which is not a pattern or a place in a file")
        elif original:
            script.sites.append(Site(place, original))
    if not script.sites:
        script.problems.append("it doesn't say what the original bytes are")
    return script


def _labels(lines: list[str]) -> Iterator[tuple[str, list[str]]]:
    label, data = None, []
    for line in lines:
        if match := re.fullmatch(r"(.+?)\s*:", line):
            if label:
                yield label, data
            label, data = match[1], []
        else:
            data.append(line)
    if label:
        yield label, data


def _bytes(lines: list[str]) -> str | None:
    """The bytes of the db lines that come first. None if there is something that isn't bytes."""
    result = ""
    for line in lines:
        match = re.fullmatch(r"db\s+(.*)", line, re.IGNORECASE)
        if not match:
            break
        for token in re.split(r"[\s,]+", match[1].strip()):
            if not re.fullmatch(r"[0-9A-Fa-f]{1,2}", token):
                return None
            result += token.zfill(2).upper()
    return result
