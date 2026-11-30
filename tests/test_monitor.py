import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rfbuffer.__main__ import monitor, write_status
from rfbuffer.policy import Message, Player, Settings
from rfbuffer.source import Observation, Snapshot


class MonitorTests(unittest.TestCase):
    def test_status_write_failures_do_not_stop_or_replay_actions(self):
        for permanently_locked in (False, True):
            with self.subTest(permanently_locked=permanently_locked):
                player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False)
                samples = [Snapshot(
                    (1, 0x30000, "JASTIP", "Map"), when, (0, 0, 0),
                    (Observation(player, Message((tick,), "Guildie", "вв", "local")),),
                    165, "Ускорение") for when, tick in ((1, 1), (2, 2), (3, 2), (4, 2))]
                source = Mock()
                source.read.side_effect = samples
                executor = Mock(enabled=True)
                executor.last_result = {"result": "invoked_unconfirmed", "invoked": True, "cast_confirmed": False}
                executor.attempt.return_value = executor.last_result
                writes = 0

                def blocked_write(path, data):
                    nonlocal writes
                    writes += 1
                    if permanently_locked or writes <= 2:
                        raise PermissionError("status.json is locked")
                    write_status(path, data)

                with tempfile.TemporaryDirectory() as directory:
                    args = SimpleNamespace(output=Path(directory), seconds=0, once=False, cast=True)
                    with (patch("rfbuffer.__main__.Source", return_value=source),
                          patch("rfbuffer.__main__.Executor", return_value=executor),
                          patch("rfbuffer.__main__.write_status", side_effect=blocked_write),
                          patch("rfbuffer.__main__.time.monotonic", return_value=2),
                          patch("rfbuffer.__main__.time.sleep", side_effect=[None] * 3 + [KeyboardInterrupt]),
                          patch("rfbuffer.__main__.sys.stdout")):
                        self.assertEqual(monitor(args, Settings()), 0)
                    log = (args.output / "monitor.log").read_text(encoding="utf-8")
                    self.assertEqual(log.count("Не удалось обновить файл состояния"), 1)
                    if not permanently_locked:
                        self.assertIn("Запись файла состояния восстановлена", log)
                        status = json.loads((args.output / "status.json").read_text(encoding="utf-8"))
                        self.assertEqual(status["mode"], "stopped")
                        self.assertFalse(status["casting_enabled"])
                executor.attempt.assert_called_once_with("Guildie")
                source.close.assert_called_once()
                self.assertEqual(writes, 5)

    def test_repeated_local_request_waits_then_executes_once_without_replay(self):
        player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False)
        samples = [Snapshot(
            (1, 0x30000, "JASTIP", "Map"), when, (0, 0, 0),
            (Observation(player, Message((tick,), "Guildie", "ВВ", "local")),),
            165, "Ускорение") for when, tick in (
                (1, 1), (2, 2), (2.5, 3), (2.99, 3), (3, 3), (4, 3), (5, 3), (6, 3))]
        source = Mock()
        source.read.side_effect = samples
        executor = Mock(enabled=True)
        executor.last_result = {"result": "invoked_unconfirmed", "invoked": True, "cast_confirmed": False}
        executor.attempt.return_value = executor.last_result
        with tempfile.TemporaryDirectory() as directory:
            args = SimpleNamespace(output=Path(directory), seconds=0, once=False, cast=True)
            with (patch("rfbuffer.__main__.Source", return_value=source),
                  patch("rfbuffer.__main__.Executor", return_value=executor),
                  patch("rfbuffer.__main__.time.monotonic", side_effect=[1, 2, 3]),
                  patch("rfbuffer.__main__.time.sleep", side_effect=[None] * 7 + [KeyboardInterrupt]),
                  patch("rfbuffer.__main__.sys.stdout")):
                self.assertEqual(monitor(args, Settings()), 0)
            status = json.loads((args.output / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(executor.attempt.call_count, 2)
        self.assertEqual(status["pending"], [])
        self.assertFalse(status["last_action"]["cast_confirmed"])

    def test_new_whisper_executes_once_and_repeat_is_not_confirmed(self):
        player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False)
        samples = [Snapshot(
            (1, 0x30000, "JASTIP", "Map"), when, (0, 0, 0),
            (Observation(player, Message((tick,), "Guildie", "ВВ", "whisper_in")),),
            165, "Ускорение") for when, tick in ((1, 1), (2, 2), (2.2, 3))]
        source = Mock()
        source.read.side_effect = samples
        executor = Mock(enabled=True)
        executor.last_result = {"result": "invoked_unconfirmed", "invoked": True, "cast_confirmed": False}
        executor.attempt.return_value = executor.last_result
        with tempfile.TemporaryDirectory() as directory:
            args = SimpleNamespace(output=Path(directory), seconds=0, once=False, cast=True)
            with (patch("rfbuffer.__main__.Source", return_value=source),
                  patch("rfbuffer.__main__.Executor", return_value=executor),
                  patch("rfbuffer.__main__.time.monotonic", return_value=2),
                  patch("rfbuffer.__main__.time.sleep", side_effect=[None, None, KeyboardInterrupt]),
                  patch("rfbuffer.__main__.sys.stdout")):
                self.assertEqual(monitor(args, Settings()), 0)
            status = json.loads((args.output / "status.json").read_text(encoding="utf-8"))
        executor.attempt.assert_called_once_with("Guildie")
        self.assertFalse(status["casting_enabled"])
        self.assertFalse(status["last_action"]["cast_confirmed"])

    def test_buff_detected_by_executor_consumes_request_without_retry(self):
        player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False)
        samples = [Snapshot(
            (1, 0x30000, "JASTIP", "Map"), when, (0, 0, 0),
            (Observation(player, Message((tick,), "Guildie", "вв", "local")),),
            165, "Ускорение") for when, tick in ((1, 1), (1.2, 2), (2, 2), (3, 2))]
        source = Mock()
        source.read.side_effect = samples
        executor = Mock(enabled=True)
        executor.last_result = {"result": "already_buffed", "invoked": False, "cast_confirmed": False}
        executor.attempt.return_value = executor.last_result
        with tempfile.TemporaryDirectory() as directory:
            args = SimpleNamespace(output=Path(directory), seconds=0, once=False, cast=True)
            with (patch("rfbuffer.__main__.Source", return_value=source),
                  patch("rfbuffer.__main__.Executor", return_value=executor),
                  patch("rfbuffer.__main__.time.monotonic", return_value=1.2),
                  patch("rfbuffer.__main__.time.sleep", side_effect=[None] * 3 + [KeyboardInterrupt]),
                  patch("rfbuffer.__main__.sys.stdout")):
                self.assertEqual(monitor(args, Settings()), 0)
            status = json.loads((args.output / "status.json").read_text(encoding="utf-8"))
        executor.attempt.assert_called_once_with("Guildie")
        self.assertEqual(status["pending"], [])

    def test_stop_after_request_before_next_status_write_closes_source(self):
        player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False)
        samples = [
            Snapshot(
                (1, 0x30000, "JASTIP", "Map"),
                when,
                (0, 0, 0),
                (Observation(player, Message((tick,), "Guildie", "ВВ", "local")),),
                165,
                "Ускорение",
            )
            for when, tick in ((1, 1), (1.2, 2))
        ]
        source = Mock()
        source.read.side_effect = samples
        with tempfile.TemporaryDirectory() as directory:
            args = SimpleNamespace(output=Path(directory), seconds=0, once=False)
            with (
                patch("rfbuffer.__main__.Source", return_value=source),
                patch(
                    "rfbuffer.__main__.time.sleep",
                    side_effect=[None, KeyboardInterrupt],
                ),
                patch("rfbuffer.__main__.sys.stdout"),
            ):
                self.assertEqual(monitor(args, Settings()), 0)
            status = json.loads(
                (args.output / "status.json").read_text(encoding="utf-8")
            )
            self.assertEqual(status["mode"], "stopped")
            self.assertFalse(status["casting_enabled"])
        source.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
