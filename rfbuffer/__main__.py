"""Monitor the selected caster's requests; enable background buffs with --cast."""

import argparse
import json
import logging
import os
import sys
import time
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .policy import Queue, Settings
from .buffs import BY_ID
from .action import Executor
from .source import SnapshotChanged, Source, SpeechCursor
from .windows import MonitorLock, StopEvent

ROOT = Path(__file__).resolve().parents[1]


def load_settings(path):
    with path.open(encoding="utf-8") as stream:
        return Settings.from_mapping(json.load(stream))


def describe(sample, settings):
    members = [
        o.player
        for o in sample.observations
        if o.player.guild.casefold() in {g.casefold() for g in settings.guilds}
    ]
    return {
        "mode": "monitor_only",
        "casting_enabled": False,
        "binding_mode": settings.binding_mode,
        "available_buffs": {key: {"name": BY_ID[key].name, "range_hint": value.range_hint, "level": value.level}
                            for key, value in (sample.skills or {}).items()},
        "enabled_buffs": [rule.id for rule in settings.buffs if rule.enabled],
        "casting_blocker": "Monitor-only mode; start with --cast to enable attempts.",
        "identity": sample.identity,
        "nearby_players": len(sample.observations),
        "skipped_players": sample.skipped_players,
        "skill_name": sample.skill_name,
        "range_hint": sample.range_hint,
        "range_verified_for_slot": False,
        "range_hint_source": "spellbook_definitions" if sample.skills is not None else (
            "configured_slot_definition" if sample.hotbar else None),
        "configured_slot": {
            "row": settings.hotbar_row,
            "slot": settings.hotbar_slot,
            "selected_row": sample.hotbar.selected_row,
            "name": sample.hotbar.name,
            "is_speed": sample.hotbar.is_speed,
            "state": sample.hotbar.state,
        } if sample.hotbar else None,
        "guild_members": [
            {
                "name": p.name,
                "guild": p.guild,
                "speed_buff": ("present" if p.buff_source == "target_client" else "partial_present") if p.speed_buff is True else (
                    "not_observed" if p.speed_buff is False else "unknown"),
                "speed_buff_source": p.buff_source,
                "distance_world_units": round(p.distance(sample.origin), 2),
            }
            for p in members
        ],
    }


def write_status(path, data):
    data = {**data, "updated_at": datetime.now(UTC).isoformat()}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument(
        "--once", action="store_true", help="Read one diagnostic snapshot, then exit"
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=0,
        help="Monitor duration; 0 means until Ctrl+C",
    )
    parser.add_argument("--output", type=Path, default=ROOT / "out")
    parser.add_argument("--run-id", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--cast", action="store_true", help="Enable background buff attempts for new requests")
    parser.add_argument("--stop", action="store_true", help="Stop the existing buffer/monitor for this character")
    args = parser.parse_args(argv)
    if args.seconds < 0 or args.seconds != args.seconds or args.seconds == float("inf"):
        parser.error("--seconds must be finite and nonnegative")
    if sys.platform != "win32":
        parser.error(
            "Запускайте launch_monitor.cmd через Windows; из WSL нужен Windows python.exe"
        )
    try:
        settings = load_settings(args.config)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    try:
        if args.stop:
            signalled = StopEvent(settings.character).signal()
            print("Остановка запрошена." if signalled else "Баффер не запущен.")
            return 0
        with MonitorLock(settings.character):
            with StopEvent(settings.character) as control:
                return monitor(args, settings, control)
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


def monitor(args, settings, control=None):
    args.output.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("rfbuffer")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    handlers = [
        RotatingFileHandler(
            args.output / "monitor.log",
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        ),
    ]
    if sys.stdout is not None:
        handlers.insert(0, logging.StreamHandler(sys.stdout))
    for handler in handlers:
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        logger.addHandler(handler)
    source = (Source(settings.character, settings.hotbar_row, settings.hotbar_slot, settings.binding_mode)
              if settings.binding_mode == "spellbook" else Source(settings.character, settings.hotbar_row, settings.hotbar_slot))
    cursor, queue = SpeechCursor(), Queue(settings)
    executor = Executor(source, settings.repeat_interval, settings.cast_interval) if getattr(args, "cast", False) else None
    if executor:
        executor.warmup()
    status_error = None

    def publish_status(data):
        nonlocal status_error
        try:
            write_status(args.output / "status.json", {**data, "worker_pid": os.getpid(),
                "run_id": getattr(args, "run_id", None), "character": settings.character})
        except OSError as error:
            message = str(error)
            if message != status_error:
                logger.warning("Не удалось обновить файл состояния; работа продолжается: %s", error)
            status_error = message
            return False
        if status_error is not None:
            logger.info("Запись файла состояния восстановлена.")
        status_error = None
        return True

    def execution_status():
        enabled = executor is not None and executor.enabled
        return {
            "casting_enabled": enabled,
            "executor_ready": executor.ready if executor else False,
            "casting_blocker": None if enabled else (
                ((executor.last_result or {}).get("executor_stop_reason")
                 or "Executor stopped after a fault; restart required.") if executor
                else "Monitor-only mode; start with --cast to enable attempts."
            ),
            "confirmation_mode": "unavailable",
            "last_action": executor.last_result if executor else None,
            "repeat_interval_seconds": settings.repeat_interval,
            "cast_interval_seconds": settings.cast_interval,
        }
    started = time.monotonic()
    last_status = 0
    seen_status = {}
    report = {"casting_enabled": False}
    snapshot_retry = False
    logger.info("%s: %s, %s. %s", "БАФФЕР" if executor else "МОНИТОР",
                settings.character, "/".join(settings.guilds),
                "Фоновые попытки включены; автоматического подтверждения баффа нет."
                if executor else "Каст выключен.")
    try:
        while not args.seconds or time.monotonic() - started < args.seconds:
            if control and control.is_set():
                logger.info("Получена команда остановки.")
                break
            if executor:
                executor.poll()
            try:
                sample = source.read()
            except SnapshotChanged as error:
                if not snapshot_retry:
                    logger.info("Список игроков или панель меняется; очередь сохранена, повтор чтения: %s", error)
                snapshot_retry = True
                publish_status({**report, "mode": "waiting", "casting_enabled": False,
                                "error": "Данные меняются во время чтения; очередь сохранена."})
                if args.once:
                    return 1
                time.sleep(settings.poll_interval)
                continue
            except (OSError, ValueError, RuntimeError) as error:
                logger.warning("%s", error)
                snapshot_retry = False
                cursor, queue = SpeechCursor(), Queue(settings)
                seen_status.clear()
                report = {
                    "mode": "waiting",
                    "casting_enabled": False,
                    "error": str(error),
                    "last_action": executor.last_result if executor else None,
                }
                publish_status(report)
                if args.once:
                    return 1
                remaining = (
                    3
                    if not args.seconds
                    else max(0, args.seconds - (time.monotonic() - started))
                )
                time.sleep(min(3, remaining))
                continue
            if snapshot_retry:
                logger.info("Чтение восстановлено; обработка очереди продолжается.")
                snapshot_retry = False
            if sample.identity != queue.identity:
                queue.reset(sample.identity)
                seen_status.clear()
                logger.info(
                    "Подключён %s, PID %s, карта %s; старая переписка пропущена.",
                    sample.identity[2],
                    sample.identity[0],
                    sample.identity[-1],
                )
            for message in cursor.update(sample):
                status = queue.add(message, sample.when)
                if status not in ("no_keyword", "ignored_channel_or_self"):
                    logger.info(
                        "Запрос: %s, %s, %s; баффы: %s", message.author, message.channel, status,
                        ", ".join(settings.requested_buffs(message.body)),
                    )
            players = [o.player for o in sample.observations]
            candidates = queue.candidates(
                sample.when, players, sample.origin,
                {key: skill.range_hint for key, skill in (sample.skills or {}).items() if skill.level > 0}
                if settings.binding_mode == "spellbook" else sample.range_hint
            )
            decisions = []
            active_keys = set()
            for request, status, player, distance in candidates:
                key = request.key
                active_keys.add(key)
                # Eligibility here is a diagnostic comparison against the range hint.
                if status == "eligible":
                    if not executor or not executor.enabled:
                        status = "in_range_hint_cast_disabled"
                    elif not executor.ready:
                        status = "loader_starting"
                    elif sample.when - queue.last_attempt < settings.cast_interval:
                        status = "waiting_cast_interval"
                    elif control and control.is_set():
                        status = "stopping"
                    else:
                        # All preparation is read-only; the DLL revalidates the
                        # target and slot again in JASTIP's window thread.
                        action_started = time.monotonic()
                        outcome = (executor.attempt(request.author) if request.buff_id == "speed"
                                   else executor.attempt(request.author, request.buff_id))
                        now = time.monotonic()
                        cursor.account_for_action(now - action_started)
                        if outcome["result"] == "already_buffed":
                            queue.consume(key)
                        elif (outcome["result"] == "invoked_unconfirmed"
                              and outcome.get("invoked") is True and executor.enabled):
                            queue.awaiting_effect(key, now, outcome.get("effect_baseline"))
                        elif outcome.get("invoked") is False and executor.enabled:
                            queue.deferred(key, now)
                        else:
                            # Faulted/uncertain calls are consumed, never retried.
                            queue.attempted(now, key)
                        status = outcome["result"]
                        if status != "already_buffed":
                            logger.info("Попытка: %s [%s], %s; подтверждение баффа отсутствует.",
                                        request.author, BY_ID[request.buff_id].name, status)
                        if outcome.get("error"):
                            logger.info("Причина: %s [%s], %s", request.author,
                                        BY_ID[request.buff_id].name, outcome["error"])
                        if not executor.enabled:
                            logger.warning("Исполнитель остановлен: %s", outcome.get(
                                "executor_stop_reason", outcome.get("error", "Неопределённый результат вызова")))
                decisions.append(
                    {
                        "name": request.author,
                        "buff_id": request.buff_id,
                        "batch_id": request.batch_id,
                        "request_age_seconds": round(sample.when - request.received_at, 2),
                        "skill": BY_ID[request.buff_id].name,
                        "status": status,
                        "retry_after_seconds": round(queue.repeat_remaining(key, sample.when), 2)
                        if status in ("waiting_repeat_interval", "waiting_effect") else None,
                        "guild": player.guild if player else None,
                        "distance_world_units": round(distance, 2)
                        if distance is not None
                        else None,
                    }
                )
                if seen_status.get(key) != status:
                    logger.info(
                        "%s [%s]: %s%s",
                        request.author,
                        BY_ID[request.buff_id].name,
                        status,
                        f" ({distance:.1f} ед.)" if distance is not None else "",
                    )
                    seen_status[key] = status
            seen_status = {k: v for k, v in seen_status.items() if k in active_keys}
            if args.once or sample.when - last_status >= 1:
                report = {**describe(sample, settings), "pending": decisions,
                          **execution_status()}
                if executor:
                    report["mode"] = "buffer" if executor.enabled else "executor_stopped"
                published = publish_status(report)
                last_status = sample.when
                if args.once:
                    print(json.dumps(report, ensure_ascii=False, indent=2))
                    return 0 if published else 1
            time.sleep(settings.poll_interval)
    except KeyboardInterrupt:
        logger.info("Монитор остановлен.")
    finally:
        source.close()
        if executor:
            executor.close()
        try:
            if not args.once:
                publish_status({**report, **execution_status(), "mode": "stopped", "casting_enabled": False})
        finally:
            for handler in logger.handlers[:]:
                handler.close()
                logger.removeHandler(handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
