import math
import unittest
from dataclasses import replace

from rfbuffer.policy import Message, Player, Queue, Settings


def msg(body="вв плиз", author="Guildie", channel="local", key=1):
    return Message((key,), author, body, channel)


def player(guild="Espada", x=10, name="Guildie", speed_buff=False):
    return Player(0x20000, 99, name, guild, (x, 0, 0), speed_buff, buff_source="target_client")


class PolicyTests(unittest.TestCase):
    def test_new_request_after_death_is_not_blocked_by_stale_foreign_speed(self):
        queue = Queue(Settings())
        remote = replace(player(speed_buff=True), buff_source="jastip_view", buff_revision=(100,))
        queue.add(msg(), 0)
        self.assertEqual(queue.candidates(0, [remote], (0, 0, 0), 165)[0][1], "eligible")
        queue.awaiting_effect("Guildie", 0, {"source": "jastip_view", "actor_id":99,"actor":0x20000,
                                          "present": True, "revision": (100,)})
        remote = replace(remote, buff_revision=(101,))
        self.assertEqual(queue.candidates(1, [remote], (0, 0, 0), 165)[0][1], "effect_observed")
        # Death elsewhere is not reported in JASTIP: same stale positive after 50s.
        self.assertEqual(queue.add(msg(key=2), 50), "queued")
        self.assertEqual(queue.candidates(50, [remote], (0, 0, 0), 165)[0][1], "eligible")
        self.assertFalse(queue.last_confirmed)

    def test_old_foreign_positive_is_not_new_effect_evidence(self):
        queue = Queue(Settings())
        remote = replace(player(speed_buff=True), buff_source="jastip_view", buff_revision=(100,))
        queue.add(msg(), 0)
        queue.awaiting_effect("Guildie", 1, {"source":"jastip_view", "actor_id":99,"actor":0x20000,
                                          "present":True, "revision":(100,)})
        self.assertEqual(queue.candidates(1.5, [remote], (0, 0, 0), 165)[0][1], "waiting_effect")
        self.assertEqual(queue.candidates(2, [remote], (0, 0, 0), 165)[0][1], "eligible")
        # Memory reuse / another actor cannot count as refresh of this recipient.
        other = replace(remote, actor_id=100, buff_revision=(101,))
        self.assertNotEqual(queue.candidates(2, [other], (0, 0, 0), 165)[0][1], "effect_observed")
        self.assertEqual(queue.candidates(2, [replace(remote, buff_revision=(101,))], (0, 0, 0), 165)[0][1], "effect_observed")

    def test_partial_effect_appearing_after_absence_completes_waiting_request(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        queue.awaiting_effect("Guildie", 1, {"source":"jastip_view", "actor_id":99,"actor":0x20000,
                                          "present":False, "revision":()})
        remote = replace(player(speed_buff=True), buff_source="jastip_view", buff_revision=(0,))
        self.assertEqual(queue.candidates(1.5, [remote], (0, 0, 0), 165)[0][1], "effect_observed")

    def test_invocation_waits_for_effect_and_does_not_replay_after_removal(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        queue.awaiting_effect("Guildie", 1)
        self.assertIn("guildie", queue.pending)
        self.assertEqual(queue.candidates(1.5, [player()], (0, 0, 0), 165)[0][1], "waiting_effect")
        self.assertEqual(queue.candidates(2, [player(speed_buff=True)], (0, 0, 0), 165)[0][1], "effect_observed")
        self.assertFalse(queue.pending)
        self.assertFalse(queue.attempts)
        self.assertFalse(queue.last_confirmed)
        self.assertEqual(queue.candidates(3, [player()], (0, 0, 0), 165), [])
        self.assertEqual(queue.add(msg(), 3), "already_processed")

    def test_unobserved_effect_retries_are_bounded_and_do_not_extend_ttl(self):
        queue = Queue(Settings(request_ttl=20))
        queue.add(msg(), 0)
        for when in (1, 2, 3):
            self.assertEqual(queue.candidates(when, [player()], (0, 0, 0), 165)[0][1], "eligible")
            queue.awaiting_effect("Guildie", when)
            self.assertEqual(queue.pending["guildie"].received_at, 0)
            self.assertEqual(queue.add(msg(key=when + 1), when), "already_queued")
        self.assertEqual(queue.candidates(3.9, [player()], (0, 0, 0), 165)[0][1], "waiting_effect")
        self.assertEqual(queue.candidates(4, [player()], (0, 0, 0), 165)[0][1], "attempts_exhausted")
        self.assertFalse(queue.pending)
        self.assertFalse(queue.attempts)
        self.assertEqual(queue.add(msg(), 4), "already_processed")

    def test_storage_rotation_does_not_change_batch_service_order(self):
        queue = Queue(Settings())
        for name in ("First", "Second", "Third"):
            queue.add(msg(author=name), 0)
        queue.awaiting_effect("First", 1)
        self.assertEqual(list(queue.pending), ["second", "third", "first"])
        states = {r.author: state for r, state, _, _ in queue.candidates(
            2, [player(name=name) for name in ("First", "Second", "Third")], (0, 0, 0), 165)}
        self.assertEqual(states, {"First": "eligible", "Second": "waiting_recipient", "Third": "waiting_recipient"})
        queue.consume("First")
        queue.deferred("Second", 2)
        self.assertEqual(list(queue.pending), ["third", "second"])
        self.assertEqual(queue.pending["second"].received_at, 0)

    def test_unknown_effect_and_expired_request_never_retry(self):
        queue = Queue(Settings(request_ttl=3))
        queue.add(msg(), 0)
        queue.awaiting_effect("Guildie", 1)
        self.assertEqual(queue.candidates(2, [player(speed_buff=None)], (0, 0, 0), 165)[0][1], "buff_state_unknown")
        self.assertEqual(queue.candidates(3, [player()], (0, 0, 0), 165)[0][1], "expired")
        self.assertFalse(queue.attempts)
        self.assertEqual(queue.add(msg(), 4), "already_processed")

    def test_present_buff_consumes_request_and_removal_needs_new_message(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        self.assertEqual(queue.candidates(0, [player(speed_buff=True)], (0, 0, 0), 165)[0][1], "already_buffed")
        self.assertFalse(queue.pending)
        self.assertFalse(queue.last_confirmed)
        self.assertEqual(queue.candidates(1, [player()], (0, 0, 0), 165), [])
        self.assertEqual(queue.add(msg(), 1), "already_processed")
        self.assertEqual(queue.add(msg(key=2), 1), "queued")
        self.assertEqual(queue.candidates(1, [player()], (0, 0, 0), 165)[0][1], "eligible")

    def test_unknown_buff_state_waits_for_readable_state(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        self.assertEqual(queue.candidates(0, [player(speed_buff=None)], (0, 0, 0), 165)[0][1], "buff_state_unknown")
        self.assertIn("guildie", queue.pending)
        self.assertEqual(queue.candidates(1, [player()], (0, 0, 0), 165)[0][1], "eligible")

    def test_substring_casefold_all_requested_words(self):
        config = Settings()
        for body in [
            "дай ВВ плиз",
            "можно УСКОРЕНИЕ?",
            "need VELO please",
            "gimme VeLoCiTy",
            "SPEED / VELO PLEASE",
            "speedy",
            "вввв",
            "dd",
            "DD pls",
            "мудщ",
            "дай МуДщ плиз",
        ]:
            with self.subTest(body=body):
                self.assertTrue(config.requested(body))
        for body in ["баффало", "++", "скорость", "привет", ""]:
            self.assertFalse(config.requested(body))

    def test_keywords_apply_to_body_only(self):
        self.assertEqual(
            Queue(Settings()).add(msg("привет", author="speed"), 0), "no_keyword"
        )

    def test_only_incoming_whisper_or_local_and_not_self(self):
        queue = Queue(Settings())
        for channel in ["guild", "party", "race", "whisper_out", "other"]:
            self.assertEqual(
                queue.add(msg(channel=channel), 0), "ignored_channel_or_self"
            )
        self.assertEqual(queue.add(msg(author="jastip"), 0), "ignored_channel_or_self")
        self.assertEqual(queue.add(msg(channel="whisper_in"), 0), "queued")

    def test_exact_guild_membership(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        request = queue.pending["guildie"]
        for guild in ("Espada", "ESPADAA"):
            self.assertEqual(
                queue.evaluate(request, [player(guild)], (0, 0, 0), 165)[0], "eligible"
            )
        for guild in ("EspadaX", "Espada & Espadaa", "", "Еspada", "Energy"):
            self.assertEqual(
                queue.evaluate(request, [player(guild)], (0, 0, 0), 165)[0],
                "wrong_guild",
            )

    def test_range_movement_and_expiry(self):
        queue = Queue(Settings(request_ttl=20))
        queue.add(msg(), 0)
        self.assertEqual(
            queue.candidates(1, [player(x=166)], (0, 0, 0), 165)[0][1], "out_of_range"
        )
        self.assertEqual(
            queue.candidates(2, [player(x=165)], (0, 0, 0), 165)[0][1], "eligible"
        )
        self.assertEqual(
            queue.candidates(20, [player()], (0, 0, 0), 165)[0][1], "expired"
        )
        self.assertFalse(queue.pending)

    def test_unknown_radius_nan_coordinates_and_duplicate_names(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        request = queue.pending["guildie"]
        self.assertEqual(
            queue.evaluate(request, [player()], (0, 0, 0), None)[0], "range_unverified"
        )
        self.assertEqual(
            queue.evaluate(request, [player(x=math.nan)], (0, 0, 0), 165)[0],
            "out_of_range",
        )
        self.assertEqual(
            queue.evaluate(request, [player(), player()], (0, 0, 0), 165)[0],
            "ambiguous_name",
        )
        self.assertEqual(queue.evaluate(request, [], (0, 0, 0), 165)[0], "not_visible")

    def test_attempt_is_not_confirmation(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        queue.attempted(1)
        self.assertIn("guildie", queue.pending)
        self.assertFalse(queue.last_confirmed)
        queue.confirmed("Guildie", 2)
        self.assertFalse(queue.pending)
        self.assertEqual(queue.add(msg(key=2), 2.5), "queued_waiting_repeat")
        self.assertEqual(queue.candidates(2.5, [player()], (0, 0, 0), 165)[0][1], "waiting_repeat_interval")
        self.assertEqual(queue.candidates(3, [player()], (0, 0, 0), 165)[0][1], "eligible")

    def test_fresh_request_during_cooldown_waits_and_is_not_discarded(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        queue.attempted(1, "Guildie")
        self.assertFalse(queue.pending)
        self.assertEqual(queue.add(msg(key=2), 1.5), "queued_waiting_repeat")
        self.assertEqual(queue.candidates(1.99, [player()], (0, 0, 0), 165)[0][1], "waiting_repeat_interval")
        self.assertEqual(queue.repeat_remaining("Guildie", 1.5), 0.5)
        self.assertFalse(queue.last_confirmed)
        self.assertEqual(queue.candidates(2, [player()], (0, 0, 0), 165)[0][1], "eligible")
        queue.attempted(2, "Guildie")
        self.assertFalse(queue.pending)
        self.assertFalse(queue.last_confirmed)

    def test_old_request_does_not_replay_after_short_cooldown(self):
        queue = Queue(Settings())
        queue.add(msg(), 0)
        queue.attempted(1, "Guildie")
        self.assertEqual(queue.candidates(5, [player()], (0, 0, 0), 165), [])
        self.assertEqual(queue.add(msg(), 5), "already_processed")
        self.assertEqual(queue.add(msg(key=2), 5), "queued")

    def test_cooldown_spam_does_not_extend_waiting_request_ttl(self):
        queue = Queue(Settings(repeat_interval=30))
        queue.add(msg(), 0)
        queue.attempted(1, "Guildie")
        queue.add(msg(key=2), 2)
        self.assertEqual(queue.add(msg(key=3), 21), "already_queued")
        self.assertEqual(queue.pending["guildie"].received_at, 2)
        self.assertEqual(queue.candidates(22, [player()], (0, 0, 0), 165)[0][1], "expired")

    def test_duplicate_requests_do_not_extend_ttl_or_overfill(self):
        queue = Queue(Settings(max_queue=1))
        queue.add(msg(), 0)
        self.assertEqual(queue.add(msg(key=2), 19), "already_queued")
        self.assertEqual(queue.add(msg(author="Other"), 19), "queue_full")
        self.assertEqual(queue.pending["guildie"].received_at, 0)
        queue.reset((1, 2, "JASTIP", "DifferentMap"))
        self.assertFalse(queue.pending)

    def test_invalid_configuration_rejected(self):
        for kwargs in [
            {"keywords": [""]},
            {"guilds": "Espada"},
            {"poll_interval": math.nan},
            {"request_ttl": -1},
            {"hotbar_row": 0},
            {"hotbar_row": 6},
            {"hotbar_row": True},
            {"hotbar_slot": 0},
            {"hotbar_slot": 11},
            {"hotbar_slot": 2.5},
            {"max_queue": True},
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Settings(**kwargs)


if __name__ == "__main__":
    unittest.main()
