import struct
import unittest

from rfbuffer.effects import read_speed_buff, APPLIED_OFFSET, SLOT_SIZE, SPEED_CODE
from test_source import Memory

ACTOR, SLOTS, DEFINITION = 0x20000, 0x30004, 0x40000


def fixture(*, count=1, code=SPEED_CODE, name="Ускорение"):
    memory = Memory()
    header = bytearray(0x2C)
    struct.pack_into("<I", header, 4, SLOTS)
    header[0x19], header[0x1E] = count, 8
    struct.pack_into("<I", header, 0x28, ACTOR + 0x54C)
    memory.put(ACTOR + APPLIED_OFFSET, header)
    memory.put(SLOTS - 4, struct.pack("<I", 8))
    records = bytearray(SLOT_SIZE * 8)
    for index in range(8):
        struct.pack_into("<III", records, index * SLOT_SIZE, 0xA425EC, code, code)
        struct.pack_into("<I", records, index * SLOT_SIZE + 16, DEFINITION)
        records[index * SLOT_SIZE + 0x18] = 1
    memory.put(SLOTS, records)
    memory.put(DEFINITION + 0x50, name.encode("cp1251").ljust(32, b"\0"))
    return memory


class EffectTests(unittest.TestCase):
    def test_active_speed_found(self):
        self.assertTrue(read_speed_buff(fixture(), ACTOR))

    def test_stale_records_outside_active_count_ignored(self):
        self.assertFalse(read_speed_buff(fixture(count=0), ACTOR))
        self.assertFalse(read_speed_buff(fixture(code=0xF0000006, name="Другой бафф"), ACTOR))

    def test_invalid_layout_or_active_record_refused(self):
        for address, replacement in (
            (ACTOR + APPLIED_OFFSET + 0x19, b"\x09"),
            (ACTOR + APPLIED_OFFSET + 0x1E, b"\x40"),
            (ACTOR + APPLIED_OFFSET + 0x28, b"\0" * 4),
            (SLOTS - 4, b"\0" * 4),
            (SLOTS, b"\0" * 4),
            (SLOTS + 4, b"\xff" * 4),
        ):
            memory = fixture()
            for start, data in memory.regions.items():
                if start <= address and address + len(replacement) <= start + len(data):
                    value = bytearray(data)
                    value[address - start:address - start + len(replacement)] = replacement
                    memory.put(start, value)
                    break
            with self.subTest(address=address), self.assertRaises(ValueError):
                read_speed_buff(memory, ACTOR)

    def test_speed_code_with_wrong_definition_refused(self):
        with self.assertRaises(ValueError):
            read_speed_buff(fixture(name="Другой бафф"), ACTOR)

    def test_changed_effects_refused(self):
        memory = fixture()
        original = memory.read
        reads = 0

        def read(address, size):
            nonlocal reads
            data = original(address, size)
            if address == ACTOR + APPLIED_OFFSET:
                reads += 1
                if reads == 2:
                    data = data[:0x19] + b"\0" + data[0x1A:]
            return data

        memory.read = read
        with self.assertRaisesRegex(ValueError, "changed"):
            read_speed_buff(memory, ACTOR)


if __name__ == "__main__":
    unittest.main()
