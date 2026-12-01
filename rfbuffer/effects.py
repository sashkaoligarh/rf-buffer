"""Read the beneficial effects currently known to the verified client.

False means Speed is not observed, not proof of its absence on the server.
Records beyond the active count retain old skill data and must be ignored.
"""

import struct
from .buffs import BY_ID, BY_CODE

APPLIED_OFFSET = 0x384
SLOT_SIZE = 0x5C
CAPACITY = 8
SPEED_CODE = 0xF0000005


def read_speed_buff(reader, actor):
    return read_buff_observations(reader, actor, revision=False, buff_ids=("speed",))["speed"][0]


def read_speed_observation(reader, actor):
    """Partial foreign view plus application stamps, never a duration estimate."""
    return read_buff_observations(reader, actor, buff_ids=("speed",))["speed"]


def read_buff_observations(reader, actor, *, revision=True, buff_ids=None):
    selected = tuple(BY_ID) if buff_ids is None else tuple(buff_ids)
    observed = {}

    def read(address, size):
        data = reader.read(address, size)
        observed[address, size] = data
        return data

    def word(address):
        return struct.unpack("<I", read(address, 4))[0]

    header = read(actor + APPLIED_OFFSET, 0x20)
    slots = struct.unpack_from("<I", header, 4)[0]
    count, capacity = header[0x19], header[0x1E]
    if (capacity != CAPACITY or count > capacity
            or not 0x10000 <= slots <= 0xFFFFFFFF - CAPACITY * SLOT_SIZE
            or slots % 4 or word(slots - 4) != capacity
            or word(actor + APPLIED_OFFSET + 0x28) != actor + 0x54C):
        raise ValueError("Unverified applied-effect layout")
    present = {key: False for key in selected}
    stamps = {key: [] for key in selected}
    for index in range(count):
        record = read(slots + index * SLOT_SIZE, 0x1C)
        vtable, item_index, code = struct.unpack_from("<III", record)
        if vtable != 0xA425EC or item_index == 0xFFFFFFFF:
            raise ValueError("Invalid active effect record")
        buff = BY_CODE.get((code, record[0x18]))
        if buff is None or buff.id not in present:
            continue
        definition = struct.unpack_from("<I", record, 0x10)[0]
        if not 0x10000 <= definition <= 0xFFFFFF80 or definition % 4:
            raise ValueError("Invalid active buff definition")
        name = read(definition + 0x50, 32)
        if b"\0" not in name or name.split(b"\0", 1)[0] != buff.name.encode("cp1251"):
            raise ValueError("Active buff definition mismatch")
        present[buff.id] = True
        if revision:
            applied = struct.unpack_from("<I", header, 0x0C)[0]
            if not 0x10000 <= applied <= 0xFFFFFFFF - CAPACITY * 4 or applied % 4:
                raise ValueError("Invalid effect application-stamp array")
            stamps[buff.id].append(word(applied + index * 4))
    for (address, size), expected in observed.items():
        if reader.read(address, size) != expected:
            raise ValueError("Applied effects changed during read")
    return {key: (present[key], tuple(stamps[key])) for key in selected}
