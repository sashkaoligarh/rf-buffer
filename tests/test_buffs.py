import json
from dataclasses import asdict, replace
from pathlib import Path
import unittest
from unittest.mock import patch

from rfbuffer.buffs import BUFFS, BY_ID, BuffRule, preset_rules, request_key
from rfbuffer.policy import Message, Player, Queue, Settings
from rfbuffer.action import prepare
from rfbuffer.source import Observation
from rfbuffer.spellbook import LearnedBuff
from test_action import source
from tools.generate_buff_catalog import render


def settings(**overrides):
    return Settings(binding_mode="spellbook", buffs=preset_rules(), **overrides)


def message(body="all", author="Guildie", tick=1):
    return Message((author, tick, body), author, body, "whisper_in")


def player(name="Guildie", **values):
    data = dict(actor=0x20000, actor_id=1, name=name, guild="Espada", xyz=(10, 0, 0),
                buffs={buff.id: (False, ()) for buff in BUFFS})
    return Player(**(data | values))


RANGES = {buff.id: 120 if buff.id == "dark_shield" else 165 for buff in BUFFS}


class BuffTests(unittest.TestCase):
    def test_native_whitelist_and_fingerprints_are_generated_from_same_catalog(self):
        self.assertEqual(Path("native/buff_catalog.h").read_text(), render())
        self.assertEqual(len({(b.code, b.kind) for b in BUFFS}), 7)

    def test_presets_match_both_languages_and_combined_requests(self):
        config = settings()
        for buff in BUFFS:
            self.assertIn(buff.name.casefold(), buff.keywords)
            for word in buff.keywords:
                with self.subTest(buff=buff.id, word=word):
                    self.assertEqual((buff.id,), config.requested_buffs(word.upper() + " pls"))
        self.assertEqual(set(config.requested_buffs("ВВ мощь тщ")), {"speed", "power", "dark_shield"})
        self.assertEqual(config.requested_buffs("баф Точность и Практичность"), ("accuracy", "efficiency"))
        self.assertEqual(config.requested_buffs("Wide Vision, Precision, Dark Shield"),
                         ("vision", "accuracy", "dark_shield"))

    def test_force_source_does_not_request_accuracy_by_contained_alias(self):
        config = settings()
        for body in ("Источник Силы", "источник плиз", "баф источник", "TEMPO", "force source"):
            with self.subTest(body=body):
                self.assertEqual(config.requested_buffs(body), ("force_source",))
        self.assertEqual(config.requested_buffs("источник и точн"), ("force_source", "accuracy"))
        self.assertEqual(config.requested_buffs("точн и источник"), ("force_source", "accuracy"))
        self.assertEqual(config.requested_buffs("источник точность источник"), ("force_source", "accuracy"))
        for rules in (tuple(r for r in config.buffs if r.id != "force_source"),
                      tuple(replace(r, enabled=False) if r.id == "force_source" else r for r in config.buffs)):
            previous = replace(config, buffs=rules)
            self.assertEqual(previous.requested_buffs("баф источник"), ())
            self.assertEqual(previous.requested_buffs("источник точн"), ("accuracy",))
            self.assertNotIn("force_source", previous.requested_buffs("all"))
        custom = replace(config, buffs=(BuffRule("force_source", keywords=("магия",)),
                                        BuffRule("accuracy", keywords=("магия",))))
        self.assertEqual(custom.requested_buffs("магия"), ("force_source", "accuracy"))

    def test_full_request_respects_enabled_set_and_word_boundaries(self):
        config = Settings(binding_mode="spellbook", buffs=(BuffRule("speed"), BuffRule("power", False), BuffRule("vision")))
        self.assertEqual(config.requested_buffs("BUFF pls"), ("speed", "vision"))
        self.assertEqual(config.requested_buffs("баф вв"), ("speed",))
        for word in ("small", "buffalo", "баффало", "debuff"):
            self.assertEqual(config.requested_buffs(word), ())
        self.assertEqual(replace(config, all_keywords=()).requested_buffs("all"), ())

    def test_settings_roundtrip_preserves_custom_words_and_legacy_binding(self):
        custom = Settings(binding_mode="spellbook", buffs=(BuffRule("power", keywords=("мойбаф",)),))
        self.assertEqual(Settings.from_mapping(json.loads(json.dumps(asdict(custom)))), custom)
        legacy = Settings.from_mapping({"character": "Caster", "keywords": ["custom"], "hotkey": "F2", "hotbar_slot": 2})
        self.assertEqual(legacy.binding_mode, "hotbar")
        self.assertEqual(legacy.requested_buffs("custom"), ("speed",))
        self.assertEqual(legacy.hotbar_slot, 2)
        for rules in ((BuffRule("power"),), (BuffRule("speed", False),), (BuffRule("speed"), BuffRule("speed"))):
            with self.assertRaises(ValueError):
                Settings(buffs=rules)

    def test_preview_rage_is_removed_without_losing_other_preferences(self):
        data = asdict(settings())
        data["buffs"] += ({"id": "rage", "enabled": True, "keywords": ["беш"]},)
        config = Settings.from_mapping(data)
        self.assertEqual(config, settings())
        self.assertEqual(config.requested_buffs("беш"), ())
        self.assertNotIn("rage", config.requested_buffs("all"))

    def test_full_request_and_spam_keep_independent_original_ttl(self):
        queue = Queue(settings())
        self.assertEqual(queue.add(message(), 0), "queued")
        self.assertEqual(len(queue.pending), 7)
        self.assertEqual(queue.add(message(tick=2), 5), "already_queued")
        self.assertEqual({r.received_at for r in queue.pending.values()}, {0})
        candidates = queue.candidates(20, [player()], (0, 0, 0), RANGES)
        self.assertEqual([status for _, status, _, _ in candidates], ["expired"] * 7)
        self.assertFalse(queue.pending)

    def test_full_set_is_not_silently_truncated_when_queue_is_full(self):
        queue = Queue(settings(max_queue=6))
        self.assertEqual(queue.add(message(), 0), "queue_full")
        self.assertFalse(queue.pending)

    def test_effect_and_attempt_budget_belong_to_one_buff_only(self):
        queue = Queue(settings())
        queue.add(message("вв мощь"), 0)
        speed = request_key("Guildie")
        power = request_key("Guildie", "power")
        baseline = {"source": "jastip_view", "actor": 0x20000, "actor_id": 1, "present": False, "revision": ()}
        queue.awaiting_effect(speed, 1, baseline)
        candidate = player(buffs={"speed": (True, (10,)), "power": (False, ())})
        states = {r.buff_id: state for r, state, _, _ in queue.candidates(3, [candidate], (0, 0, 0), RANGES)}
        self.assertEqual(states, {"speed": "effect_observed", "power": "eligible"})
        self.assertNotIn(speed, queue.pending)
        for now in (3, 5, 7):
            queue.awaiting_effect(power, now, baseline)
        self.assertEqual(queue.candidates(9, [candidate], (0, 0, 0), RANGES)[0][1], "attempts_exhausted")
        self.assertFalse(queue.pending)

    def test_unchanged_foreign_positive_does_not_finish_another_buff(self):
        queue = Queue(settings())
        queue.add(message("мощь"), 0)
        key = request_key("Guildie", "power")
        queue.awaiting_effect(key, 1, {"source": "jastip_view", "actor": 0x20000, "actor_id": 1,
                                      "present": True, "revision": (123,)})
        states = queue.candidates(3, [player(buffs={"speed": (True, (999,)), "power": (True, (123,))})], (0, 0, 0), RANGES)
        self.assertEqual(states[0][1], "eligible")

    def test_new_recipient_waits_for_rest_of_current_set_and_retries(self):
        queue = Queue(settings())
        queue.add(message(author="First"), 0)
        queue.awaiting_effect("first", 1)
        queue.add(message(author="Second"), 1)
        candidates = queue.candidates(3, [player("First"), player("Second")], (0, 0, 0), RANGES)
        self.assertEqual(candidates[0][0].author, "First")
        self.assertEqual({r.author for r, status, _, _ in candidates if status == "eligible"}, {"First"})
        self.assertTrue(all(status == "waiting_recipient" for r, status, _, _ in candidates if r.author == "Second"))

    def test_new_buffs_and_spam_do_not_extend_active_batch_or_jump_ahead(self):
        queue = Queue(settings())
        queue.add(message("вв точн", "First"), 0)
        queue.awaiting_effect("first", 1)
        queue.add(message("вв", "Second"), 1)
        old = queue.pending[request_key("First", "accuracy")]
        queue.add(message("вв точн мощь", "First", tick=2), 2)
        self.assertIs(queue.pending[old.key], old)
        self.assertNotEqual(queue.pending[request_key("First", "power")].batch_id, old.batch_id)
        people = [player("First", buff_source="target_client", buffs={
            "speed": (True, ()), "accuracy": (False, ()), "power": (False, ())}), player("Second")]
        candidates = queue.candidates(2, people, (0, 0, 0), RANGES)
        self.assertEqual([(r.author, r.buff_id) for r, state, _, _ in candidates if state == "eligible"],
                         [("First", "accuracy")])
        queue.consume(old.key)
        candidates = queue.candidates(3, people, (0, 0, 0), RANGES)
        self.assertEqual([(r.author, r.buff_id) for r, state, _, _ in candidates if state == "eligible"],
                         [("Second", "speed")])
        self.assertEqual(queue.pending[request_key("First", "power")].received_at, 2)

    def test_unavailable_batch_yields_but_return_does_not_interrupt_next_batch(self):
        for unavailable in ([], [player("First", xyz=(1000, 0, 0))],
                            [player("First", buffs={"speed": (None, None), "accuracy": (None, None)})]):
            with self.subTest(unavailable=unavailable):
                queue = Queue(settings())
                queue.add(message("вв точн", "First"), 0)
                queue.add(message("вв точн", "Second"), .1)
                queue.awaiting_effect("first", 1)
                candidates = queue.candidates(2, unavailable + [player("Second")], (0, 0, 0), RANGES)
                self.assertEqual({r.author for r, state, _, _ in candidates if state == "eligible"}, {"Second"})
                queue.awaiting_effect("second", 2)
                candidates = queue.candidates(3, [player("First"), player("Second")], (0, 0, 0), RANGES)
                self.assertEqual({r.author for r, state, _, _ in candidates if state == "eligible"}, {"Second"})
                self.assertEqual(queue.pending["first"].received_at, 0)

    def test_waiting_batch_keeps_its_turn_and_ttl_still_releases_it(self):
        queue = Queue(settings(request_ttl=3))
        queue.add(message("вв", "First"), 0)
        queue.awaiting_effect("first", 1)
        queue.add(message("вв", "Second"), 1)
        people = [player("First"), player("Second")]
        states = {r.author: state for r, state, _, _ in queue.candidates(1.5, people, (0, 0, 0), RANGES)}
        self.assertEqual(states, {"First": "waiting_effect", "Second": "waiting_recipient"})
        queue.add(message("вв", "First", tick=2), 2)
        queue.deferred("first", 2)
        states = {r.author: state for r, state, _, _ in queue.candidates(3, people, (0, 0, 0), RANGES)}
        self.assertEqual(states, {"First": "expired", "Second": "eligible"})
        self.assertEqual(queue.pending["second"].received_at, 1)

    def test_short_range_remainder_waits_without_blocking_other_recipient(self):
        queue = Queue(settings())
        queue.add(message("вв тщ", "First"), 0)
        queue.add(message("вв точн", "Second"), .1)
        first = player("First", xyz=(140, 0, 0), buff_source="target_client")
        candidates = queue.candidates(0, [first, player("Second")], (0, 0, 0), RANGES)
        self.assertEqual([(r.author, r.buff_id) for r, state, _, _ in candidates if state == "eligible"],
                         [("First", "speed")])
        queue.awaiting_effect("first", 0)
        first = replace(first, buffs={"speed": (True, ()), "dark_shield": (False, ())})
        candidates = queue.candidates(1, [first, player("Second")], (0, 0, 0), RANGES)
        self.assertEqual({r.author for r, state, _, _ in candidates if state == "eligible"}, {"Second"})
        self.assertIn(request_key("First", "dark_shield"), queue.pending)
        queue.awaiting_effect("second", 1)
        candidates = queue.candidates(2, [replace(first, xyz=(100, 0, 0)), player("Second")], (0, 0, 0), RANGES)
        self.assertEqual({r.author for r, state, _, _ in candidates if state == "eligible"}, {"Second"})

    def test_own_effect_skip_unknown_state_and_unlearned_are_per_buff(self):
        queue = Queue(settings())
        queue.add(message("вв мощь точн"), 0)
        p = player(buff_source="target_client", buffs={"speed": (True, ()), "power": (None, None), "accuracy": (False, ())})
        available = {k: v for k, v in RANGES.items() if k != "accuracy"}
        states = {r.buff_id: state for r, state, _, _ in queue.candidates(1, [p], (0, 0, 0), available)}
        self.assertEqual(states, {"speed": "already_buffed", "power": "buff_state_unknown", "accuracy": "skill_unavailable"})
        self.assertEqual(list(queue.pending), [request_key("Guildie", "power")])

    def test_preflight_binds_catalog_ability_and_map_without_a_hotbar(self):
        game = source()
        game.binding_mode = "spellbook"
        sample = game.read.return_value
        p = replace(sample.observations[0].player, buffs={b.id: (False, ()) for b in BUFFS})
        skills = {b.id: LearnedBuff(b.id, 0x80000, 0x90000 + b.native_id * 0x100, 0xa0000, RANGES[b.id]) for b in BUFFS}
        game.read.return_value = replace(sample, hotbar=None, skills=skills, observations=(Observation(p, None),))
        for buff in BUFFS:
            with self.subTest(buff=buff.id), patch("rfbuffer.action.u32", return_value=88):
                command, report = prepare(game, "oligarh", buff.id)
                self.assertEqual((command.buffId, command.bindingMode, command.buffSkill), (buff.native_id, 1, skills[buff.id].skill))
                self.assertEqual(command.mapCode, b"Map")
                self.assertEqual(report["skill"], buff.name)
                self.assertEqual(report["range_hint"], RANGES[buff.id])
                self.assertEqual(command.execute, 0)
        game.read.return_value = replace(game.read.return_value, observations=(Observation(replace(p, xyz=(130, 0, 0)), None),))
        with patch("rfbuffer.action.u32", return_value=88), self.assertRaisesRegex(ValueError, "outside"):
            prepare(game, "oligarh", "dark_shield")
        skills["accuracy"] = replace(skills["accuracy"], level=0)
        with self.assertRaises(ValueError):
            prepare(game, "oligarh", "accuracy")

