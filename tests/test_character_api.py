import unittest
from collections import deque
from typing import get_args, get_type_hints

from noxapp.character_api import (AnimationPriority, Character, CharacterEvent, CHARACTER_API_VERSION,
                                  CompletionReason, LEGACY_CALLBACK_REASONS)


class MockCharacter(Character):
    def __init__(self):
        self.events = []
        self.closed = 0

    def attach(self, host, viewport_size):
        self.host, self.viewport_size = host, viewport_size

    def play(self, event):
        self.events.append(event)
        return event.name in {"idle", "thinking", "wave"}

    def set_expression(self, name, transition_ms=160):
        return name in {"happy", "confused"}

    def set_state(self, name):
        return name in {"idle", "listening", "thinking", "talking", "sleep"}

    def tick(self, monotonic_seconds):
        pass

    def paint(self, painter, viewport, monotonic_seconds):
        pass

    def shutdown(self):
        self.closed += 1


class CompletionContractProbe:
    """Small test oracle for the documented callback ordering; not a package implementation test."""

    def __init__(self):
        self.active = None
        self.ended = set()
        self.seen = []
        self.queue = deque()
        self.flushing = False

    def play(self, event):
        if self.active is not None:
            self.end(self.active, CompletionReason.INTERRUPTED)
        self.active = event

    def end(self, event, reason):
        identity = id(event)
        if identity in self.ended:
            return
        self.ended.add(identity)
        self.seen.append(event)
        if self.active is event:
            self.active = None
        self.queue.append((event, reason))
        if self.flushing:
            return
        self.flushing = True
        try:
            while self.queue:
                ended, why = self.queue.popleft()
                if ended.callback is not None and why in LEGACY_CALLBACK_REASONS:
                    try:
                        ended.callback(ended.name)
                    except Exception:
                        pass
                if ended.on_end is not None:
                    try:
                        ended.on_end(why)
                    except Exception:
                        pass
        finally:
            self.flushing = False


class CharacterAPITests(unittest.TestCase):
    def test_event_priorities_transition_loop_and_callback(self):
        callback = lambda name: None
        event = CharacterEvent("wave", AnimationPriority.USER_EVENT, 120, loop=False, one_shot=True, callback=callback)
        self.assertEqual(event.name, "wave")
        self.assertFalse(event.loop)
        self.assertTrue(event.one_shot)
        self.assertIs(event.callback, callback)
        self.assertEqual(CHARACTER_API_VERSION, "1.1")

    def test_callback_signature_is_one_string_event_name(self):
        annotation = get_type_hints(CharacterEvent)["callback"]
        callable_annotation = next(item for item in get_args(annotation) if item is not type(None))
        argument_types, return_type = get_args(callable_annotation)
        self.assertEqual(argument_types, [str])
        self.assertIs(return_type, type(None))
        received = []
        event = CharacterEvent("wave", callback=received.append)
        event.callback(event.name)
        self.assertEqual(received, ["wave"])

    def test_api_11_completion_reasons_and_legacy_callback_policy(self):
        self.assertEqual([(reason.name, reason.value) for reason in CompletionReason],
                         [("COMPLETED", 0), ("INTERRUPTED", 1), ("CANCELLED", 2), ("SHUTDOWN", 3)])
        self.assertEqual(LEGACY_CALLBACK_REASONS,
                         frozenset({CompletionReason.COMPLETED, CompletionReason.INTERRUPTED}))

    def test_callback_completion_interruption_cancel_and_shutdown_contract(self):
        probe = CompletionContractProbe()
        calls = []
        event = CharacterEvent("wave", callback=lambda name: calls.append(("complete", name)),
                               on_end=lambda reason: calls.append(("end", reason)))
        probe.play(event)
        probe.end(event, CompletionReason.COMPLETED)
        probe.end(event, CompletionReason.COMPLETED)
        self.assertEqual(calls, [("complete", "wave"), ("end", CompletionReason.COMPLETED)])

        calls.clear()
        for reason in (CompletionReason.INTERRUPTED, CompletionReason.CANCELLED, CompletionReason.SHUTDOWN):
            event = CharacterEvent("wave", callback=lambda name: calls.append(("complete", name)),
                                   on_end=lambda why: calls.append(("end", why)))
            probe.play(event)
            probe.end(event, reason)
        self.assertEqual(calls, [
            ("complete", "wave"), ("end", CompletionReason.INTERRUPTED),
            ("end", CompletionReason.CANCELLED), ("end", CompletionReason.SHUTDOWN),
        ])

    def test_callback_exceptions_do_not_suppress_on_end_or_later_events(self):
        probe = CompletionContractProbe()
        calls = []
        first = CharacterEvent("wave", callback=lambda _name: (_ for _ in ()).throw(RuntimeError("expected")),
                               on_end=lambda reason: calls.append(("end", reason)))
        second = CharacterEvent("wave", callback=lambda name: calls.append(("complete", name)))
        probe.play(first)
        probe.end(first, CompletionReason.COMPLETED)
        probe.play(second)
        probe.end(second, CompletionReason.COMPLETED)
        self.assertEqual(calls, [("end", CompletionReason.COMPLETED), ("complete", "wave")])

    def test_reentrant_callback_endings_are_delivered_once_in_fifo_order(self):
        probe = CompletionContractProbe()
        calls = []
        second = CharacterEvent("second", callback=lambda name: calls.append(name))
        first = CharacterEvent("first", callback=lambda _name: probe.end(second, CompletionReason.COMPLETED))
        probe.play(first)
        probe.end(first, CompletionReason.COMPLETED)
        probe.end(second, CompletionReason.COMPLETED)
        self.assertEqual(calls, ["second"])

    def test_api_10_event_constructor_and_subclass_defaults_remain_compatible(self):
        callback = lambda _name: None
        # API 1.0 positional order is unchanged; on_end is appended in 1.1.
        event = CharacterEvent("wave", AnimationPriority.USER_EVENT, 120, False, True, callback)
        self.assertIs(event.callback, callback)
        self.assertIsNone(event.on_end)
        character = MockCharacter()
        self.assertFalse(character.cancel())
        self.assertIsNone(character.set_speech_level(0.4))
        self.assertEqual(character.capabilities(), frozenset())

    def test_api_11_event_end_field_and_capability_defaults(self):
        on_end = lambda _reason: None
        self.assertIs(CharacterEvent("wave", on_end=on_end).on_end, on_end)
        with self.assertRaises(TypeError):
            CharacterEvent("wave", on_end="not callable")
        character = MockCharacter()
        self.assertEqual(character.capabilities(), frozenset())

    def test_event_rejects_empty_or_malformed_values(self):
        for name in ("", " ", None):
            with self.subTest(name=name), self.assertRaises((TypeError, ValueError)):
                CharacterEvent(name)
        with self.assertRaises(TypeError):
            CharacterEvent("wave", priority=1)
        with self.assertRaises(ValueError):
            CharacterEvent("wave", transition_ms=-1)
        with self.assertRaises(TypeError):
            CharacterEvent("wave", loop="yes")
        with self.assertRaises(TypeError):
            CharacterEvent("wave", callback="not callable")

    def test_mock_character_supports_and_gracefully_rejects_events(self):
        character = MockCharacter()
        self.assertTrue(character.play(CharacterEvent("wave", priority=AnimationPriority.USER_EVENT)))
        self.assertFalse(character.play(CharacterEvent("celebration")))
        self.assertTrue(character.set_expression("happy"))
        self.assertFalse(character.set_expression("missing"))
        self.assertTrue(character.set_state("thinking"))
        character.shutdown()
        character.shutdown()
        self.assertEqual(character.closed, 2)


if __name__ == "__main__":
    unittest.main()
