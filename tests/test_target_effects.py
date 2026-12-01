from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from rfbuffer.effect_layout import SIGNATURES
from rfbuffer.buffs import BUFFS
from rfbuffer.policy import Player
from rfbuffer.source import Observation, Snapshot
from rfbuffer.target_effects import TargetEffects
from rfbuffer.windows import Window


def snapshot(present=True):
    player = Player(0x20000, 77, "oligarh", "Espada", (1, 2, 3), present)
    return Snapshot((1, 0x10000, "JASTIP", "resources"), 100, (0, 0, 0),
                    (Observation(player, None),), 165, "Ускорение")


def state(*, name="oligarh", avatar=0x30000, location="resources"):
    return SimpleNamespace(identity=(2, avatar, name), location=SimpleNamespace(code=location))


class TargetEffectTests(unittest.TestCase):
    def setUp(self):
        self.reader = Mock(pid=2)
        self.effects = TargetEffects()
        self.effects.clients = {2: (self.reader, Window(20, 2), "oligarh")}
        self.effects.refresh_at = float("inf")

    def observe(self, sample=None, *, present=False, states=None, actor_id=77, buffs=None):
        current = state()
        with (patch("rfbuffer.target_effects.window_process_id", return_value=2),
              patch("rfbuffer.target_effects.read_state", side_effect=states or [current, current]),
              patch("rfbuffer.target_effects.u32", side_effect=lambda reader, address: 0x30000 if address == 0x233B5F8 else actor_id),
              patch("rfbuffer.target_effects.read_speed_buff", return_value=present),
              patch("rfbuffer.target_effects.read_buff_observations", return_value=buffs)):
            return self.effects.enrich(sample or snapshot(), multiple_buffs=buffs is not None).observations[0].player

    def test_own_client_replaces_every_buff_independently(self):
        buffs = {b.id: (b.id in ("accuracy", "dark_shield"), ()) for b in BUFFS}
        player = self.observe(buffs=buffs)
        self.assertEqual(player.buffs, buffs)
        self.assertFalse(player.for_buff("speed").speed_buff)
        self.assertTrue(player.for_buff("accuracy").speed_buff)
        self.assertTrue(player.for_buff("dark_shield").speed_buff)
        self.assertEqual((player.buff_source, player.buff_pid, player.buff_avatar),
                         ("target_client", 2, 0x30000))

    def test_multibuff_identity_failure_clears_all_effects_and_binding(self):
        buffs = {b.id: (True, ()) for b in BUFFS}
        for options in ({"states": [state(location="other")]}, {"actor_id": 78},
                        {"states": [state(), state(avatar=0x40000)]}):
            with self.subTest(options=options):
                player = self.observe(buffs=buffs, **options)
                self.assertEqual(player.buff_source, "target_client")
                self.assertEqual((player.buff_pid, player.buff_avatar), (0, 0))
                self.assertEqual(player.buffs, {b.id: (None, None) for b in BUFFS})

    def test_recipient_absence_overrides_stale_positive_after_map_change(self):
        sample = snapshot(True)
        player = self.observe(sample, present=False)
        self.assertIs(player.speed_buff, False)
        self.assertEqual((player.buff_source, player.buff_pid, player.buff_avatar),
                         ("target_client", 2, 0x30000))
        self.assertIs(sample.observations[0].player.speed_buff, True)

    def test_recipient_positive_overrides_partial_negative(self):
        self.assertIs(self.observe(snapshot(False), present=True).speed_buff, True)

    def test_map_or_actor_mismatch_does_not_fall_back_to_stale_positive(self):
        for options in ({"states": [state(location="other")]}, {"actor_id": 78}):
            with self.subTest(options=options):
                player = self.observe(**options)
                self.assertIsNone(player.speed_buff)
                self.assertEqual(player.buff_pid, 0)

    def test_identity_changes_during_read_are_unknown(self):
        player = self.observe(states=[state(), state(avatar=0x40000)])
        self.assertIsNone(player.speed_buff)
        self.assertEqual(player.buff_avatar, 0)

    def test_unreadable_recipient_does_not_use_partial_view(self):
        with (patch("rfbuffer.target_effects.window_process_id", return_value=2),
              patch("rfbuffer.target_effects.read_state", side_effect=ValueError("transition"))):
            player = self.effects.enrich(snapshot()).observations[0].player
        self.assertIsNone(player.speed_buff)
        self.assertEqual(player.buff_source, "target_client")

    def test_duplicate_local_character_is_not_chosen(self):
        self.effects.clients[3] = (Mock(pid=3), Window(30, 3), "oligarh")
        with (patch("rfbuffer.target_effects.window_process_id", side_effect=[2, 3]),
              patch("rfbuffer.target_effects.read_state", return_value=state()),
              patch("rfbuffer.target_effects.read_speed_buff") as read):
            player = self.effects.enrich(snapshot()).observations[0].player
        self.assertIsNone(player.speed_buff)
        read.assert_not_called()

    def test_other_character_does_not_override_target(self):
        self.assertTrue(self.observe(states=[state(name="Other")]).speed_buff)

    def test_refresh_requires_build_and_effect_fingerprints(self):
        self.effects.close()
        reader = Mock(pid=2)
        reader.read.side_effect = lambda address, size: bytes.fromhex(SIGNATURES[address])
        with (patch("rfbuffer.target_effects.game_windows", return_value=[Window(20, 2)]),
              patch("rfbuffer.target_effects.ClientReader", return_value=reader),
              patch("rfbuffer.target_effects.verify_build") as verify,
              patch("rfbuffer.target_effects.read_state", return_value=state())):
            self.effects.refresh(1)
        verify.assert_called_once_with(reader)
        self.assertEqual(reader.read.call_count, len(SIGNATURES))
        self.assertIn(2, self.effects.clients)
        self.effects.close()
        reader.close.assert_called_once()

    def test_removed_window_closes_reader(self):
        self.effects.refresh_at = 0
        with patch("rfbuffer.target_effects.game_windows", return_value=[]):
            self.effects.refresh(1)
        self.reader.close.assert_called_once()
        self.assertFalse(self.effects.clients)


if __name__ == "__main__":
    unittest.main()
