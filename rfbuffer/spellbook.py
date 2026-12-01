"""Resolve owned abilities without opening UI, rebinding a bar or writing memory."""

from dataclasses import dataclass
import math
import struct

from .buffs import BY_CODE

# Live getters/search paths use these exact inventories, row and item layouts.
SIGNATURES = {
    0x409EB0: "558bec51894dfc8b45fc8b40108be55dc3",
    0x456B90: "558bec51894dfc8b45fc83781000750433c0eb210fb64d0883f9057c0433c0eb148b4dfce8f732fbff0fb655080fbe8410cd0100008be55dc20400",
    0x456AC0: "558bec83ec08894df86a028b4df8e8dd3efbff85c07406b001eb35eb33837d0800740a8b45f88a4020eb25eb238b4df80fb651208b45f80fb6482103d18855ff0fb655ff83fa077e04c645ff078a45ff8be55dc20400",
    0x40B030: "558bec51894dfc8b45fc8b40048be55dc3",
    0x40A9B0: "558bec51894dfc8b45fc0fb648180fb6550833c03bca0f94c08be55dc20400",
    0x4912F0: "558bec51894dfc8b4508c60000eb0d8b4d088a1180c2018b450888108b4d080fb6118b45fc0fb648103bd17d338b5510528b45080fb608c1e1048b55fc034a0ce81befffff8b4d0c88018b550c0fb6023dff0000007407b801000000eb04ebaf33c08be55dc20c00",
    0x490250: "558bec83ec08894df88b45f883780c0075040cffeb51c745fc00000000eb098b4dfc83c101894dfc8b55f80fb642083945fc7d318b4df88b51048b45fc833c82007502ebda8b4d08518b55f88b42048b4dfc8b0c88e8a6d7fcff85c074058a45fceb04ebba0cff8be55dc20400",
}
INVENTORIES = ((3, 0xA46C7C, 6), (7, 0xA46E94, 7))


@dataclass(frozen=True)
class LearnedBuff:
    id: str
    item: int
    skill: int
    definition: int
    range_hint: float
    level: int = 1


def read_spellbook(reader):
    observed = {}

    def read(address, size):
        data = reader.read(address, size)
        observed[address, size] = data
        return data

    def word(address):
        return struct.unpack("<I", read(address, 4))[0]

    def pointer(value):
        if not 0x10000 <= value <= 0xFFFF0000 or value % 4:
            raise ValueError("Invalid spellbook pointer")
        return value

    found = {}
    for index, vtable, count in INVENTORIES:
        manager = pointer(word(0x23DB094 + index * 4))
        if word(manager) != vtable or read(manager + 16, 1)[0] != count:
            raise ValueError("Unverified spellbook inventory")
        rows = pointer(word(manager + 12))
        for row in range(count):
            row_header = read(rows + row * 16, 16)
            row_vtable, items, slots, initialized = struct.unpack("<IIB3xI", row_header)
            if row_vtable != 0xA477D8 or slots != 20 or initialized != 1:
                raise ValueError("Unverified spellbook row")
            pointer(items)
            for slot in range(slots):
                item = word(items + slot * 4)
                if not item:
                    continue
                pointer(item)
                header = read(item, 0x30)
                if struct.unpack_from("<I", header)[0] != 0xA45CBC:
                    raise ValueError("Unverified spellbook item")
                skill = pointer(word(item + 0x248))
                # Exclude mutable cooldown/application clocks from consistency reads.
                identity = read(skill, 12)
                kind = read(skill + 0x18, 1)[0]
                if struct.unpack_from("<I", identity)[0] != 0xA425EC or header[8:16] != identity[4:12]:
                    raise ValueError("Spellbook item and skill disagree")
                buff = BY_CODE.get((struct.unpack_from("<I", identity, 8)[0], kind))
                if buff is None:
                    continue
                if index != (3 if kind == 1 else 7) or buff.id in found:
                    raise ValueError("Ambiguous spellbook ability")
                definition = pointer(word(skill + 0x10))
                expected = buff.name.encode("cp1251")
                name = read(definition + 0x50, 32)
                if (b"\0" not in header[16:48] or header[16:48].split(b"\0", 1)[0] != expected
                        or b"\0" not in name or name.split(b"\0", 1)[0] != expected):
                    raise ValueError("Spellbook definition name mismatch")
                # 0x456B90 reads these target flags; 0x47B950 would redirect
                # flag 0 to the caster even when supplied a recipient pointer.
                if read(definition + 0x1CD, 5) != b"\0\1\0\0\0":
                    raise ValueError("Spellbook ability cannot target a recipient")
                radius = struct.unpack("<f", read(definition + 0x208, 4))[0]
                if not math.isfinite(radius) or not 0 < radius <= 1000:
                    raise ValueError("Invalid spellbook ability range")
                levels = read(skill + 0x20, 2)
                if levels[0] > 7:
                    raise ValueError("Invalid learned ability level")
                level = 1 if kind == 2 else min(7, (levels[0] + levels[1]) & 255)
                found[buff.id] = LearnedBuff(buff.id, item, skill, definition, radius, level)
    for (address, size), expected in observed.items():
        if reader.read(address, size) != expected:
            raise ValueError("Spellbook changed during read")
    return found
