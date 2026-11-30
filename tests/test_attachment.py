import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rfbuffer.source import SIGNATURES, SnapshotChanged, Source
from rfbuffer.windows import Window


def reader(pid):
    result = Mock(pid=pid)
    result.read.side_effect = lambda address, size: bytes.fromhex(SIGNATURES[address])
    return result


class AttachmentTests(unittest.TestCase):
    def test_exhausted_consistency_reads_preserve_attachment_for_next_poll(self):
        source = Source("JASTIP")
        client = reader(1)
        source.reader, source.window = client, Window(10,1)
        sample = SimpleNamespace(identity=(1,100,"JASTIP"))
        with (patch("rfbuffer.source.window_process_id",return_value=1),
              patch("rfbuffer.source.read_snapshot",side_effect=[ValueError("World changed during read")]*3+[sample])):
            with self.assertRaises(SnapshotChanged):
                source.read()
            self.assertIs(source.reader,client)
            client.close.assert_not_called()
            self.assertIs(source.read(),sample)

    def test_selected_binding_is_passed_to_each_fresh_snapshot(self):
        source = Source("JASTIP", 5, 10)
        source.reader, source.window = reader(1), Window(10, 1)
        sample = SimpleNamespace(identity=(1, 100, "JASTIP"))
        with (patch("rfbuffer.source.window_process_id", return_value=1),
              patch("rfbuffer.source.read_snapshot", return_value=sample) as read):
            self.assertIs(source.read(), sample)
        read.assert_called_once_with(source.reader, 5, 10)
    def test_transient_world_change_retries_without_detaching_or_replaying(self):
        source = Source("JASTIP")
        source.reader, source.window = reader(1), Window(10, 1)
        sample = SimpleNamespace(identity=(1, 100, "JASTIP"))
        with (patch("rfbuffer.source.window_process_id", return_value=1),
              patch("rfbuffer.source.read_snapshot", side_effect=[ValueError("World changed during read"), sample]) as read):
            self.assertIs(source.read(), sample)
        self.assertEqual(read.call_count, 2)
        source.reader.close.assert_not_called()

    def test_other_window_is_closed_and_never_selected(self):
        other, correct = reader(1), reader(2)
        source = Source("JASTIP")
        with (
            patch(
                "rfbuffer.source.game_windows",
                return_value=[Window(10, 1), Window(20, 2)],
            ),
            patch("rfbuffer.source.ClientReader", side_effect=[other, correct]),
            patch("rfbuffer.source.verify_build") as verify,
            patch(
                "rfbuffer.source.read_state",
                side_effect=[
                    SimpleNamespace(identity=(1, 100, "oligarh")),
                    SimpleNamespace(identity=(2, 200, "JASTIP")),
                ],
            ),
        ):
            source.attach()
        self.assertEqual(verify.call_count, 2)
        self.assertIs(source.reader, correct)
        self.assertEqual(source.window.handle, 20)
        other.close.assert_called_once()
        correct.close.assert_not_called()
        source.close()
        correct.close.assert_called_once()

    def test_ambiguous_character_closes_all_handles(self):
        readers = [reader(1), reader(2)]
        source = Source("JASTIP")
        with (
            patch(
                "rfbuffer.source.game_windows",
                return_value=[Window(10, 1), Window(20, 2)],
            ),
            patch("rfbuffer.source.ClientReader", side_effect=readers),
            patch("rfbuffer.source.verify_build"),
            patch(
                "rfbuffer.source.read_state",
                return_value=SimpleNamespace(identity=(1, 100, "JASTIP")),
            ),
            self.assertRaisesRegex(ValueError, "ambiguous"),
        ):
            source.attach()
        self.assertIsNone(source.reader)
        for item in readers:
            item.close.assert_called_once()

    def test_unverified_build_is_closed_before_reading_identity(self):
        client = reader(1)
        with (
            patch("rfbuffer.source.game_windows", return_value=[Window(10, 1)]),
            patch("rfbuffer.source.ClientReader", return_value=client),
            patch(
                "rfbuffer.source.verify_build", side_effect=ValueError("unsupported")
            ),
            patch("rfbuffer.source.read_state") as read,
            self.assertRaisesRegex(ValueError, "unsupported"),
        ):
            Source("JASTIP").attach()
        read.assert_not_called()
        client.close.assert_called_once()

    def test_changed_window_or_character_detaches(self):
        for pid, name in ((2, "JASTIP"), (1, "oligarh")):
            source = Source("JASTIP")
            source.reader, source.window = reader(1), Window(10, 1)
            client = source.reader
            with (
                patch("rfbuffer.source.window_process_id", return_value=pid),
                patch(
                    "rfbuffer.source.read_snapshot",
                    return_value=SimpleNamespace(identity=(1, 100, name)),
                ),
                self.assertRaises(ValueError),
            ):
                source.read()
            client.close.assert_called_once()
            self.assertIsNone(source.reader)


if __name__ == "__main__":
    unittest.main()
