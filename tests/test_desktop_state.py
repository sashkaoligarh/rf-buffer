import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from rfbuffer.desktop_state import character_directory, health, load_settings, save_settings
from rfbuffer.policy import Settings
from rfbuffer.source import Source
from rfbuffer.windows import Window
from types import SimpleNamespace


class DesktopStateTests(unittest.TestCase):
    def test_spellbook_health_requires_enabled_learned_ability_not_hotbar(self):
        report = {"character": "Buffer", "updated_at": datetime.now(UTC).isoformat(),
                  "mode": "buffer", "casting_enabled": True, "binding_mode": "spellbook",
                  "enabled_buffs": ["accuracy"], "available_buffs": {
                      "speed": {"level": 7}, "accuracy": {"level": 0}}}
        self.assertEqual(health(report, True, "Buffer")[0], "Нет доступных баффов")
        report["available_buffs"]["accuracy"]["level"] = 1
        report["executor_ready"] = False
        self.assertEqual(health(report, True, "Buffer")[0], "Подготовка исполнителя")
        report["executor_ready"] = True
        self.assertEqual(health(report, True, "Buffer")[0], "Работает в фоне")

    def test_old_key_label_migrates_and_nondefault_binding_persists(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            path.write_text(json.dumps({"character": "Buffer", "hotkey": "F5"}), encoding="utf-8")
            old = load_settings(path)
            self.assertEqual((old.hotbar_row, old.hotbar_slot), (1, 5))
            settings = Settings(character="Buffer", hotbar_row=5, hotbar_slot=10)
            save_settings(path, settings)
            self.assertEqual(load_settings(path), settings)
            self.assertNotIn("hotkey", json.loads(path.read_text()))

    def test_health_uses_the_configured_row_and_button(self):
        report = {"character": "Buffer", "updated_at": datetime.now(UTC).isoformat(),
                  "mode": "buffer", "casting_enabled": True,
                  "configured_slot": {"row": 3, "slot": 8, "selected_row": 3, "is_speed": True}}
        self.assertEqual(health(report, True, "Buffer")[0], "Работает в фоне")
        report["executor_ready"] = False
        self.assertEqual(health(report, True, "Buffer")[0], "Подготовка исполнителя")
        report["executor_ready"] = True
        report["configured_slot"]["selected_row"] = 1
        title, detail = health(report, True, "Buffer")
        self.assertEqual(title, "Проверьте панель")
        self.assertIn("строка 3, ячейка 8", detail)

    def test_settings_roundtrip_and_isolation_by_character(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            settings = Settings(character="ДругойБаффер", keywords=("вв", "dd"))
            save_settings(root / "settings.json", settings)
            self.assertEqual(load_settings(root / "settings.json"), settings)
            self.assertEqual(character_directory(root, "One"), character_directory(root, "one"))
            self.assertNotEqual(character_directory(root, "one"), character_directory(root, "two"))
            self.assertNotIn("pid", json.loads((root / "settings.json").read_text()))

    def test_stale_or_dead_worker_never_shows_ready(self):
        now = datetime.now(UTC)
        report = {"character": "Buffer", "updated_at": now.isoformat(), "mode": "buffer",
                  "casting_enabled": True, "configured_slot": {"selected_row": 1, "is_speed": True}}
        self.assertEqual(health(report, True, "buffer", now)[0], "Работает в фоне")
        self.assertEqual(health(report, False, "buffer", now)[0], "Остановлен")
        self.assertEqual(health(report, True, "other", now)[0], "Подключение…")
        self.assertEqual(health(report, True, "buffer", now + timedelta(seconds=9))[0], "Нет свежего состояния")
        report["configured_slot"]["selected_row"] = 2
        self.assertEqual(health(report, True, "buffer", now)[0], "Проверьте панель")
        report["mode"] = "waiting"
        self.assertEqual(health(report, True, "buffer", now)[0], "Ожидает персонажа")
        report["mode"] = "executor_stopped"
        self.assertEqual(health(report, True, "buffer", now)[0], "Исполнитель остановлен")

    def test_reconnect_discards_old_window_and_uses_selected_caster(self):
        source = Source("DifferentBuffer")
        old, new = Mock(pid=1), Mock(pid=2)
        source.reader, source.window = old, Window(10, 1)
        sample = SimpleNamespace(identity=(2, 100, "DifferentBuffer"), observations=(object(),))
        enriched = object()
        source.target_effects.enrich = Mock(return_value=enriched)
        def attach():
            source.reader, source.window = new, Window(20, 2)
        with (patch("rfbuffer.source.window_process_id", side_effect=[2, 2]),
              patch("rfbuffer.source.read_snapshot", return_value=sample),
              patch.object(source, "attach", side_effect=attach)):
            with self.assertRaisesRegex(ValueError, "window changed"):
                source.read()
            self.assertIs(source.read(), enriched)
        old.close.assert_called_once()
        source.target_effects.enrich.assert_called_once_with(sample)

    def test_names_must_fit_the_native_identity_field(self):
        for name in ("x" * 32, "bad\0name", " leading", "emoji😀"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                Settings(character=name)


if __name__ == "__main__":
    unittest.main()
