"""Pure request policy. A sent input is never treated as a confirmed buff."""

import math
from collections import OrderedDict
from dataclasses import dataclass


def validate_hotbar_binding(row, slot):
    if type(row) is not int or not 1 <= row <= 5:
        raise ValueError("Строка панели должна быть от 1 до 5")
    if type(slot) is not int or not 1 <= slot <= 10:
        raise ValueError("Ячейка панели должна быть от 1 до 10")


@dataclass(frozen=True)
class Settings:
    character: str = "JASTIP"
    guilds: tuple[str, ...] = ("Espada", "Espadaa")
    keywords: tuple[str, ...] = ("вв", "ускорение", "velo", "velocity", "speed", "dd", "мудщ")
    hotbar_row: int = 1
    hotbar_slot: int = 5
    request_ttl: float = 20.0
    repeat_interval: float = 1.0
    cast_interval: float = 1.0
    poll_interval: float = 0.2
    max_queue: int = 64

    def __post_init__(self):
        for name in ("character",):
            if (
                not isinstance(getattr(self, name), str)
                or not getattr(self, name).strip()
            ):
                raise ValueError(f"Invalid {name}")
        try:
            encoded = self.character.encode("cp1251")
        except UnicodeEncodeError as error:
            raise ValueError("Имя персонажа должно быть в кодировке клиента (cp1251)") from error
        if not 0 < len(encoded) < 32 or any(ord(c) < 32 for c in self.character) or self.character != self.character.strip():
            raise ValueError("Некорректное имя персонажа: требуется от 1 до 31 символа")
        for name in ("guilds", "keywords"):
            values = getattr(self, name)
            if (
                not values
                or isinstance(values, str)
                or any(not isinstance(v, str) or not v.strip() for v in values)
            ):
                raise ValueError(f"Invalid {name}")
            object.__setattr__(self, name, tuple(values))
        for name in (
            "request_ttl",
            "repeat_interval",
            "cast_interval",
            "poll_interval",
        ):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"Invalid {name}")
        if type(self.max_queue) is not int or not 1 <= self.max_queue <= 256:
            raise ValueError("Invalid max_queue")
        validate_hotbar_binding(self.hotbar_row, self.hotbar_slot)

    @classmethod
    def from_mapping(cls, data):
        values = dict(data)
        # v1.0 stored a key label although no key was ever sent. Row/slot are
        # the authoritative binding; retain compatibility with those settings.
        values.pop("hotkey", None)
        return cls(**values)

    def requested(self, body):
        folded = body.casefold()
        return any(word.casefold() in folded for word in self.keywords)


@dataclass(frozen=True)
class Message:
    key: tuple
    author: str
    body: str
    channel: str


@dataclass(frozen=True)
class Player:
    actor: int
    actor_id: int
    name: str
    guild: str
    xyz: tuple[float, float, float]
    speed_buff: bool | None = None
    buff_source: str = "jastip_view"
    buff_pid: int = 0
    buff_avatar: int = 0
    buff_revision: tuple | None = None

    def distance(self, origin):
        values = (*self.xyz, *origin)
        if not all(math.isfinite(v) and abs(v) < 1e7 for v in values):
            return math.inf
        return math.dist(self.xyz, origin)


@dataclass(frozen=True)
class Request:
    author: str
    received_at: float
    message_key: tuple


class Queue:
    MAX_ATTEMPTS = 3

    def __init__(self, settings):
        self.settings = settings
        self.identity = None
        self.pending = OrderedDict()
        self.last_confirmed = {}
        self.last_submitted = {}
        self.attempts = {}
        self.turns = {}
        self.effect_baselines = {}
        self.consumed = OrderedDict()
        self.last_attempt = -math.inf

    def reset(self, identity):
        self.identity = identity
        self.pending.clear()
        self.last_confirmed.clear()
        self.last_submitted.clear()
        self.attempts.clear()
        self.turns.clear()
        self.effect_baselines.clear()
        self.consumed.clear()
        self.last_attempt = -math.inf

    def add(self, message, now):
        s = self.settings
        name = message.author.casefold()
        if (
            message.channel not in ("local", "whisper_in")
            or name == s.character.casefold()
        ):
            return "ignored_channel_or_self"
        if not s.requested(message.body):
            return "no_keyword"
        if name in self.pending and now - self.pending[name].received_at >= s.request_ttl:
            self.consume(name)
        if self.consumed.get(name) == message.key:
            return "already_processed"
        if name in self.pending:
            return "already_queued"
        if len(self.pending) >= s.max_queue:
            return "queue_full"
        self.pending[name] = Request(message.author, now, message.key)
        return "queued_waiting_repeat" if self.repeat_remaining(name, now) else "queued"

    def repeat_remaining(self, name, now):
        key = name.casefold()
        previous = max(self.last_submitted.get(key, -math.inf),
                       self.last_confirmed.get(key, -math.inf))
        return max(0.0, previous + self.settings.repeat_interval - now)

    def consume(self, name):
        key = name.casefold()
        self.attempts.pop(key, None)
        self.turns.pop(key, None)
        self.effect_baselines.pop(key, None)
        request = self.pending.pop(key, None)
        if request is not None:
            self.consumed[key] = request.message_key
            self.consumed.move_to_end(key)
            while len(self.consumed) > self.settings.max_queue * 4:
                self.consumed.popitem(last=False)

    def evaluate(self, request, players, origin, radius):
        matches = [p for p in players if p.name.casefold() == request.author.casefold()]
        if not matches:
            return "not_visible", None, None
        if len(matches) != 1:
            return "ambiguous_name", None, None
        player = matches[0]
        if player.guild.casefold() not in {v.casefold() for v in self.settings.guilds}:
            return "wrong_guild", player, None
        distance = player.distance(origin)
        if player.speed_buff is True and player.buff_source == "target_client":
            return "already_buffed", player, distance
        if player.speed_buff is None:
            return "buff_state_unknown", player, distance
        baseline = self.effect_baselines.get(request.author.casefold())
        if (player.speed_buff is True and baseline
                and baseline["source"] == player.buff_source == "jastip_view"
                and baseline["actor_id"] == player.actor_id
                and baseline["actor"] == player.actor
                and (baseline["present"] is False
                     or (baseline["revision"] is not None and player.buff_revision is not None
                         and tuple(baseline["revision"]) != player.buff_revision))):
            return "effect_observed", player, distance
        if radius is None or not math.isfinite(radius) or radius <= 0:
            return "range_unverified", player, distance
        if not math.isfinite(distance) or distance > radius:
            return "out_of_range", player, distance
        return "eligible", player, distance

    def candidates(self, now, players, origin, radius):
        result = []
        # Give every eligible recipient a first turn before retries. Stable
        # ordering within a round preserves arrivals and prevents chat spam
        # from moving an existing request ahead of other recipients.
        for key, request in sorted(self.pending.items(), key=lambda item: self.turns.get(item[0], 0)):
            if now - request.received_at >= self.settings.request_ttl:
                self.consume(key)
                result.append((request, "expired", None, None))
                continue
            status, player, distance = self.evaluate(request, players, origin, radius)
            if status == "eligible" and self.repeat_remaining(key, now):
                status = "waiting_effect" if key in self.attempts else "waiting_repeat_interval"
            elif status == "eligible" and self.attempts.get(key, 0) >= self.MAX_ATTEMPTS:
                status = "attempts_exhausted"
            if status == "already_buffed" and key in self.attempts:
                # Observing an effect is not proof of which cast applied it.
                status = "effect_observed"
            result.append((request, status, player, distance))
            if status in ("already_buffed", "effect_observed", "attempts_exhausted",
                          "wrong_guild", "ambiguous_name"):
                self.consume(key)
        # Keep the confirmation cache bounded during long-running sessions.
        self.last_confirmed = {
            n: t
            for n, t in self.last_confirmed.items()
            if now - t < self.settings.repeat_interval
        }
        self.last_submitted = {
            n: t for n, t in self.last_submitted.items()
            if now - t < self.settings.repeat_interval
        }
        return result

    def attempted(self, now, name=None):
        self.last_attempt = now
        if name is not None:
            key = name.casefold()
            self.last_submitted[key] = now
            # Consume this request even without server confirmation. A fresh
            # message may queue another attempt; this one must never replay.
            self.consume(key)

    def awaiting_effect(self, name, now, baseline=None):
        """Retain a completed, nonfaulted invocation until an effect is observed.

        Retry only after fresh eligibility/effect checks, within the original
        TTL and a small attempt budget. Rotate behind other waiting recipients.
        Transport-uncertain or faulted calls must never enter this path.
        """
        key = name.casefold()
        self.last_attempt = now
        self.last_submitted[key] = now
        self.attempts[key] = self.attempts.get(key, 0) + 1
        self.turns[key] = self.turns.get(key, 0) + 1
        if baseline is not None:
            self.effect_baselines.setdefault(key, baseline)
        self.pending.move_to_end(key)

    def deferred(self, name, now):
        self.last_attempt = now
        key = name.casefold()
        self.turns[key] = self.turns.get(key, 0) + 1
        self.pending.move_to_end(key)

    def confirmed(self, name, now):
        key = name.casefold()
        self.consume(key)
        self.last_confirmed[key] = now
