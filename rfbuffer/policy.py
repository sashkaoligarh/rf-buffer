"""Pure request policy. A sent input is never treated as a confirmed buff."""

import math
from collections import OrderedDict
from dataclasses import dataclass, replace
from .buffs import BUFFS, BuffRule, ALL_KEYWORDS, matched_buffs, request_key, whole_phrase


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
    binding_mode: str = "hotbar"
    buffs: tuple[BuffRule, ...] | None = None
    all_keywords: tuple[str, ...] = ALL_KEYWORDS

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
        if self.binding_mode not in ("hotbar", "spellbook"):
            raise ValueError("Неизвестный способ выбора умения")
        rules = (BuffRule("speed", keywords=self.keywords),) if self.buffs is None else tuple(
            r if isinstance(r, BuffRule) else BuffRule(**r) for r in self.buffs)
        if not rules or len({r.id for r in rules}) != len(rules) or not any(r.enabled for r in rules):
            raise ValueError("Включите хотя бы один бафф; повторяющиеся строки недопустимы")
        if self.binding_mode == "hotbar" and any(r.enabled and r.id != "speed" for r in rules):
            raise ValueError("Для нескольких баффов выберите список умений")
        object.__setattr__(self, "buffs", rules)
        if (isinstance(self.all_keywords, str) or any(not isinstance(w, str) or not w.strip()
                                                    for w in self.all_keywords)):
            raise ValueError("Некорректные слова для полного набора")
        object.__setattr__(self, "all_keywords", tuple(self.all_keywords))

    @classmethod
    def from_mapping(cls, data):
        values = dict(data)
        # v1.0 stored a key label although no key was ever sent. Row/slot are
        # the authoritative binding; retain compatibility with those settings.
        values.pop("hotkey", None)
        # An early local multi-buff preview included Rage. The verified game
        # applies it only to the caster; it is outside the recipient buff set.
        if values.get("buffs") is not None:
            values["buffs"] = [rule for rule in values["buffs"]
                              if (rule.id if isinstance(rule, BuffRule) else rule.get("id")) != "rage"]
        return cls(**values)

    def requested(self, body):
        return bool(self.requested_buffs(body))

    def requested_buffs(self, body):
        enabled = tuple(r for r in self.buffs if r.enabled)
        configured = {rule.id for rule in self.buffs}
        # Missing catalog entries in old settings are disabled, but their names
        # must still prevent a shorter alias from requesting a different buff.
        rules = self.buffs + tuple(BuffRule(buff.id, False) for buff in BUFFS if buff.id not in configured)
        matched = matched_buffs(body, rules)
        # "баф вв" asks for Speed. A bare full-set command asks for all enabled
        # buffs, and must be a whole word/phrase ("small" is not "all").
        if matched:
            return tuple(r.id for r in enabled if r.id in matched)
        return tuple(r.id for r in enabled) if any(whole_phrase(body, w) for w in self.all_keywords) else ()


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
    buffs: dict | None = None

    def for_buff(self, buff_id):
        if self.buffs is None and buff_id == "speed":
            return self
        present, revision = (self.buffs or {}).get(buff_id, (None, None))
        return replace(self, speed_buff=present, buff_revision=revision)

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
    buff_id: str = "speed"
    batch_id: int = 0

    @property
    def key(self):
        return request_key(self.author, self.buff_id)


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
        self.active_batch = None
        self.next_batch = 0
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
        self.active_batch = None
        self.next_batch = 0
        self.effect_baselines.clear()
        self.consumed.clear()
        self.last_attempt = -math.inf

    def add(self, message, now):
        s = self.settings
        if message.channel not in ("local", "whisper_in") or message.author.casefold() == s.character.casefold():
            return "ignored_channel_or_self"
        requested = s.requested_buffs(message.body)
        if not requested:
            return "no_keyword"
        fresh, existing = [], False
        for buff_id in requested:
            key = request_key(message.author, buff_id)
            if key in self.pending and now - self.pending[key].received_at >= s.request_ttl:
                self.consume(key)
            if self.consumed.get(key) == message.key:
                continue
            elif key in self.pending:
                existing = True
            else:
                fresh.append((key, buff_id))
        if len(self.pending) + len(fresh) > s.max_queue:
            return "queue_full"
        if not fresh:
            return "already_queued" if existing else "already_processed"
        # New words/messages cannot keep extending the set being served. Only
        # newly queued buffs join this batch; existing requests keep their TTL.
        self.next_batch += 1
        for key, buff_id in fresh:
            self.pending[key] = Request(message.author, now, message.key, buff_id, self.next_batch)
        return "queued_waiting_repeat" if any(self.repeat_remaining(k, now) for k, _ in fresh) else "queued"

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
        player = matches[0].for_buff(request.buff_id)
        if player.guild.casefold() not in {v.casefold() for v in self.settings.guilds}:
            return "wrong_guild", player, None
        distance = player.distance(origin)
        if player.speed_buff is True and player.buff_source == "target_client":
            return "already_buffed", player, distance
        if player.speed_buff is None:
            return "buff_state_unknown", player, distance
        baseline = self.effect_baselines.get(request.key)
        if (player.speed_buff is True and baseline
                and baseline["source"] == player.buff_source == "jastip_view"
                and baseline["actor_id"] == player.actor_id
                and baseline["actor"] == player.actor
                and (baseline["present"] is False
                     or (baseline["revision"] is not None and player.buff_revision is not None
                         and tuple(baseline["revision"]) != player.buff_revision))):
            return "effect_observed", player, distance
        if isinstance(radius, dict):
            radius = radius.get(request.buff_id)
            if radius is None:
                return "skill_unavailable", player, distance
        if radius is None or not math.isfinite(radius) or radius <= 0:
            return "range_unverified", player, distance
        if not math.isfinite(distance) or distance > radius:
            return "out_of_range", player, distance
        return "eligible", player, distance

    def candidates(self, now, players, origin, radius):
        result = []
        # Evaluate every request even while another set owns the next action:
        # effects, expiry and invalid recipients must still be processed.
        for key, request in sorted(self.pending.items(), key=lambda item: (
                item[1].batch_id, self.turns.get(item[0], 0))):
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
                          "wrong_guild", "ambiguous_name", "skill_unavailable"):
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
        # Keep the recipient's original set through normal waits and retries.
        # A set with only unreachable/unknown targets yields, without changing
        # its deadlines or replaying anything already completed. Once another
        # set starts, a returning older recipient does not interrupt it.
        ready_batches = {request.batch_id for request, status, _, _ in result
                         if status in ("eligible", "waiting_effect", "waiting_repeat_interval")}
        if self.active_batch not in ready_batches:
            self.active_batch = min(ready_batches, default=None)
        return [(request, "waiting_recipient" if status == "eligible"
                 and request.batch_id != self.active_batch else status, player, distance)
                for request, status, player, distance in result]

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
        TTL and a small attempt budget. Untried buffs in this set go first.
        Transport-uncertain or faulted calls must never enter this path.
        """
        key = name.casefold()
        self.active_batch = self.pending[key].batch_id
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
        self.active_batch = self.pending[key].batch_id
        self.turns[key] = self.turns.get(key, 0) + 1
        self.pending.move_to_end(key)

    def confirmed(self, name, now):
        key = name.casefold()
        self.consume(key)
        self.last_confirmed[key] = now
