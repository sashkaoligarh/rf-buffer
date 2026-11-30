import struct
import unittest

from rfbuffer.source import HOTBAR_MANAGER_POINTER, HOTBAR_POINTER, read_hotbar_slot
from test_source import Memory


MANAGER, ROWS, ITEMS, ITEM, SKILL, DEFINITION = (
    0x10000, 0x20000, 0x30000, 0x40000, 0x50000, 0x60000
)
UI = MANAGER + 0x14
UI_ID = UI + 0x330 + 4 * 0x444 + 0x5C


def fixture(name="Ускорение", selected_row=1, radius=165, row=1, slot=5):
    memory = Memory()

    def word(address, value):
        memory.put(address, struct.pack("<I", value))

    word(HOTBAR_POINTER, UI)
    word(HOTBAR_MANAGER_POINTER, MANAGER)
    word(UI, 0xA5A674)
    word(MANAGER, 0xA4795C)
    memory.put(UI + 0xE448, bytes([selected_row - 1]))
    memory.put(MANAGER + 0x10, b"\x05")
    word(MANAGER + 0xC, ROWS)
    memory.put(ROWS + (row - 1) * 16, struct.pack("<IIB3xI", 0xA477D8, ITEMS, 10, 1))
    word(ITEMS + (slot - 1) * 4, ITEM)
    word(UI + 0x330 + (row - 1) * 0x2CC8 + (slot - 1) * 0x444 + 0x5C, 0x8005)
    header = bytearray(0x30)
    struct.pack_into("<I4xII", header, 0, 0xA45CBC, 33, 0xF0000005)
    header[16:16 + len(name.encode("cp1251"))] = name.encode("cp1251")
    memory.put(ITEM, header)
    word(ITEM + 0x248, SKILL)
    skill = bytearray(0x24)
    struct.pack_into("<III4xI", skill, 0, 0xA425EC, 33, 0xF0000005, DEFINITION)
    skill[0x18] = 1
    memory.put(SKILL, skill)
    memory.put(DEFINITION + 0x50, name.encode("cp1251").ljust(32, b"\0"))
    memory.put(DEFINITION + 0x208, struct.pack("<f", radius))
    return memory


class HotbarTests(unittest.TestCase):
    def test_all_fifty_bindings_address_both_views_consistently(self):
        for row in range(1, 6):
            for slot in range(1, 11):
                with self.subTest(row=row, slot=slot):
                    memory = fixture(row=row, slot=slot, selected_row=row)
                    found = read_hotbar_slot(memory, row, slot)
                    self.assertEqual((found.row, found.slot, found.selected_row), (row, slot, row))
                    self.assertTrue(found.is_speed)
                    self.assertEqual(found.range_hint, 165)

    def test_invalid_binding_is_rejected_before_reading_memory(self):
        from unittest.mock import Mock
        reader = Mock()
        for row, slot in ((0, 5), (6, 1), (1, 0), (1, 11), (True, 5), (1, 2.5)):
            with self.subTest(row=row, slot=slot), self.assertRaises(ValueError):
                read_hotbar_slot(reader, row, slot)
        reader.read.assert_not_called()

    def test_nondefault_binding_rejects_rebind_during_read(self):
        memory = fixture(row=5, slot=10, selected_row=5)
        original = memory.read
        reads = 0
        def read(address, size):
            nonlocal reads
            if address == ITEMS + 9 * 4:
                reads += 1
                if reads == 2:
                    return bytes(4)
            return original(address, size)
        memory.read = read
        with self.assertRaisesRegex(ValueError, "changed"):
            read_hotbar_slot(memory, 5, 10)

    def test_configured_slot_independent_of_last_used_ability(self):
        result = read_hotbar_slot(fixture())
        self.assertEqual((result.name, result.range_hint, result.state), ("Ускорение", 165, "speed"))
        self.assertTrue(result.is_speed)

    def test_selected_row_does_not_change_which_binding_is_checked(self):
        result = read_hotbar_slot(fixture(selected_row=2))
        self.assertEqual(result.selected_row, 2)
        self.assertTrue(result.is_speed)

    def test_different_ability_and_empty_slot_have_no_speed_radius(self):
        other = read_hotbar_slot(fixture(name="Источник Силы"))
        self.assertFalse(other.is_speed)
        self.assertIsNone(other.range_hint)
        memory = fixture()
        memory.put(ITEMS + 16, bytes(4))
        memory.put(UI_ID, b"\xff" * 4)
        empty = read_hotbar_slot(memory)
        self.assertEqual(empty.state, "empty")
        self.assertIsNone(empty.range_hint)

    def test_mismatching_views_bad_layout_and_invalid_range_fail_closed(self):
        for address, value in (
            (UI_ID, struct.pack("<I", 0x8002)),
            (ITEMS + 16, bytes(4)),
            (UI, bytes(4)),
            (MANAGER + 0x10, b"\x06"),
            (UI + 0xE448, b"\xff"),
            (DEFINITION + 0x50, b"different".ljust(32, b"\0")),
            (DEFINITION + 0x208, struct.pack("<f", float("nan"))),
            (DEFINITION + 0x208, struct.pack("<f", -1)),
        ):
            with self.subTest(address=address, value=value):
                memory = fixture()
                memory.put(address, value)
                with self.assertRaises(ValueError):
                    read_hotbar_slot(memory)

    def test_rebinding_during_read_rejected(self):
        memory = fixture()
        original = memory.read
        count = 0

        def read(address, size):
            nonlocal count
            if address == ITEMS + 16:
                count += 1
                if count == 2:
                    return bytes(4)
            return original(address, size)

        memory.read = read
        with self.assertRaisesRegex(ValueError, "changed"):
            read_hotbar_slot(memory)

    def test_non_skill_item_is_not_dereferenced_as_skill(self):
        memory = fixture()
        header = bytearray(memory.regions[ITEM])
        struct.pack_into("<I", header, 0, 0xA40000)
        memory.put(ITEM, header)
        del memory.regions[ITEM + 0x248]
        result = read_hotbar_slot(memory)
        self.assertEqual(result.state, "unsupported_item_type")
        self.assertFalse(result.is_speed)


if __name__ == "__main__":
    unittest.main()
