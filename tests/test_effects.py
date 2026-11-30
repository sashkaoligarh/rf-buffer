import struct
import unittest

from rfbuffer.effects import read_speed_buff, read_speed_observation, APPLIED_OFFSET, SLOT_SIZE, SPEED_CODE
from test_source import Memory

ACTOR, SLOTS, DEFINITION = 0x20000, 0x30004, 0x40000


def fixture(*, count=1, code=SPEED_CODE, name="Ускорение"):
    memory = Memory()
    header = bytearray(0x2C)
    struct.pack_into("<I", header, 4, SLOTS)
    struct.pack_into("<I", header, 0x0C, 0x50000)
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
    memory.put(0x50000, struct.pack("<8I", *range(100,108)))
    return memory


class EffectTests(unittest.TestCase):
    def test_application_stamp_distinguishes_refresh_without_guessed_expiry(self):
        memory = fixture()
        self.assertEqual(read_speed_observation(memory, ACTOR), (True, (100,)))
        memory.put(0x50000, struct.pack("<8I", *range(101,109)))
        self.assertEqual(read_speed_observation(memory, ACTOR), (True, (101,)))
        self.assertEqual(read_speed_observation(fixture(count=0), ACTOR), (False, ()))

    def test_application_stamp_changes_during_read_are_refused(self):
        memory = fixture()
        original = memory.read
        calls = 0
        def read(address, size):
            nonlocal calls
            data = original(address,size)
            if address == 0x50000:
                calls += 1
                if calls > 1:
                    return struct.pack("<I", 101)
            return data
        memory.read = read
        with self.assertRaisesRegex(ValueError,"changed"):
            read_speed_observation(memory,ACTOR)

    def test_unreadable_application_stamp_does_not_become_a_negative_effect(self):
        memory = fixture()
        del memory.regions[0x50000]
        with self.assertRaises(OSError):
            read_speed_observation(memory, ACTOR)
        self.assertTrue(read_speed_buff(memory, ACTOR))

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
