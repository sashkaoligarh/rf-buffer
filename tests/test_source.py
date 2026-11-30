import struct
import unittest
from dataclasses import replace

from rfbuffer.policy import Message, Player
from rfbuffer.source import (
    Observation,
    Snapshot,
    SpeechCursor,
    read_player,
    read_speed_hint,
)


class Memory:
    def __init__(self):
        self.regions = {}

    def put(self, address, data):
        self.regions[address] = bytes(data)

    def read(self, address, size):
        for start, data in self.regions.items():
            if start <= address and address + size <= start + len(data):
                return data[address - start : address - start + size]
        raise OSError("unreadable")


def fixture(channel=0, body="ВВ плиз", guild="Espadaa", tick=100):
    address = 0x20000
    data = bytearray(0x4100)
    struct.pack_into("<I", data, 0, 0xA41FD4)
    struct.pack_into("<I", data, 8, 55)
    data[16:23] = b"Guildie"
    struct.pack_into("<3f", data, 0x50, 1, 2, 3)
    struct.pack_into("<I", data, 0x6BC, address)
    data[0x6C4 : 0x6C4 + len(body.encode("cp1251"))] = body.encode("cp1251")
    struct.pack_into("<I", data, 0x7C4, tick)
    data[0x7C8] = channel
    data[0x3FD4 : 0x3FD4 + len(guild.encode("cp1251"))] = guild.encode("cp1251")
    memory = Memory()
    memory.put(address, data)
    return memory, address


class SourceTests(unittest.TestCase):
    def test_remote_author_guild_channel_and_body(self):
        memory, actor = fixture(channel=7)
        result = read_player(memory, actor)
        self.assertEqual(
            result.player, Player(actor, 55, "Guildie", "Espadaa", (1, 2, 3))
        )
        self.assertEqual(result.message.author, "Guildie")
        self.assertEqual(result.message.channel, "whisper_in")
        self.assertEqual(result.message.body, "ВВ плиз")

    def test_outgoing_and_other_channels_are_rejected(self):
        for channel in (1, 3, 4, 8, 10, 12, 17, 255):
            memory, actor = fixture(channel=channel)
            self.assertIsNone(read_player(memory, actor).message)

    def test_author_cannot_be_spoofed_by_body(self):
        memory, actor = fixture(body="[Мистик]Fake : SPEED", guild="Energy")
        result = read_player(memory, actor)
        self.assertEqual(result.message.author, "Guildie")
        self.assertEqual(result.player.guild, "Energy")

    def test_wrapped_body_and_zero_tick_remain_valid(self):
        memory, actor = fixture(body="можно\r\nSPEED пожалуйста", tick=0)
        message = read_player(memory, actor).message
        self.assertEqual(message.body, "можно\r\nSPEED пожалуйста")
        self.assertEqual(message.key[2], 0)

    def test_wrong_owner_vtable_unterminated_string_nonfinite_position(self):
        for offset, value in [
            (0x6BC, b"\x01\0\0\0"),
            (0, b"\0" * 4),
            (16, b"a" * 32),
            (0x3FD4, b"a" * 32),
            (0x50, struct.pack("<f", float("nan"))),
        ]:
            memory, actor = fixture()
            data = bytearray(memory.regions[actor])
            data[offset : offset + len(value)] = value
            memory.put(actor, data)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                read_player(memory, actor)

    def test_changed_message_discards_observation(self):
        memory, actor = fixture()
        original = memory.read
        count = 0

        def read(address, size):
            nonlocal count
            result = original(address, size)
            if address == actor + 0x6BC:
                count += 1
                if count == 2:
                    result = result[:8] + b"x" + result[9:]
            return result

        memory.read = read
        with self.assertRaises(ValueError):
            read_player(memory, actor)

    def test_hint_does_not_accept_other_abilities(self):
        memory = Memory()
        skill = bytearray(0x24)
        struct.pack_into("<I", skill, 16, 0x30000)
        memory.put(0x20000 + 0x328, skill)
        definition = bytearray(0x20C)
        name = "Другой бафф".encode("cp1251")
        definition[0x50 : 0x50 + len(name)] = name
        struct.pack_into("<f", definition, 0x208, 165)
        memory.put(0x30000, definition)
        self.assertEqual(read_speed_hint(memory, 0x20000), ("Другой бафф", None))


class CursorTests(unittest.TestCase):
    def snapshot(self, t=1, tick=1, actor=0x20000, identity=(1, 2, "JASTIP", "Map")):
        player = Player(actor, 55, "Guildie", "Espada", (1, 2, 3))
        message = Message((actor, 55, tick, 0, "вв"), "Guildie", "вв", "local")
        return Snapshot(
            identity, t, (0, 0, 0), (Observation(player, message),), 165, "Ускорение"
        )

    def test_baseline_and_same_text_with_new_tick(self):
        cursor = SpeechCursor()
        self.assertEqual(cursor.update(self.snapshot()), [])
        self.assertEqual(cursor.update(self.snapshot(t=1.1)), [])
        self.assertEqual(len(cursor.update(self.snapshot(t=1.2, tick=2))), 1)
        self.assertEqual(cursor.update(self.snapshot(t=1.3, tick=2)), [])

    def test_reconnect_new_actor_and_gap_do_not_replay(self):
        for sample in (
            self.snapshot(t=1.2, identity=(2, 2, "JASTIP", "Map")),
            self.snapshot(t=1.2, identity=(1, 2, "JASTIP", "OtherMap")),
            self.snapshot(t=1.2, actor=0x30000),
            self.snapshot(t=5, tick=2),
        ):
            cursor = SpeechCursor()
            cursor.update(self.snapshot())
            self.assertEqual(cursor.update(sample), [])

    def test_tick_wrap_is_a_new_event(self):
        cursor = SpeechCursor()
        cursor.update(self.snapshot(tick=0xFFFFFFFF))
        self.assertEqual(len(cursor.update(self.snapshot(t=1.2, tick=1))), 1)

    def test_message_during_slow_action_is_retained_but_identity_still_checked(self):
        cursor = SpeechCursor()
        cursor.update(self.snapshot())
        cursor.account_for_action(3)
        self.assertEqual(len(cursor.update(self.snapshot(t=4.2, tick=2))), 1)
        # The allowance is spent once, not a permanent removal of gap safety.
        self.assertEqual(cursor.update(self.snapshot(t=8, tick=3)), [])
        cursor.account_for_action(3)
        self.assertEqual(cursor.update(self.snapshot(t=11, tick=4, identity=(2, 2, "JASTIP", "Map"))), [])

    def test_invisible_actor_does_not_keep_old_pointer(self):
        cursor = SpeechCursor()
        cursor.update(self.snapshot())
        cursor.update(replace(self.snapshot(t=1.2), observations=()))
        self.assertEqual(cursor.update(self.snapshot(t=1.4, tick=2)), [])


if __name__ == "__main__":
    unittest.main()
