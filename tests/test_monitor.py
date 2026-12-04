import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rfbuffer.__main__ import monitor, write_status
from rfbuffer.policy import Message, Player, Settings
from rfbuffer.source import Observation, Snapshot, SnapshotChanged


class MonitorTests(unittest.TestCase):
    def run_sequence(self, samples, outcomes=None, durations=None, config=None):
        config = config or Settings()
        clock = [0.0]
        samples = iter(samples)
        outcomes = iter(outcomes or [])
        durations = iter(durations or [])
        calls = []
        reports = []
        source = Mock()
        executor = Mock(enabled=True, last_result=None, ready=True)

        def read():
            try:
                sample = next(samples)
            except StopIteration:
                raise KeyboardInterrupt
            if isinstance(sample, Exception):
                clock[0] += .2
                raise sample
            clock[0] = sample.when
            return sample

        def attempt(name, buff_id="speed"):
            calls.append((clock[0], name, buff_id) if config.binding_mode == "spellbook" else (clock[0], name))
            clock[0] += next(durations, 0)
            result = next(outcomes, {"result": "invoked_unconfirmed", "invoked": True,
                                     "cast_confirmed": False})
            if result.get("invoked") is None:
                executor.enabled = False
            executor.last_result = result
            return result

        source.read.side_effect = read
        executor.attempt.side_effect = attempt
        with tempfile.TemporaryDirectory() as directory:
            args = SimpleNamespace(output=Path(directory), seconds=0, once=False, cast=True)
            with (patch("rfbuffer.__main__.Source", return_value=source),
                  patch("rfbuffer.__main__.Executor", return_value=executor),
                  patch("rfbuffer.__main__.time.monotonic", side_effect=lambda: clock[0]),
                  patch("rfbuffer.__main__.time.sleep"),
                  patch("rfbuffer.__main__.write_status", side_effect=lambda path, report: reports.append(report)),
                  patch("rfbuffer.__main__.sys.stdout")):
                self.assertEqual(monitor(args, config), 0)
        source.close.assert_called_once()
        return calls, reports

    def sample(self, when, first_tick=1, second_tick=1, first_buff=False, second_buff=False):
        observations = tuple(Observation(
            Player(0x20000 + i * 0x10000, i + 1, name, "Espada", (1, 2, 3), buff, buff_source="target_client"),
            Message((tick,), name, "вв", channel))
            for i, (name, tick, buff, channel) in enumerate((
                ("First", first_tick, first_buff, "local"),
                ("Second", second_tick, second_buff, "whisper_in"))))
        return Snapshot((1, 0x40000, "JASTIP", "Map"), when, (0, 0, 0), observations, 165, "Ускорение")

    def test_request_during_another_cast_waits_and_retries_until_effect(self):
        calls, reports = self.run_sequence([
            self.sample(1), self.sample(2, first_tick=2),
            self.sample(2.4, 2, 2),
            self.sample(3, 2, 2, True),  # First effect; Second's first invocation is rejected by game.
            self.sample(3.5, 2, 2, True),
            self.sample(4, 2, 2, True),  # Same Second request retries, no new chat required.
            self.sample(4.4, 2, 2, True, True),
            self.sample(5, 2, 2, False, False),  # Removed effects must not replay old requests.
        ])
        self.assertEqual(calls, [(2, "First"), (3, "Second"), (4, "Second")])
        self.assertFalse(reports[-1]["pending"])
        self.assertFalse(reports[-1]["last_action"]["cast_confirmed"])

    def test_full_sets_finish_one_recipient_before_next_and_skip_unlearned(self):
        from rfbuffer.buffs import BUFFS, preset_rules
        from rfbuffer.spellbook import LearnedBuff
        skills = {b.id: LearnedBuff(b.id, 0x50000, 0x60000, 0x70000,
                                    120 if b.kind == 2 else 165,
                                    0 if b.id in ("accuracy", "efficiency") else 1) for b in BUFFS}
        samples = []
        learned = ("speed", "force_source", "power", "vision", "dark_shield")
        for when in range(1, 14):
            sample = self.sample(when, 1 if when == 1 else 2, 1 if when == 1 else 2)
            observations = tuple(replace(o, message=replace(o.message, body="all"),
                                         player=replace(o.player, buffs={b.id: (
                                             b.id in learned and when >= 3 + i * len(learned) + learned.index(b.id),
                                             ()) for b in BUFFS}))
                                 for i, o in enumerate(sample.observations))
            samples.append(replace(sample, hotbar=None, skills=skills, observations=observations))
        calls, reports = self.run_sequence(samples, config=Settings(binding_mode="spellbook", buffs=preset_rules()))
        self.assertEqual(calls, [(2 + i * len(learned) + j, name, buff)
                                for i, name in enumerate(("First", "Second")) for j, buff in enumerate(learned)])
        self.assertFalse(reports[-1]["pending"])
        self.assertTrue(any(p["status"] == "skill_unavailable" for report in reports for p in report.get("pending", [])))
        self.assertTrue(any(p["buff_id"] == "dark_shield" for report in reports for p in report.get("pending", [])))

    def test_second_recipient_waits_for_first_recipients_accuracy_and_retries(self):
        from rfbuffer.buffs import BuffRule
        from rfbuffer.spellbook import LearnedBuff

        config = Settings(binding_mode="spellbook", buffs=(
            BuffRule("speed"), BuffRule("accuracy", keywords=("точность", "тч"))))
        self.assertEqual(config.requested_buffs("вв тч"), ("speed", "accuracy"))
        skills = {key: LearnedBuff(key, 0x50000, 0x60000, 0x70000, 165, 7)
                  for key in ("speed", "accuracy")}
        for source in ("target_client", "jastip_view"):
            with self.subTest(source=source):
                samples = []
                for when in (1, 2, 2.4, 3, 3.4, 4, 4.4, 5, 5.4, 6, 7, 8):
                    sample = self.sample(when, 2 if when >= 2 else 1,
                                         2 if when >= 2.4 else 1)
                    observations = []
                    for i, observation in enumerate(sample.observations):
                        speed = (2.4 if i == 0 else 7) <= when < 8
                        accuracy = i == 0 and 6 <= when < 8
                        observations.append(replace(
                            observation,
                            message=replace(observation.message, body="вв тч" if i == 0 else "вв"),
                            player=replace(observation.player, buff_source=source, buffs={
                                "speed": (speed, (100,) if speed else ()),
                                "accuracy": (accuracy, (200,) if accuracy else ()),
                            })))
                    samples.append(replace(sample, hotbar=None, skills=skills,
                                           observations=tuple(observations)))
                outcomes = []
                for index in (0, 0, None, 0, 1):
                    if index is None:
                        outcomes.append({"result": "client_cooldown", "invoked": False,
                                         "cast_confirmed": False})
                    else:
                        outcomes.append({"result": "invoked_unconfirmed", "invoked": True,
                                         "cast_confirmed": False, "effect_baseline": {
                                             "source": source, "actor": 0x20000 + index * 0x10000,
                                             "actor_id": index + 1, "present": False, "revision": (),
                                         }})
                calls, reports = self.run_sequence(samples, outcomes=outcomes, config=config)
                self.assertEqual(calls, [(2, "First", "speed"), (3, "First", "accuracy"),
                                         (4, "First", "accuracy"), (5, "First", "accuracy"),
                                         (6, "Second", "speed")])
                self.assertTrue(any(p["name"] == "First" and p["buff_id"] == "accuracy"
                                    and p["status"] == "effect_observed"
                                    for report in reports for p in report.get("pending", [])))
                self.assertFalse(reports[-1]["pending"])
                self.assertTrue(reports[-2]["casting_enabled"])

    def test_foreign_stale_positive_waits_for_refresh_and_does_not_block_new_request(self):
        samples = []
        for when, tick, stamp in ((1,1,100),(2,2,100),(2.5,2,100),(3,2,100),
                                  (3.5,2,101),(4,2,101),(52,2,101),(53,3,101),(54,3,102),(55,3,102)):
            sample = self.sample(when, first_tick=tick)
            observation = sample.observations[0]
            remote = replace(observation.player, speed_buff=True, buff_source="jastip_view", buff_revision=(stamp,))
            samples.append(replace(sample, observations=(replace(observation,player=remote),sample.observations[1])))
        outcomes = [{"result":"invoked_unconfirmed","invoked":True,"cast_confirmed":False,
                     "effect_baseline":{"source":"jastip_view","actor_id":1,"actor":0x20000,
                                        "present":True,"revision":(stamp,)}} for stamp in (100,100,101)]
        calls, reports = self.run_sequence(samples, outcomes)
        self.assertEqual(calls, [(2,"First"),(3,"First"),(53,"First")])
        self.assertFalse(reports[-1]["pending"])
        self.assertFalse(reports[-1]["last_action"]["cast_confirmed"])

    def test_slow_action_does_not_rebaseline_away_next_players_request(self):
        calls, _ = self.run_sequence([
            self.sample(1), self.sample(2, first_tick=2),
            self.sample(5.2, 2, 2, True),  # Request arrived during a 3-second call.
            self.sample(6, 2, 2, True),
            self.sample(7, 2, 2, True, True),
        ], durations=[3])
        self.assertEqual(calls, [(2, "First"), (6, "Second")])

    def test_transient_snapshot_failure_keeps_waiting_requests_and_rate_limit(self):
        calls, reports = self.run_sequence([
            self.sample(1), self.sample(2,2,2),
            SnapshotChanged("World changed during read"),
            self.sample(2.4,2,2,True), self.sample(3,2,2,True),
            self.sample(4,2,2,True,True), self.sample(5,2,2),
        ])
        self.assertEqual(calls, [(2,"First"),(3,"Second")])
        self.assertTrue(any(r["mode"]=="waiting" and not r["casting_enabled"] for r in reports))
        self.assertFalse(reports[-1]["pending"])

    def test_real_read_failure_still_discards_old_queue_and_chat(self):
        calls, _ = self.run_sequence([
            self.sample(1),self.sample(2,2,2),OSError("process exited"),
            self.sample(6,2,2),self.sample(7,2,2),
        ])
        self.assertEqual(calls,[(2,"First")])

    def test_map_change_after_transient_read_still_discards_old_queue(self):
        samples=[self.sample(1),self.sample(2,2,2),SnapshotChanged("Character or map changed during read")]
        samples += [replace(self.sample(t,2,2),identity=(1,0x40000,"JASTIP","OtherMap")) for t in (3,4)]
        calls,_=self.run_sequence(samples)
        self.assertEqual(calls,[(2,"First")])

    def test_new_recipient_waits_for_current_request_retries(self):
        calls,_=self.run_sequence([
            self.sample(1),self.sample(2,first_tick=2),self.sample(2.4,2,2),
            self.sample(3,2,2),self.sample(4,2,2),self.sample(5,2,2,True),
        ])
        self.assertEqual(calls,[(2,"First"),(3,"First"),(4,"First"),(5,"Second")])

    def test_burst_of_twelve_completed_requests_preserves_fifo(self):
        samples=[]
        for when in range(1,15):
            observations=tuple(Observation(
                Player(0x20000+i*0x1000,i,f"Player{i}","Espadaa",(1,2,3),when >= 3+i,
                       buff_source="target_client"),
                Message((1 if when==1 else 2,),f"Player{i}","вв","local")) for i in range(12))
            samples.append(replace(self.sample(when),observations=observations))
        calls,_=self.run_sequence(samples)
        self.assertEqual([name for _,name in calls[:12]],[f"Player{i}" for i in range(12)])
        self.assertTrue(all(b[0]-a[0]>=1 for a,b in zip(calls,calls[1:])))

    def test_simultaneous_requests_finish_in_fifo_order_with_three_attempt_limit(self):
        calls, reports = self.run_sequence([self.sample(1)] + [
            self.sample(t, 2, 2) for t in range(2, 9)])
        self.assertEqual(calls, [(2, "First"), (3, "First"), (4, "First"),
                                 (5, "Second"), (6, "Second"), (7, "Second")])
        self.assertTrue(all(b[0] - a[0] >= 1 for a, b in zip(calls, calls[1:])))
        self.assertEqual(reports[-1]["pending"][0]["status"], "attempts_exhausted")

    def test_busy_keeps_request_and_unknown_effect_does_not_dispatch(self):
        calls, _ = self.run_sequence([
            self.sample(1), self.sample(2, first_tick=2),
            self.sample(3, 2, first_buff=None),
            self.sample(4, 2), self.sample(5, 2, first_buff=True),
        ], outcomes=[{"result": "busy", "invoked": False, "cast_confirmed": False}])
        self.assertEqual(calls, [(2, "First"), (4, "First")])

    def test_live_cooldown_refusals_do_not_spend_invocation_budget(self):
        samples = [self.sample(1)] + [self.sample(t, first_tick=2) for t in range(2, 9)]
        samples += [self.sample(9, first_tick=2, first_buff=True), self.sample(10, first_tick=2)]
        calls, reports = self.run_sequence(samples, outcomes=[
            {"result": "client_cooldown", "invoked": False, "cast_confirmed": False}] * 6 + [
            {"result": "invoked_unconfirmed", "invoked": True, "cast_confirmed": False}])
        self.assertEqual(calls, [(t, "First") for t in range(2, 9)])
        self.assertFalse(reports[-1]["pending"])
        self.assertTrue(reports[-2]["casting_enabled"])
        self.assertFalse(any(p["status"] == "attempts_exhausted" for r in reports for p in r.get("pending", [])))
        self.assertTrue(any(p["status"] == "effect_observed" for r in reports for p in r.get("pending", [])))

    def test_expired_command_without_invocation_keeps_request_for_fresh_preflight(self):
        calls, reports = self.run_sequence([
            self.sample(1), self.sample(2, first_tick=2), self.sample(8, first_tick=2),
            self.sample(8.5, first_tick=2), self.sample(9, first_tick=2),
            self.sample(9.5, first_tick=2, first_buff=True), self.sample(10, first_tick=2),
        ], durations=[6], outcomes=[
            {"result": "expired", "invoked": False, "foreground_unchanged": False,
             "cast_confirmed": False},
            {"result": "invoked_unconfirmed", "invoked": True, "cast_confirmed": False},
        ])
        self.assertEqual(calls, [(2, "First"), (9, "First")])
        self.assertTrue(reports[-2]["casting_enabled"])
        self.assertFalse(reports[-1]["pending"])

    def test_loader_startup_keeps_polling_and_does_not_spend_cast_attempts(self):
        calls, reports = self.run_sequence([
            self.sample(1), *[self.sample(t, first_tick=2) for t in range(2, 7)],
            self.sample(6.5, first_tick=2, first_buff=True), self.sample(7, first_tick=2),
        ], outcomes=[{"result": "loader_starting", "invoked": False, "cast_confirmed": False}] * 4 + [
            {"result": "invoked_unconfirmed", "invoked": True, "cast_confirmed": False}])
        self.assertEqual(calls, [(t, "First") for t in range(2, 7)])
        self.assertFalse(reports[-1]["pending"])

    def test_uncertain_call_is_never_retried_and_blocks_other_calls(self):
        calls, reports = self.run_sequence([self.sample(1)] + [
            self.sample(t, 2, 2) for t in range(2, 6)], outcomes=[
                {"result": "transport_uncertain", "invoked": None, "cast_confirmed": False}])
        self.assertEqual(calls, [(2, "First")])
        self.assertFalse(reports[-1]["casting_enabled"])

    def test_status_write_failures_do_not_stop_or_replay_actions(self):
        for permanently_locked in (False, True):
            with self.subTest(permanently_locked=permanently_locked):
                player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False, buff_source="target_client")
                samples = [Snapshot(
                    (1, 0x30000, "JASTIP", "Map"), when, (0, 0, 0),
                    (Observation(replace(player, speed_buff=when >= 3), Message((tick,), "Guildie", "вв", "local")),),
                    165, "Ускорение") for when, tick in ((1, 1), (2, 2), (3, 2), (4, 2))]
                source = Mock()
                source.read.side_effect = samples
                executor = Mock(enabled=True, ready=True)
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
        calls, reports = self.run_sequence([
            self.sample(1), self.sample(2, first_tick=2),
            self.sample(2.5, 2, first_buff=True),
            self.sample(2.7, 3), self.sample(2.99, 3), self.sample(3, 3),
            self.sample(3.2, 3, first_buff=True), self.sample(4, 3),
        ])
        self.assertEqual(calls, [(2, "First"), (3, "First")])
        self.assertEqual(reports[-1]["pending"], [])
        self.assertFalse(reports[-1]["last_action"]["cast_confirmed"])

    def test_new_whisper_executes_once_and_repeat_is_not_confirmed(self):
        player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False, buff_source="target_client")
        samples = [Snapshot(
            (1, 0x30000, "JASTIP", "Map"), when, (0, 0, 0),
            (Observation(player, Message((tick,), "Guildie", "ВВ", "whisper_in")),),
            165, "Ускорение") for when, tick in ((1, 1), (2, 2), (2.2, 3))]
        source = Mock()
        source.read.side_effect = samples
        executor = Mock(enabled=True, ready=True)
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
        player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False, buff_source="target_client")
        samples = [Snapshot(
            (1, 0x30000, "JASTIP", "Map"), when, (0, 0, 0),
            (Observation(player, Message((tick,), "Guildie", "вв", "local")),),
            165, "Ускорение") for when, tick in ((1, 1), (1.2, 2), (2, 2), (3, 2))]
        source = Mock()
        source.read.side_effect = samples
        executor = Mock(enabled=True, ready=True)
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
        player = Player(0x20000, 1, "Guildie", "Espada", (1, 2, 3), False, buff_source="target_client")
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
