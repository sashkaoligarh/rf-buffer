"""Consistent reads of nearby players and their latest received chat records.

ReadProcessMemory only. Sender identity and numeric channel come from the game
objects, never from a nickname embedded inside another person's message.
"""

import math
import struct
import time
from dataclasses import dataclass

from .client import AVATAR_POINTER, ClientReader, read_state, u32, verify_build
from .policy import Message, Player, validate_hotbar_binding
from .effects import read_speed_observation, read_buff_observations
from .spellbook import read_spellbook, SIGNATURES as SPELLBOOK_SIGNATURES
from .effect_layout import SIGNATURES as EFFECT_SIGNATURES, OBSERVATION_SIGNATURES
from .target_effects import TargetEffects
from .windows import game_windows, window_process_id

ACTORS_POINTER = 0x233B5F0
HOTBAR_POINTER = 0x233B680
HOTBAR_MANAGER_POINTER = 0x23DB0AC  # inventory manager entry 6
SIGNATURES = {
    **EFFECT_SIGNATURES,
    **OBSERVATION_SIGNATURES,
    0x408070: "558bec51894dfc8b45fc05d43f00008be55dc3",
    0x444340: "558bec51894dfc6a208b4508508b4dfc81c1d43f000051",
    0x43F5B0: "558bec51894dfc68000100008b4508508b4dfc83c10851",
    0x43F5D5: "8b55fc8982080100008b45fc8a4d0c88880c010000",
    0x57C417: "6a006a008d95f8feffff528d8578feffff50",
    0x57C251: "8a8d44feffff518b956cfeffff528b8d40feffffe8",
    0x456E10: "558bec51894dfc8b45fc8378100074108b4dfc8b5110d98208020000",
    0x4911F0: "558bec51894dfc0fb645088b4dfc0fb651103bc27c0433c0eb168a450c500fb64d08c1e1048b55fc034a0ce8e0eeffff8be55dc20800",
    0x490100: "558bec51894dfc8b45fc83780c00740f0fb64d088b55fc0fb642083bc87c0433c0eb0d0fb64d088b55fc8b42048b04888be55dc20400",
    0x5F1240: "558bec51894dfc0fb6450869c0c82c00008b4dfc8d9401100100000fb6450c69c0440400008d8402200200008be55dc20800",
    0x40DD80: "558bec51894dfc8b45fc8b80480200008be55dc3",
    0x4981C0: "558bec51894dfc8b45fc8a8048e400008be55dc3",
}


def pointer(value):
    if value < 0x10000 or value > 0xFFFFFFFC or value % 4:
        raise ValueError("Invalid game pointer")
    return value


def string(raw, *, empty=False, multiline=False):
    if b"\0" not in raw:
        raise ValueError("Unterminated game string")
    value = raw.split(b"\0", 1)[0].decode("cp1251")
    allowed = "\r\n\t" if multiline else ""
    if (not value and not empty) or any(
        ord(c) < 32 and c not in allowed for c in value
    ):
        raise ValueError("Invalid game string")
    return value


@dataclass(frozen=True)
class Observation:
    player: Player
    message: Message | None


@dataclass(frozen=True)
class Snapshot:
    identity: tuple
    when: float
    origin: tuple
    observations: tuple[Observation, ...]
    range_hint: float | None
    skill_name: str | None
    skipped_players: int = 0
    hotbar: "HotbarSlot | None" = None
    skills: dict | None = None


@dataclass(frozen=True)
class HotbarSlot:
    selected_row: int
    name: str | None
    is_speed: bool
    range_hint: float | None
    state: str
    row: int = 1
    slot: int = 5


def read_hotbar_slot(reader, hotbar_row=1, hotbar_slot=5):
    """Inspect the configured binding; never invokes a game function.

    The UI slot and inventory object are independent views of the same binding.
    Track and reread only the relevant fields, excluding clocks/cooldown fields.
    The definition range remains a hint, not proof of effective cast distance.
    """
    validate_hotbar_binding(hotbar_row, hotbar_slot)
    row_index, slot_index = hotbar_row - 1, hotbar_slot - 1
    observed = {}

    def read(address, size):
        data = reader.read(address, size)
        observed[address, size] = data
        return data

    def word(address):
        return struct.unpack("<I", read(address, 4))[0]

    def finish(name, speed, radius, state):
        for (address, size), expected in observed.items():
            if reader.read(address, size) != expected:
                raise ValueError("Hotbar binding changed during read")
        return HotbarSlot(selected_row, name, speed, radius, state, hotbar_row, hotbar_slot)

    ui = pointer(word(HOTBAR_POINTER))
    manager = pointer(word(HOTBAR_MANAGER_POINTER))
    if word(ui) != 0xA5A674 or word(manager) != 0xA4795C or ui != manager + 0x14:
        raise ValueError("Unverified hotbar objects")
    selected_row = read(ui + 0xE448, 1)[0] + 1
    if not 1 <= selected_row <= 5:
        raise ValueError("Invalid selected hotbar row")
    if read(manager + 0x10, 1)[0] != 5:
        raise ValueError("Invalid hotbar row count")
    rows = pointer(word(manager + 0xC))
    row = read(rows + row_index * 16, 16)
    row_vtable, items, slot_count, populated = struct.unpack("<IIB3xI", row)
    if row_vtable != 0xA477D8 or slot_count != 10 or populated != 1:
        raise ValueError("Unverified hotbar row")
    pointer(items)
    item = word(items + slot_index * 4)
    ui_id = word(ui + 0x330 + row_index * 0x2CC8 + slot_index * 0x444 + 0x5C)
    if item == 0:
        if ui_id != 0xFFFFFFFF:
            raise ValueError("Hotbar UI and inventory disagree")
        return finish(None, False, None, "empty")
    pointer(item)
    item_header = read(item, 0x30)
    if struct.unpack_from("<I", item_header)[0] != 0xA45CBC:
        return finish(None, False, None, "unsupported_item_type")
    name = string(item_header[0x10:0x30])
    skill = pointer(word(item + 0x248))
    skill_header = read(skill, 0x24)
    if struct.unpack_from("<I", skill_header)[0] != 0xA425EC:
        raise ValueError("Unverified skill object")
    if item_header[8:16] != skill_header[4:12]:
        raise ValueError("Hotbar item and skill identity disagree")
    skill_id = struct.unpack_from("<I", skill_header, 8)[0]
    if skill_header[0x18] != 1 or skill_id & 0xFFFF0000 != 0xF0000000:
        return finish(name, False, None, "unsupported_skill_type")
    if ui_id != ((skill_id & 0xFFFF) | 0x8000):
        raise ValueError("Hotbar UI and skill identity disagree")
    definition = pointer(struct.unpack_from("<I", skill_header, 0x10)[0])
    definition_name = string(read(definition + 0x50, 32))
    if definition_name != name:
        raise ValueError("Hotbar name and definition disagree")
    radius = struct.unpack("<f", read(definition + 0x208, 4))[0]
    if not math.isfinite(radius) or not 0 < radius < 10000:
        raise ValueError("Invalid hotbar ability range")
    speed = name.casefold() == "ускорение"
    return finish(name, speed, radius if speed else None,
                  "speed" if speed else "other_ability")


def read_player(reader, actor, multiple_buffs=False):
    pointer(actor)
    header = reader.read(actor, 0x60)
    if struct.unpack_from("<I", header)[0] != 0xA41FD4:
        raise ValueError("Not a supported remote player")
    actor_id = struct.unpack_from("<I", header, 8)[0]
    name = string(header[16:48])
    guild_raw = reader.read(actor + 0x3FD4, 32)
    guild = string(guild_raw, empty=True)
    xyz = struct.unpack_from("<3f", header, 0x50)
    if not all(math.isfinite(v) and abs(v) < 1e7 for v in xyz):
        raise ValueError("Invalid player coordinates")
    speech = reader.read(actor + 0x6BC, 0x110)
    if struct.unpack_from("<I", speech)[0] != actor:
        raise ValueError("Speech owner mismatch")
    body = string(speech[8:0x108], empty=True, multiline=True)
    tick = struct.unpack_from("<I", speech, 0x108)[0]
    channel = speech[0x10C]
    if (
        reader.read(actor, 0x30) != header[:0x30]
        or reader.read(actor + 0x3FD4, 32) != guild_raw
        or reader.read(actor + 0x6BC, 0x110) != speech
    ):
        raise ValueError("Player or message changed during read")
    speed_buff = None
    buff_revision = None
    buffs = None
    if guild.casefold() in ("espada", "espadaa"):
        try:
            if multiple_buffs:
                buffs = read_buff_observations(reader, actor)
                speed_buff, buff_revision = buffs["speed"]
            else:
                speed_buff, buff_revision = read_speed_observation(reader, actor)
        except (OSError, ValueError):
            # Keep the speech cursor intact; an unknown effect state blocks
            # gameplay until a consistent observation becomes available.
            pass
    if reader.read(actor, 0x30) != header[:0x30]:
        raise ValueError("Player changed during effect read")
    player = Player(actor, actor_id, name, guild, xyz, speed_buff, buff_revision=buff_revision, buffs=buffs)
    message = None
    if body and channel in (0, 7):
        message = Message(
            (actor, actor_id, tick, channel, body),
            name,
            body,
            "local" if channel == 0 else "whisper_in",
        )
    return Observation(player, message)


def read_speed_hint(reader, avatar):
    """Diagnostic only: current/last ability does not prove the configured binding."""
    skill = reader.read(avatar + 0x328, 0x24)
    record = struct.unpack_from("<I", skill, 0x10)[0]
    if not record:
        return None, None
    pointer(record)
    name = string(reader.read(record + 0x50, 32), empty=True)
    radius = struct.unpack("<f", reader.read(record + 0x208, 4))[0]
    if reader.read(avatar + 0x328, 0x24) != skill:
        raise ValueError("Ability changed during read")
    if (
        name.casefold() != "ускорение"
        or not math.isfinite(radius)
        or not 0 < radius < 10000
    ):
        return name, None
    return name, radius


def read_snapshot(reader, hotbar_row=1, hotbar_slot=5, binding_mode="hotbar"):
    state = read_state(reader)
    avatar = state.identity[1]
    manager = pointer(u32(reader, ACTORS_POINTER))
    vector = reader.read(manager + 0x10, 8)
    start, end = struct.unpack("<II", vector)
    if end < start or (end - start) % 4 or end - start > 4096 * 4:
        raise ValueError("Invalid nearby-player vector")
    addresses = ()
    if end != start:
        pointer(start)
        addresses = struct.unpack(
            f"<{(end - start) // 4}I", reader.read(start, end - start)
        )
    observations, skipped = [], 0
    for actor in dict.fromkeys(addresses):
        if not actor or actor == avatar:
            continue
        try:
            observations.append(read_player(reader, actor, True) if binding_mode == "spellbook" else read_player(reader, actor))
        except (OSError, ValueError, UnicodeError):
            skipped += 1
    skills = read_spellbook(reader) if binding_mode == "spellbook" else None
    hotbar = read_hotbar_slot(reader, hotbar_row, hotbar_slot) if skills is None else None
    if (
        u32(reader, AVATAR_POINTER) != avatar
        or u32(reader, ACTORS_POINTER) != manager
        or reader.read(manager + 0x10, 8) != vector
    ):
        raise ValueError("World changed during read")
    after = read_state(reader)
    if after.identity != state.identity or after.location != state.location:
        raise ValueError("Character or map changed during read")
    return Snapshot(
        (*state.identity, state.location.code),
        time.monotonic(),
        after.world_xyz,
        tuple(observations),
        hotbar.range_hint if hotbar else None,
        hotbar.name if hotbar else None,
        skipped,
        hotbar,
        skills,
    )


class SpeechCursor:
    def __init__(self):
        self.identity = None
        self.previous = {}
        self.when = None
        self.action_delay = 0.0

    def account_for_action(self, duration):
        # A synchronous action can take longer than the normal polling gap.
        # Preserve messages received during it; unrelated gaps still rebaseline.
        self.action_delay += max(0.0, duration)

    def update(self, sample):
        current = {
            (o.player.actor, o.player.actor_id, o.player.name): o.message
            for o in sample.observations
        }
        baseline = (
            sample.identity != self.identity
            or self.when is None
            or sample.when - self.when > 2 + self.action_delay
        )
        self.action_delay = 0.0
        result = []
        if not baseline:
            for owner, message in current.items():
                if (
                    owner in self.previous
                    and message
                    and message != self.previous[owner]
                ):
                    result.append(message)
        self.identity, self.previous, self.when = sample.identity, current, sample.when
        return result


class SnapshotChanged(ValueError):
    """A verified client changed during sampling; retry without losing requests."""


class Source:
    def __init__(self, character, hotbar_row=1, hotbar_slot=5, binding_mode="hotbar"):
        validate_hotbar_binding(hotbar_row, hotbar_slot)
        self.character = character
        self.hotbar_row, self.hotbar_slot = hotbar_row, hotbar_slot
        if binding_mode not in ("hotbar", "spellbook"):
            raise ValueError("Invalid binding mode")
        self.binding_mode = binding_mode
        self.reader = self.window = None
        self.target_effects = TargetEffects()

    def close(self):
        self.target_effects.close()
        if self.reader:
            self.reader.close()
        self.reader = self.window = None

    def attach(self):
        self.close()
        matches, errors = [], []
        for window in game_windows():
            reader = None
            try:
                reader = ClientReader(window.pid)
                verify_build(reader)
                state = read_state(reader)
                if state.identity[2].casefold() != self.character.casefold():
                    reader.close()
                    continue
                signatures = {**SIGNATURES, **(SPELLBOOK_SIGNATURES if self.binding_mode == "spellbook" else {})}
                for address, expected_hex in signatures.items():
                    expected = bytes.fromhex(expected_hex)
                    if reader.read(address, len(expected)) != expected:
                        raise ValueError(f"Unverified buffer layout at {address:#x}")
                matches.append((reader, window))
            except (OSError, ValueError, RuntimeError) as error:
                errors.append(f"PID {window.pid}: {error}")
                if reader:
                    reader.close()
        if len(matches) != 1:
            for reader, _ in matches:
                reader.close()
            if matches:
                raise ValueError(
                    f"Several clients contain {self.character}; ambiguous attachment"
                )
            raise ValueError(f"{self.character} not available. " + "; ".join(errors))
        self.reader, self.window = matches[0]

    def read(self):
        if not self.reader:
            self.attach()
        try:
            if window_process_id(self.window.handle) != self.reader.pid:
                raise ValueError("Game window changed")
            for attempt in range(3):
                try:
                    result = (read_snapshot(self.reader, self.hotbar_row, self.hotbar_slot, self.binding_mode)
                              if self.binding_mode == "spellbook" else read_snapshot(self.reader, self.hotbar_row, self.hotbar_slot))
                    break
                except ValueError as error:
                    if str(error) not in (
                        "World changed during read", "Character or map changed during read",
                        "Hotbar binding changed during read",
                        "Spellbook changed during read",
                    ):
                        raise
                    if attempt == 2:
                        raise SnapshotChanged(str(error)) from error
                    # Retry inconsistent reads only, never gameplay calls.
            if result.identity[2].casefold() != self.character.casefold():
                raise ValueError("Character changed")
            if getattr(result, "observations", ()):
                result = (self.target_effects.enrich(result, multiple_buffs=True) if self.binding_mode == "spellbook"
                          else self.target_effects.enrich(result))
            return result
        except SnapshotChanged:
            raise
        except (OSError, ValueError, RuntimeError):
            self.close()
            raise
