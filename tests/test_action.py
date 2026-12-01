import ctypes
from dataclasses import replace
import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from rfbuffer.action import Action, Executor, prepare
from rfbuffer.policy import Player
from rfbuffer.source import HotbarSlot, Observation, Snapshot


def source(*, character="JASTIP", guild="Espada", distance=50, row=1, speed=True, duplicate=False, speed_buff=False,
           buff_source="target_client"):
    player = Player(0x20000, 77, "oligarh", guild, (distance, 0, 0), speed_buff,
                    buff_source=buff_source, buff_pid=23, buff_avatar=0x50000)
    observations = (Observation(player, None),) * (2 if duplicate else 1)
    snapshot = Snapshot((1, 0x30000, character, "Map"), 1, (0, 0, 0), observations,
        165, "Ускорение", hotbar=HotbarSlot(row, "Ускорение", speed, 165, "speed"))
    return SimpleNamespace(character="JASTIP", hotbar_row=1, hotbar_slot=5,
                           read=Mock(return_value=snapshot), reader=Mock())


class ActionTests(unittest.TestCase):
    def test_switch_between_other_windows_does_not_disable_background_caster(self):
        game = source()
        game.window = Mock()
        outcome = {"transport_returncode": 0, "phase": 2, "callback_matches": True,
                   "foreground_unchanged": False, "caster_was_foreground": False,
                   "caster_is_foreground": False, "result": "invoked_unconfirmed",
                   "invoked": True, "cast_confirmed": False}
        for change, enabled in (({}, True), ({"caster_is_foreground": True}, False),
                                ({"phase": 1}, False), ({"callback_matches": False}, False),
                                ({"transport_returncode": 6}, False), ({"result": "call_fault"}, False)):
            with self.subTest(change=change):
                executor = Executor(game)
                with (patch("rfbuffer.action.prepare", return_value=(Action(), {})),
                      patch("rfbuffer.action.dispatch", return_value={**outcome, **change})):
                    result = executor.attempt("oligarh")
                self.assertEqual(executor.enabled, enabled)
                self.assertFalse(result["foreground_unchanged"])
                self.assertFalse(result["cast_confirmed"])

    def test_completed_refusal_survives_unrelated_foreground_change(self):
        game = source()
        game.window = Mock()
        for refusal in ("expired", "busy", "client_cooldown", "wrong_skill", "out_of_range", "target_state_unavailable"):
            with self.subTest(refusal=refusal):
                executor = Executor(game)
                outcome = {"transport_returncode": 0, "phase": 2, "callback_matches": True,
                           "foreground_unchanged": False, "result": refusal,
                           "invoked": False, "cast_confirmed": False}
                with (patch("rfbuffer.action.prepare", return_value=(Action(), {})),
                      patch("rfbuffer.action.dispatch", return_value=outcome),
                      patch("rfbuffer.action.time.monotonic", side_effect=[100, 101])):
                    first = executor.attempt("oligarh")
                    self.assertTrue(executor.enabled)
                    second = executor.attempt("oligarh")
                self.assertFalse(first["invoked"])
                self.assertFalse(second["invoked"])
                self.assertFalse(first["foreground_unchanged"])

    def test_foreground_change_or_fault_still_stops_possible_or_uncertain_calls(self):
        game = source()
        game.window = Mock()
        base = {"transport_returncode": 0, "phase": 2, "callback_matches": True,
                "foreground_unchanged": False, "result": "expired", "invoked": False,
                "cast_confirmed": False}
        for changes in ({"result": "invoked_unconfirmed", "invoked": True},
                        {"transport_returncode": 6}, {"phase": 1}, {"callback_matches": False},
                        {"result": "read_fault"}, {"result": "call_fault"},
                        {"result": "layout_mismatch"}, {"result": "unknown"},
                        {"result": "pending"}, {"result": "validated_only"}):
            with self.subTest(changes=changes):
                executor = Executor(game)
                with (patch("rfbuffer.action.prepare", return_value=(Action(), {})),
                      patch("rfbuffer.action.dispatch", return_value={**base, **changes}) as dispatch):
                    outcome = executor.attempt("oligarh")
                    self.assertFalse(executor.enabled)
                    self.assertTrue(outcome["executor_stop_reason"])
                    with self.assertRaises(RuntimeError):
                        executor.attempt("oligarh")
                dispatch.assert_called_once()

    def test_stale_foreign_buff_does_not_veto_explicit_request(self):
        game = source(speed_buff=True, buff_source="jastip_view")
        game.window = Mock()
        executor = Executor(game)
        outcome = {"transport_returncode":0,"phase":2,"callback_matches":True,
                   "foreground_unchanged":True,"result":"invoked_unconfirmed",
                   "invoked":True,"cast_confirmed":False}
        with (patch("rfbuffer.action.u32", return_value=88),
              patch("rfbuffer.action.dispatch", return_value=outcome) as dispatch):
            result = executor.attempt("oligarh")
        self.assertTrue(result["invoked"])
        self.assertFalse(result["cast_confirmed"])
        request = dispatch.call_args.args[1]
        self.assertEqual((request.buffPid,request.buffAvatar),(0,0))
        self.assertEqual(result["effect_baseline"], {"source":"jastip_view","actor_id":77,"actor":0x20000,
                                                   "present":True,"revision":None})

    def test_recipient_client_identity_is_bound_to_native_request(self):
        game = source()
        sample = game.read.return_value
        player = replace(sample.observations[0].player, buff_source="target_client",
                         buff_pid=23, buff_avatar=0x50000)
        game.read.return_value = replace(sample, observations=(Observation(player, None),))
        with patch("rfbuffer.action.u32", return_value=88):
            request, report = prepare(game, "oligarh")
        self.assertEqual((request.buffPid, request.buffAvatar, request.targetId), (23, 0x50000, 77))
        self.assertEqual(report["speed_buff_source"], "target_client")
        game.read.return_value = replace(sample, observations=(
            Observation(replace(player, buff_pid=0), None),))
        with patch("rfbuffer.action.u32", return_value=88), self.assertRaises(ValueError):
            prepare(game, "oligarh")

    def test_buff_appearing_before_preflight_skips_dispatch(self):
        executor = Executor(source(speed_buff=True))
        with (patch("rfbuffer.action.u32", return_value=88),
              patch("rfbuffer.action.dispatch") as dispatch):
            result = executor.attempt("oligarh")
        self.assertEqual(result["result"], "already_buffed")
        self.assertFalse(result["invoked"])
        self.assertFalse(result["cast_confirmed"])
        self.assertTrue(executor.enabled)
        dispatch.assert_not_called()

    def test_ipc_layout_and_preparation_do_not_enable_execution(self):
        self.assertEqual(ctypes.sizeof(Action), 184)
        with patch("rfbuffer.action.u32", return_value=88):
            request, report = prepare(source(), "OLIGARH")
        self.assertEqual((request.avatarId, request.targetId), (88, 77))
        self.assertEqual(request.targetName, b"oligarh")
        self.assertEqual(request.casterName, b"JASTIP")
        self.assertEqual((request.hotbarRow, request.hotbarSlot), (1, 5))
        self.assertEqual(request.execute, 0)
        self.assertFalse(report["cast_confirmed"])

    def test_selected_caster_is_bound_to_request_with_actual_case(self):
        game = source(character="ДругойБаффер")
        game.character = "другойбаффер"
        with patch("rfbuffer.action.u32", return_value=88):
            request, report = prepare(game, "oligarh")
        self.assertEqual(request.casterName, "ДругойБаффер".encode("cp1251"))
        self.assertEqual(report["character"], "ДругойБаффер")

    def test_nondefault_binding_is_bound_and_stale_slot_is_rejected(self):
        game = source(row=4)
        game.hotbar_row, game.hotbar_slot = 4, 9
        snapshot = game.read.return_value
        binding = replace(snapshot.hotbar, row=4, slot=9)
        game.read.return_value = replace(snapshot, hotbar=binding)
        with patch("rfbuffer.action.u32", return_value=88):
            request, report = prepare(game, "oligarh")
        self.assertEqual((request.hotbarRow, request.hotbarSlot), (4, 9))
        self.assertEqual((report["row"], report["slot"]), (4, 9))
        for changes in ({"slot": 5}, {"row": 1}, {"selected_row": 1}):
            game.read.return_value = replace(snapshot, hotbar=replace(binding, **changes))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                prepare(game, "oligarh")

    def test_preflight_refuses_wrong_identity_guild_slot_and_target(self):
        for overrides in ({"character": "oligarh"}, {"guild": "Espadax"},
            {"distance": 166}, {"distance": math.nan}, {"row": 2},
            {"speed": False}, {"duplicate": True}, {"speed_buff": None}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                prepare(source(**overrides), "oligarh")

    def test_absent_target_refused(self):
        with self.assertRaises(ValueError):
            prepare(source(), "absent")

    def test_submitted_attempt_is_rate_limited_without_claiming_confirmation(self):
        game = source()
        executor = Executor(game)
        outcome = {"transport_returncode": 0, "phase": 2, "callback_matches": True,
                   "foreground_unchanged": True, "result": "invoked_unconfirmed",
                   "invoked": True, "cast_confirmed": False}
        with (patch("rfbuffer.action.prepare", return_value=(Action(), {})),
              patch("rfbuffer.action.dispatch", return_value=outcome) as dispatch,
              patch("rfbuffer.action.time.monotonic", return_value=100)):
            game.window = Mock()
            first = executor.attempt("oligarh")
            second = executor.attempt("OLIGARH")
        self.assertFalse(first["cast_confirmed"])
        self.assertEqual(second["result"], "attempt_rate_limited")
        dispatch.assert_called_once()
        self.assertTrue(executor.enabled)

    def test_uncertain_call_latches_executor_off(self):
        import subprocess
        game = source()
        game.window = Mock()
        executor = Executor(game)
        with (patch("rfbuffer.action.prepare", return_value=(Action(), {})),
              patch("rfbuffer.action.dispatch", side_effect=subprocess.TimeoutExpired("loader", 8)) as dispatch):
            outcome = executor.attempt("oligarh")
            with self.assertRaises(RuntimeError):
                executor.attempt("oligarh")
        self.assertIsNone(outcome["invoked"])
        self.assertFalse(executor.enabled)
        self.assertFalse(outcome["cast_confirmed"])
        dispatch.assert_called_once()

    def test_another_attempt_allowed_after_one_second(self):
        game = source()
        game.window = Mock()
        executor = Executor(game)
        outcome = {"transport_returncode": 0, "phase": 2, "callback_matches": True,
                   "foreground_unchanged": True, "result": "invoked_unconfirmed",
                   "invoked": True, "cast_confirmed": False}
        with (patch("rfbuffer.action.prepare", return_value=(Action(), {})),
              patch("rfbuffer.action.dispatch", return_value=outcome) as dispatch,
              patch("rfbuffer.action.time.monotonic", side_effect=[100, 100, 100.99, 101, 101])):
            self.assertTrue(executor.attempt("oligarh")["invoked"])
            self.assertEqual(executor.attempt("oligarh")["result"], "attempt_rate_limited")
            self.assertTrue(executor.attempt("oligarh")["invoked"])
        self.assertEqual(dispatch.call_count, 2)


if __name__ == "__main__":
    unittest.main()
