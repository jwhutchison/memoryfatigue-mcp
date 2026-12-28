"""Assembles the instructions of Cheat Engine scripts to bytes that work at any address.

Keystone does the encoding, but it silently cuts off numbers that don't fit, and has its own idea of some instructions.
So everything is understood here first, and written again in one clear way. What isn't known is an error, never a guess.
"""

import re
import struct
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import keystone


class AssembleError(Exception):
    pass


REGISTERS: dict[str, int] = {}
for _index, _names in enumerate(("rax eax ax al", "rcx ecx cx cl", "rdx edx dx dl", "rbx ebx bx bl", "rsp esp sp spl",
                                 "rbp ebp bp bpl", "rsi esi si sil", "rdi edi di dil")):  # fmt: skip
    REGISTERS |= dict(zip(_names.split(), (64, 32, 16, 8), strict=True))
for _index in range(8, 16):
    REGISTERS |= {f"r{_index}": 64, f"r{_index}d": 32, f"r{_index}w": 16, f"r{_index}b": 8}
REGISTERS |= dict.fromkeys(("ah", "bh", "ch", "dh"), 8) | {f"xmm{_index}": 128 for _index in range(16)}

SIZES = {"byte": 8, "word": 16, "dword": 32, "qword": 64, "xmmword": 128}
SHIFTS = {"shl", "sal", "shr", "sar", "rol", "ror"}
# Without a size, Cheat Engine uses 4 bytes for these
INTEGER = SHIFTS | {"mov", "add", "sub", "and", "or", "xor", "cmp", "test", "inc", "dec", "neg", "not", "imul", "mul",
                    "idiv", "div", "adc", "sbb"}  # fmt: skip
STACK = {"push", "pop"}
CONDITIONS = "o no b nae c ae nb nc e z ne nz be na a nbe s ns p pe np po l nge ge nl le ng g nle".split()
_NUMBERS = (0, 1, 2, 2, 2, 3, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 9, 10, 10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15)
CODES = dict(zip(CONDITIONS, _NUMBERS, strict=True))
CONDITIONAL = {f"cmov{one}" for one in CONDITIONS} | {f"set{one}" for one in CONDITIONS}
FLOATS = {
    operation + kind
    for operation in ("add", "sub", "mul", "div", "min", "max", "sqrt")
    for kind in ("ss", "sd", "ps", "pd")
} | {
    "movss", "movsd", "movaps", "movups", "movapd", "movupd", "movdqa", "movdqu", "movd", "movq", "xorps", "andps",
    "orps", "andnps", "pxor", "comiss", "ucomiss", "comisd", "ucomisd", "cvttss2si", "cvtss2si", "cvtsi2ss",
    "cvttsd2si", "cvtsd2si", "cvtsi2sd", "cvtss2sd", "cvtsd2ss", "cvtdq2ps", "cvttps2dq", "unpcklps",
}  # fmt: skip
PLAIN = {"ret": "c3", "nop": "90", "int3": "cc", "int 3": "cc", "cdq": "99", "cqo": "4899", "cdqe": "4898",
         "cwde": "98", "pushfq": "9c", "popfq": "9d", "pushf": "9c", "popf": "9d",
         "pushfd": "9c", "popfd": "9d"}  # fmt: skip
MNEMONICS = INTEGER | STACK | CONDITIONAL | FLOATS | {"lea", "movzx", "movsx", "movsxd", "xchg", "call", "jmp"}
UNCLEAR_SIZE = {"movzx", "movsx", "cvtsi2ss", "cvtsi2sd"}

DISPLACEMENT = 0x11223344  # replaced after the length is known


@dataclass(frozen=True)
class Reference:
    """4 bytes in an instruction that have to become the distance to a symbol"""

    position: int
    symbol: str
    offset: int


@dataclass(frozen=True)
class Instruction:
    code: bytes
    reference: Reference | None = None

    def at(self, address: int, resolve: Callable[[str], int]) -> bytes:
        if not self.reference:
            return self.code
        distance = resolve(self.reference.symbol) + self.reference.offset - (address + len(self.code))
        start = self.reference.position
        return self.code[:start] + struct.pack("<i", distance) + self.code[start + 4 :]


@dataclass
class _Operand:
    text: str
    kind: str  # register, memory, number or symbol
    size: int | None = None
    number: int = 0
    symbol: str | None = None
    offset: int = 0


def number(text: str) -> int | None:
    """Hex, or decimal with #, or a type like (float)3"""
    text = text.strip()
    if match := re.fullmatch(r"\((float|double|int)\)\s*([+-]?\d+(?:\.\d*)?)", text, re.IGNORECASE):
        kind = match[1].lower()
        if kind == "int":
            return int(match[2]) if match[2].lstrip("+-").isdecimal() else None
        try:
            return int.from_bytes(struct.pack("<f" if kind == "float" else "<d", float(match[2])), "little")
        except OverflowError:
            return None
    match = re.fullmatch(r"([+-]?)(?:#([+-]?\d+)|(?:0x|\$)?([0-9a-f]+))", text, re.IGNORECASE)
    if not match:
        return None
    value = int(match[2]) if match[2] else int(match[3], 16)
    return -value if match[1] == "-" else value


def data(directive: str, text: str) -> bytes:
    size = {"db": 1, "dw": 2, "dd": 4, "dq": 8}[directive]
    result = b""
    for token in re.findall(r"\(\w+\)\s*[^\s,]+|[^\s,]+", text):
        value = number(token)
        if value is None or not -(1 << size * 8 - 1) <= value < 1 << size * 8:
            raise AssembleError(f"{directive} {token} is not supported")
        if token.lower().startswith("(double)") != (size == 8) and token.lower().startswith(("(double)", "(float)")):
            raise AssembleError(f"{token} has another size than {directive}")
        result += (value % (1 << size * 8)).to_bytes(size, "little")
    if not result:
        raise AssembleError(f"{directive} without a value")
    return result


class Assembler:
    def __init__(self, symbols: Mapping[str, str]) -> None:
        """symbols are the names in the code itself, in lowercase, with how to call them"""
        self._symbols = symbols
        self._engine = keystone.Ks(keystone.KS_ARCH_X86, keystone.KS_MODE_64)

    def instruction(self, line: str) -> Instruction:
        try:
            return self._instruction(line)
        except AssembleError as error:
            raise AssembleError(f"{line!r}: {error}") from None

    def _instruction(self, line: str) -> Instruction:
        text = " ".join(line.lower().split())
        if text in PLAIN:
            return Instruction(bytes.fromhex(PLAIN[text]))
        mnemonic, _, rest = text.partition(" ")
        if mnemonic == "nop":
            count = number(rest)
            if count is None or not 1 <= count <= 64:
                raise AssembleError("this kind of nop is not supported")
            return Instruction(b"\x90" * count)
        jump = {"jmp": b"\xe9"} | {f"j{one}": bytes((0x0F, 0x80 + code)) for one, code in CODES.items()}
        if mnemonic in jump and "[" not in rest:
            target = re.sub(r"^(?:short|near|long|far) ", "", rest)
            if target in REGISTERS and mnemonic == "jmp":
                return self._encode("jmp", [self._operand(target)])
            symbol, offset = self._symbol(target)
            code = jump[mnemonic]
            return Instruction(code + bytes(4), Reference(len(code), symbol, offset))
        if mnemonic not in MNEMONICS or not rest:
            raise AssembleError("this instruction is not supported")
        return self._encode(mnemonic, [self._operand(one.strip()) for one in rest.split(",")])

    def _symbol(self, text: str) -> tuple[str, int]:
        match = re.fullmatch(r"([^\s+\-\[\]]+)\s*(?:([+-])\s*(\S+))?", text)
        name = self._symbols.get(match[1]) if match else None
        offset = number(match[3]) if match and match[3] else 0
        if not match or name is None:
            raise AssembleError(f"{text!r} is not in this code")
        if number(match[1]) is not None:
            raise AssembleError(f"{match[1]!r} is a name and a number")
        if offset is None or not 0 <= offset < 4096:
            raise AssembleError(f"{match[3]!r} is not supported")
        return name, -offset if match[2] == "-" else offset

    def _operand(self, text: str) -> _Operand:
        if text in REGISTERS:
            return _Operand(text, "register", REGISTERS[text])
        if match := re.fullmatch(r"(?:(byte|word|dword|qword|xmmword|dqword)(?: ptr)? ?)?\[(.+)\]", text):
            size = SIZES[match[1].replace("dqword", "xmmword")] if match[1] else None
            return self._memory(match[2], size)
        value = number(text)
        if value is not None:
            if text in self._symbols:
                raise AssembleError(f"{text!r} is a name and a number")
            return _Operand(text, "number", number=value)
        name, offset = self._symbol(text)
        return _Operand(text, "symbol", symbol=name, offset=offset)

    def _memory(self, text: str, size: int | None) -> _Operand:
        terms = re.findall(r"([+-]?)\s*([^\s+\-]+)\s*", text)
        if "".join(sign + term for sign, term in terms) != text.replace(" ", ""):
            raise AssembleError(f"[{text}] is not supported")
        registers, displacement, symbol = [], 0, None
        for sign, term in terms:
            scaled = re.fullmatch(r"(\w+)\*([1248])", term)
            register = scaled[1] if scaled else term
            if register in REGISTERS:
                if REGISTERS[register] != 64 or sign == "-" or (scaled and register == "rsp"):
                    raise AssembleError(f"[{text}] is not supported")
                registers.append(term)
            elif term in self._symbols and symbol is None and sign != "-":
                symbol, _ = self._symbol(term)
            else:
                value = number(term)
                if value is None:
                    raise AssembleError(f"{term!r} is not in this code")
                displacement += -value if sign == "-" else value
        if len(registers) > 2 or sum("*" in one for one in registers) > 1 or not -(1 << 31) <= displacement < 1 << 31:
            raise AssembleError(f"[{text}] is not supported")
        if symbol is not None:
            if registers or abs(displacement) >= 4096:
                raise AssembleError(f"[{text}] is not supported")
            return _Operand(f"[rip + {DISPLACEMENT}]", "memory", size, symbol=symbol, offset=displacement)
        if not registers:
            raise AssembleError(f"[{text}] is a fixed address")
        sign = "-" if displacement < 0 else "+"
        inside = " + ".join(registers) + (f" {sign} {abs(displacement)}" if displacement else "")
        return _Operand(f"[{inside}]", "memory", size)

    def _encode(self, mnemonic: str, operands: list[_Operand]) -> Instruction:
        memory = [one for one in operands if one.kind == "memory"]
        registers = [one for one in operands if one.kind == "register"]
        numbers = [one for one in operands if one.kind == "number"]
        symbols = [one for one in operands if one.kind == "symbol"]
        if len(memory) > 1 or len(numbers) > 1:
            raise AssembleError("this combination is not supported")

        if symbols:  # the address of something in the hook, which is only known when it runs
            if mnemonic != "mov" or len(operands) != 2 or operands[0].kind != "register" or operands[0].size != 64:
                raise AssembleError(f"{symbols[0].text!r} can't be used like this")
            address = _Operand(f"[rip + {DISPLACEMENT}]", "memory", symbol=symbols[0].symbol, offset=symbols[0].offset)
            return self._encode("lea", [operands[0], address])

        size = memory[0].size if memory else None
        if memory and size is None:
            if mnemonic in INTEGER and (not registers or (mnemonic in SHIFTS and operands[0].kind == "memory")):
                size = 32
            elif mnemonic in STACK | {"call", "jmp"}:
                size = 64
            elif mnemonic.startswith("set"):
                size = 8
            elif mnemonic in UNCLEAR_SIZE:
                raise AssembleError("the size of the memory is not clear")
            elif mnemonic == "movsxd":
                size = 32
        if numbers:
            self._check_number(mnemonic, operands, numbers[0], size)

        names = {bits: name for name, bits in SIZES.items()}
        texts = []
        for one in operands:
            if one.kind == "memory" and size is not None and mnemonic != "lea":
                texts.append(f"{names[size]} ptr {one.text}")
            else:
                texts.append(str(one.number) if one.kind == "number" else one.text)
        try:
            encoded, count = self._engine.asm(f"{mnemonic} {', '.join(texts)}", 0)
        except keystone.KsError as error:
            raise AssembleError(f"this is not a valid instruction ({error})") from None
        if not encoded or count != 1:
            raise AssembleError("this is not a valid instruction")
        code = bytes(encoded)
        reference = None
        if memory and memory[0].symbol:
            marker = struct.pack("<i", DISPLACEMENT)
            if code.count(marker) != 1:
                raise AssembleError("this combination is not supported")
            reference = Reference(code.index(marker), memory[0].symbol, memory[0].offset)
        return Instruction(code, reference)

    @staticmethod
    def _check_number(mnemonic: str, operands: list[_Operand], operand: _Operand, size: int | None) -> None:
        value = operand.number
        if operands[-1] is not operand or mnemonic not in INTEGER | {"push"}:
            raise AssembleError("a number can't be used like this")
        if mnemonic in SHIFTS:
            if not 0 <= value < 64:
                raise AssembleError(f"{operand.text!r} doesn't fit")
            return
        bits = 64 if mnemonic == "push" else size or operands[0].size or 0
        if not bits or bits > 64 or not -(1 << bits - 1) <= value < 1 << bits:
            raise AssembleError(f"{operand.text!r} doesn't fit")
        if value >= 1 << bits - 1:
            value -= 1 << bits
        # Only mov to a register can have 8 bytes, for all others the processor extends 4
        is_long = mnemonic == "mov" and operands[0].kind == "register"
        if bits == 64 and not is_long and not -(1 << 31) <= value < 1 << 31:
            raise AssembleError(f"{operand.text!r} doesn't fit")
        operand.number = value
