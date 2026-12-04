"""Persistent desktop settings and conservative presentation of worker health."""
import hashlib
import json
import os
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .policy import Settings


def data_directory():
    return Path(os.environ["LOCALAPPDATA"]) / "RFBuffer"


def character_directory(root, character):
    key = hashlib.sha256(character.casefold().encode("utf-8")).hexdigest()[:24]
    return root / "workers" / key


def save_settings(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def load_settings(path):
    return Settings.from_mapping(json.loads(path.read_text(encoding="utf-8")))


REASONS = {
    "loader_starting": "Подготавливается фоновый исполнитель",
    "loader_unavailable": "Не удалось запустить фоновый исполнитель",
    "skill_unavailable": "Умение не изучено или недоступно у баффера",
    "already_buffed": "Бафф уже есть",
    "buff_state_unknown": "Не удалось проверить эффекты",
    "target_state_unavailable": "Клиент получателя временно недоступен",
    "out_of_range": "Цель слишком далеко",
    "outside_range_hint": "Цель слишком далеко",
    "wrong_guild": "Другая гильдия",
    "not_visible": "Цель не видна",
    "ambiguous_player": "Неоднозначное имя",
    "ambiguous_name": "Неоднозначное имя",
    "range_unverified": "Дальность умения не проверена",
    "waiting_repeat_interval": "Ожидает заданную паузу",
    "waiting_cast_interval": "Ожидает откат",
    "waiting_recipient": "Ожидает завершения набора другого игрока",
    "waiting_effect": "Ожидает появления эффекта",
    "effect_observed": "Эффект найден на цели",
    "attempts_exhausted": "Эффект не обнаружен после трёх попыток; нужна новая просьба",
    "expired": "Истёк срок заявки; нужна новая просьба",
    "invoked_unconfirmed": "Вызов выполнен, результат сервером не подтверждён",
    "preflight_rejected": "Условия действия не выполнены",
    "transport_uncertain": "Результат вызова неизвестен; нужен перезапуск",
    "wrong_skill": "Умение изменилось или недоступно; проверьте выбранный способ привязки",
    "busy": "Персонаж занят",
    "client_cooldown": "Ожидает окончания отката в игре",
    "eligible": "Готов к попытке",
    "attempt_rate_limited": "Ожидает откат",
}


def health(report, alive, character, now=None):
    """Never present an old file, wrong worker, or unavailable binding as ready."""
    if not alive:
        return "Остановлен", "Нажмите «Запустить», чтобы обрабатывать новые просьбы."
    if report.get("character", "").casefold() != character.casefold():
        return "Подключение…", "Ожидаем состояние выбранного персонажа."
    try:
        age = ((now or datetime.now(UTC)) - datetime.fromisoformat(report["updated_at"])).total_seconds()
        if not 0 <= age <= 8:
            raise ValueError("stale")
    except (KeyError, TypeError, ValueError):
        return "Нет свежего состояния", "Процесс существует, но подключение пока не подтверждено."
    mode = report.get("mode")
    if mode == "waiting":
        return "Ожидает персонажа", "Переподключится автоматически. " + report.get("error", "")
    if mode == "executor_stopped":
        return "Исполнитель остановлен", "После ошибки нужен ручной перезапуск. " + report.get("casting_blocker", "")
    if mode == "stopped":
        return "Завершается", "Ожидаем завершение процесса."
    slot = report.get("configured_slot") or {}
    row, button = slot.get("row", 1), slot.get("slot", 5)
    if report.get("binding_mode") == "spellbook":
        available = report.get("available_buffs") or {}
        enabled = report.get("enabled_buffs") or []
        if not any((available.get(key) or {}).get("level", 0) > 0 for key in enabled):
            return "Нет доступных баффов", "Включённые умения не изучены или не найдены у выбранного персонажа."
    elif slot.get("selected_row") != row or not slot.get("is_speed"):
        return "Проверьте панель", f"Ускорение: строка {row}, ячейка {button}. В игре должна быть выбрана строка {row}."
    if mode == "buffer" and report.get("casting_enabled"):
        if report.get("executor_ready") is False:
            return "Подготовка исполнителя", "Просьбы собираются в очередь. Ожидаем запуск фонового обработчика."
        return "Работает в фоне", "Обрабатывает новые просьбы. После смерти или снятия баффа попросите снова."
    return "Только наблюдение", "Игровые действия выключены."


def discover_characters():
    from .client import ClientReader, read_state, verify_build
    from .source import SIGNATURES
    from .windows import game_windows, window_process_id
    found, errors = [], []
    for window in game_windows():
        try:
            with ClientReader(window.pid) as reader:
                verify_build(reader)
                state = read_state(reader)
                for address, expected_hex in SIGNATURES.items():
                    expected = bytes.fromhex(expected_hex)
                    if reader.read(address, len(expected)) != expected:
                        raise ValueError(f"Неподдерживаемая версия: {address:#x}")
                after = read_state(reader)
                if state.identity != after.identity or window_process_id(window.handle) != window.pid:
                    raise ValueError("Персонаж сменился во время проверки")
                found.append({"name": state.identity[2], "pid": window.pid, "map": state.location.code})
        except (OSError, ValueError, RuntimeError) as error:
            errors.append(f"PID {window.pid}: {error}")
    return found, errors
