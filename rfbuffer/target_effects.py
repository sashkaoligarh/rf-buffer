"""Prefer a recipient's verified local client over another client's partial view."""

from dataclasses import replace
import time

from .client import AVATAR_POINTER, ClientReader, read_state, u32, verify_build
from .effect_layout import SIGNATURES
from .effects import read_speed_buff, read_buff_observations
from .buffs import BY_ID
from .windows import game_windows, window_process_id


class TargetEffects:
    def __init__(self):
        self.clients = {}
        self.refresh_at = 0

    def close(self):
        for reader, _, _ in self.clients.values():
            reader.close()
        self.clients.clear()
        self.refresh_at = 0

    def refresh(self, caster_pid):
        now = time.monotonic()
        if now < self.refresh_at:
            return
        self.refresh_at = now + 1
        windows = {w.pid: w for w in game_windows() if w.pid != caster_pid}
        for pid in list(self.clients):
            if pid not in windows or self.clients[pid][1] != windows[pid]:
                self.clients.pop(pid)[0].close()
        for pid, window in windows.items():
            if pid in self.clients:
                continue
            reader = None
            try:
                reader = ClientReader(pid)
                verify_build(reader)
                for address, expected in SIGNATURES.items():
                    code = bytes.fromhex(expected)
                    if reader.read(address, len(code)) != code:
                        raise ValueError("Unverified recipient effect layout")
                state = read_state(reader)
                self.clients[pid] = (reader, window, state.identity[2].casefold())
            except (OSError, ValueError, RuntimeError):
                if reader:
                    reader.close()

    def enrich(self, sample, multiple_buffs=False):
        try:
            self.refresh(sample.identity[0])
        except (OSError, ValueError, RuntimeError):
            # Existing clients must still be revalidated below; never use a
            # cached positive/negative buff observation.
            pass
        by_name = {}
        for pid, (reader, window, last_name) in list(self.clients.items()):
            try:
                if window_process_id(window.handle) != pid:
                    raise ValueError("Recipient window changed")
                state = read_state(reader)
                name = state.identity[2].casefold()
                self.clients[pid] = (reader, window, name)
                by_name.setdefault(name, []).append((reader, state))
            except (OSError, ValueError, RuntimeError):
                by_name.setdefault(last_name, []).append((reader, None))
        observations = []
        for observation in sample.observations:
            player = observation.player
            matches = by_name.get(player.name.casefold(), [])
            if matches and player.guild.casefold() in ("espada", "espadaa"):
                present, pid, avatar = None, 0, 0
                buffs = {key: (None, None) for key in BY_ID} if multiple_buffs else None
                if len(matches) == 1:
                    reader, state = matches[0]
                    try:
                        if state is None or state.location.code != sample.identity[-1]:
                            raise ValueError("Recipient is transitioning between maps")
                        avatar = state.identity[1]
                        if u32(reader, avatar + 8) != player.actor_id:
                            raise ValueError("Recipient actor identity changed")
                        if multiple_buffs:
                            buffs = read_buff_observations(reader, avatar, revision=False)
                            present = buffs["speed"][0]
                        else:
                            present = read_speed_buff(reader, avatar)
                        after = read_state(reader)
                        if (after.identity != state.identity
                                or after.location != state.location
                                or u32(reader, AVATAR_POINTER) != avatar
                                or u32(reader, avatar + 8) != player.actor_id):
                            raise ValueError("Recipient changed during effect read")
                        pid = reader.pid
                    except (OSError, ValueError, RuntimeError):
                        present, pid, avatar = None, 0, 0
                        buffs = {key: (None, None) for key in BY_ID} if multiple_buffs else None
                player = replace(player, speed_buff=present, buff_source="target_client",
                                 buff_pid=pid, buff_avatar=avatar, buff_revision=None, buffs=buffs)
                observation = replace(observation, player=player)
            observations.append(observation)
        return replace(sample, observations=tuple(observations))
