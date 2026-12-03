import struct
import unittest

from rfbuffer.buffs import BUFFS
from rfbuffer.effects import read_buff_observations
from rfbuffer.spellbook import INVENTORIES, read_spellbook
from test_source import Memory
from test_effects import fixture as effects_fixture, ACTOR, SLOTS


def fixture():
    memory = Memory()
    bindings = {}
    for i, (index, vtable, count) in enumerate(INVENTORIES):
        manager, rows, items = 0x10000 + i * 0x1000, 0x20000 + i * 0x1000, 0x30000 + i * 0x1000
        memory.put(0x23DB094 + index * 4, struct.pack("<I", manager))
        header = bytearray(20)
        struct.pack_into("<I", header, 0, vtable)
        struct.pack_into("<I", header, 12, rows)
        header[16] = count
        memory.put(manager, header)
        for row in range(count):
            address = items + row * 0x100
            memory.put(rows + row * 16, struct.pack("<IIB3xI", 0xA477D8, address, 20, 1))
            table = bytearray(80)
            for slot, buff in enumerate(b for b in BUFFS if (b.kind == 1) == (index == 3)):
                if row:
                    continue
                item, skill, definition = 0x40000 + buff.native_id * 0x1000, 0x60000 + buff.native_id * 0x1000, 0x80000 + buff.native_id * 0x1000
                struct.pack_into("<I", table, slot * 4, item)
                data = bytearray(0x250)
                struct.pack_into("<I4xII", data, 0, 0xA45CBC, buff.native_id, buff.code)
                name = buff.name.encode("cp1251")
                data[16:16 + len(name)] = name
                struct.pack_into("<I", data, 0x248, skill)
                memory.put(item, data)
                data = bytearray(0x24)
                struct.pack_into("<III4xI", data, 0, 0xA425EC, buff.native_id, buff.code, definition)
                data[0x18] = buff.kind
                data[0x20] = 1
                memory.put(skill, data)
                memory.put(definition + 0x50, name.ljust(32, b"\0"))
                memory.put(definition + 0x1CD, b"\0\1\0\0\0")
                memory.put(definition + 0x208, struct.pack("<f", 120 if buff.kind == 2 else 165))
                bindings[buff.id] = (address + slot * 4, item, skill, definition)
            memory.put(address, table)
    return memory, bindings


def change(memory, address, value):
    for start, data in memory.regions.items():
        if start <= address and address + len(value) <= start + len(data):
            data = bytearray(data)
            data[address - start:address - start + len(value)] = value
            memory.put(start, data)
            return
    raise AssertionError("Missing fixture region")


class SpellbookTests(unittest.TestCase):
    def test_reads_all_seven_without_hotbar_or_ui_memory(self):
        memory, _ = fixture()
        found = read_spellbook(memory)
        self.assertEqual(set(found), {b.id for b in BUFFS})
        self.assertEqual(found["speed"].range_hint, 165)
        self.assertEqual(found["force_source"].range_hint, 165)
        self.assertEqual(found["force_source"].level, 1)
        self.assertEqual(found["dark_shield"].range_hint, 120)
        self.assertEqual(found["dark_shield"].level, 1)

    def test_missing_and_unlearned_are_distinct_and_not_castable(self):
        memory, bindings = fixture()
        change(memory, bindings["vision"][0], bytes(4))
        change(memory, bindings["accuracy"][2] + 0x20, b"\0\0")
        found = read_spellbook(memory)
        self.assertNotIn("vision", found)
        self.assertEqual(found["accuracy"].level, 0)
        self.assertEqual(found["power"].level, 1)

    def test_duplicate_identity_and_wrong_definition_fail_closed(self):
        for corrupt in ("duplicate", "name", "identity", "vtable", "level", "target_flags", "range"):
            memory, bindings = fixture()
            address, item, skill, definition = bindings["speed"]
            if corrupt == "duplicate":
                change(memory, address + 18 * 4, struct.pack("<I", item))
            elif corrupt == "name":
                memory.put(definition + 0x50, b"wrong".ljust(32, b"\0"))
            elif corrupt == "identity":
                change(memory, skill + 4, struct.pack("<I", 999))
            elif corrupt == "vtable":
                change(memory, 0x10000, bytes(4))
            elif corrupt == "level":
                change(memory, skill + 0x20, b"\xff")
            elif corrupt == "target_flags":
                memory.put(definition + 0x1CD, b"\1\0\0\0\0")
            else:
                memory.put(definition + 0x208, struct.pack("<f", float("nan")))
            with self.subTest(corrupt=corrupt), self.assertRaises(ValueError):
                read_spellbook(memory)

    def test_rebinding_during_read_is_a_known_torn_snapshot(self):
        memory, bindings = fixture()
        original = memory.read
        count = 0
        def read(address, size):
            nonlocal count
            if address == bindings["speed"][0]:
                count += 1
                if count > 1:
                    return bytes(4)
            return original(address, size)
        memory.read = read
        with self.assertRaisesRegex(ValueError, "Spellbook changed during read"):
            read_spellbook(memory)

    def test_effects_use_exact_code_type_and_name_including_profession(self):
        for buff in BUFFS:
            memory = effects_fixture(code=buff.code, name=buff.name)
            change(memory, SLOTS + 0x18, bytes([buff.kind]))
            found = read_buff_observations(memory, ACTOR)
            with self.subTest(buff=buff.id):
                self.assertEqual(found[buff.id], (True, (100,)))
                self.assertEqual(sum(present for present, _ in found.values()), 1)
            change(memory, SLOTS + 0x18, b"\x03")
            self.assertFalse(any(present for present, _ in read_buff_observations(memory, ACTOR).values()))

