import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from noxapp.permissions import (ActionLogger, ActionRequest, PermissionDecision, PermissionLevel,
                                SourceAuthority, build_default_registry)


class ActionLoggerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "audit.jsonl"
        authority = self.authority = SourceAuthority({"voice", "internal"})
        self.source = authority.issue("voice")
        self.request = ActionRequest("file.delete_to_recycle_bin",
                                     {"path": "C:/private/secret.txt", "typed_text": "private dictated text"},
                                     self.source, authority.issue_context())
        self.decision = build_default_registry()  # The logger receives decisions; it never decides them.
        self.decision = PermissionDecision("file.delete_to_recycle_bin", PermissionLevel.YELLOW, "confirm",
                                            "free-form decision text is never persisted",
                                            self.request.fingerprint, 1, "Confirm deletion", 1)
        self.action_ids = {item.action_id for item in build_default_registry().definitions()}
        self.logger = self._new_logger(self.path)

    def _new_logger(self, path, **kwargs):
        logger = ActionLogger(path, **kwargs)
        logger.bind_controlled_metadata(self.authority, self.action_ids)
        return logger

    def _start(self):
        return self.logger.record_requested(self.request, self.decision)

    def test_lifecycle_serializes_unique_events_with_shared_request_id(self):
        requested = self._start()
        accepted = self.logger.record_confirmation(requested.request_id, self.request, "accepted")
        ready = self.logger.record_execution_ready(requested.request_id, self.request, self.decision)
        started = self.logger.record_execution_started(requested.request_id, self.request, self.decision)
        completed = self.logger.record_execution_finished(requested.request_id, self.request, "completed", 15)
        self.assertTrue(all(item.ok for item in (requested, accepted, ready, started, completed)))
        events = self.logger.read_events()
        self.assertEqual([event.event_type for event in events],
                         ["confirmation_requested", "confirmation_accepted", "execution_ready",
                          "execution_started", "execution_completed"])
        self.assertEqual(len({event.event_id for event in events}), 5)
        self.assertEqual({event.request_id for event in events}, {requested.request_id})
        for line in self.path.read_text(encoding="utf-8").splitlines():
            self.assertEqual(set(json.loads(line)), set(events[0].to_dict()))

    def test_close_is_idempotent_and_later_write_fails_explicitly(self):
        logger = self._new_logger(Path(self.temp.name) / "close.jsonl")
        logger.close()
        logger.close()
        self.assertTrue(logger.closed)
        result = logger.record_requested(self.request, self.decision)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, "logger_closed")

    def test_redacts_parameter_values_and_exception_messages(self):
        result = self._start()
        self.assertTrue(self.logger.record_confirmation(result.request_id, self.request, "accepted").ok)
        self.assertTrue(self.logger.record_execution_ready(result.request_id, self.request, self.decision).ok)
        self.assertTrue(self.logger.record_execution_started(result.request_id, self.request, self.decision).ok)
        failure = self.logger.record_execution_finished(result.request_id, self.request, "failed", 8,
                                                         RuntimeError("secret token and private file contents"))
        self.assertTrue(failure.ok)
        raw = self.path.read_text(encoding="utf-8")
        for secret in ("C:/private/secret.txt", "private dictated text", "secret token", "free-form decision text"):
            self.assertNotIn(secret, raw)
        event = self.logger.read_events()[-1]
        self.assertEqual(event.error_type, "RuntimeError")
        self.assertEqual(event.redacted_parameters, ("path", "typed_text"))

    def test_uncontrolled_metadata_and_unhashable_outcomes_fail_explicitly(self):
        self.assertEqual(self.logger.record_confirmation("x", self.request, []).code, "invalid_event")
        authority = SourceAuthority({"voice"})
        malformed = ActionRequest("file.delete_to_recycle_bin", {"path": "x"}, authority.issue("voice"),
                                  "context with arbitrary user text")
        result = self.logger.record_requested(malformed, PermissionDecision(
            malformed.action_id, PermissionLevel.YELLOW, "confirm", "reason", malformed.fingerprint, 1,
            "confirm", 1))
        self.assertFalse(result.ok)
        self.assertEqual(result.code, "invalid_event")
        self.assertFalse(self.path.exists())

    def test_identifier_shaped_sensitive_context_and_parent_are_rejected(self):
        for context_id, parent_id in (("secret.token.value", None), (self.authority.issue_context(), "secret.action")):
            request = ActionRequest("file.delete_to_recycle_bin", {"path": "x"}, self.source,
                                    context_id, parent_id)
            decision = PermissionDecision(request.action_id, PermissionLevel.YELLOW, "confirm", "reason",
                                          request.fingerprint, 1, "confirm", 1)
            result = self.logger.record_requested(request, decision)
            self.assertFalse(result.ok)
            self.assertEqual(result.code, "invalid_event")
        self.assertFalse(self.path.exists())

    def test_lifecycle_rejects_mismatched_request_and_invalid_order(self):
        requested = self._start()
        substituted = ActionRequest(self.request.action_id, {"path": "changed.txt", "typed_text": "private dictated text"},
                                    self.source, self.request.context_id)
        mismatch = self.logger.record_confirmation(requested.request_id, substituted, "accepted")
        self.assertEqual((mismatch.ok, mismatch.code), (False, "request_mismatch"))
        before_ready = self.logger.record_execution_started(requested.request_id, self.request, self.decision)
        self.assertEqual((before_ready.ok, before_ready.code), (False, "invalid_transition"))
        self.assertEqual(len(self.logger.read_events()), 1)

    def test_event_reason_code_must_match_event_type_and_corruption_is_preserved(self):
        requested = self._start()
        self.assertTrue(requested.ok)
        before_records = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]
        before_records[0]["reason_code"] = "execution_failed"  # globally valid, invalid for confirmation_requested
        tampered = "".join(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
                           for record in before_records).encode("utf-8")
        self.path.write_bytes(tampered)

        result = self.logger.read_events()
        self.assertEqual((result.ok, result.code), (False, "corrupt_log"))
        self.assertEqual(self.path.read_bytes(), tampered)

    def test_parent_correlation_requires_an_existing_same_context_parent_request(self):
        parent = ActionRequest("system.dark_mode", {"dark": True}, self.source,
                               self.authority.issue_context())
        parent_decision = PermissionDecision(parent.action_id, PermissionLevel.GREEN, "allow", "allowed",
                                             parent.fingerprint, 1, policy_version=1)
        parent_written = self.logger.record_requested(parent, parent_decision)
        self.assertTrue(parent_written.ok)

        unrelated = ActionRequest("file.move", {"source": "a", "destination": "b"}, self.source,
                                  parent.context_id, "system.dark_mode", "00000000-0000-0000-0000-000000000001")
        unrelated_decision = PermissionDecision(unrelated.action_id, PermissionLevel.YELLOW, "confirm", "confirm",
                                                unrelated.fingerprint, 1, "confirm", 1)
        self.assertEqual(self.logger.record_requested(unrelated, unrelated_decision).code,
                         "invalid_parent_correlation")

        cross_context = ActionRequest("file.move", {"source": "a", "destination": "b"}, self.source,
                                      self.authority.issue_context(), "system.dark_mode", parent_written.request_id)
        cross_decision = PermissionDecision(cross_context.action_id, PermissionLevel.YELLOW, "confirm", "confirm",
                                            cross_context.fingerprint, 1, "confirm", 1)
        self.assertEqual(self.logger.record_requested(cross_context, cross_decision).code,
                         "invalid_parent_correlation")
        self.assertEqual(len(self.logger.read_events()), 1)

    def test_lifecycle_rejects_changed_decision_properties(self):
        requested = self._start()
        self.assertTrue(self.logger.record_confirmation(requested.request_id, self.request, "accepted").ok)
        altered = PermissionDecision(self.request.action_id, PermissionLevel.GREEN, "allow", "different",
                                     self.request.fingerprint, 1, policy_version=1)
        result = self.logger.record_execution_ready(requested.request_id, self.request, altered)
        self.assertEqual((result.ok, result.code), (False, "request_decision_mismatch"))

    def test_denied_request_cannot_be_given_confirmation_or_execution_lifecycle(self):
        logger = self._new_logger(Path(self.temp.name) / "denied.jsonl")
        denied = PermissionDecision(self.request.action_id, PermissionLevel.RED, "deny", "policy_denied",
                                     self.request.fingerprint, 1, policy_version=1)
        requested = logger.record_requested(self.request, denied)
        self.assertTrue(requested.ok)
        accepted = logger.record_confirmation(requested.request_id, self.request, "accepted")
        ready = logger.record_execution_ready(requested.request_id, self.request, denied)
        self.assertEqual((accepted.ok, accepted.code), (False, "invalid_transition"))
        self.assertEqual((ready.ok, ready.code), (False, "invalid_transition"))

    def test_legacy_event_without_fingerprint_remains_readable_but_cannot_be_extended(self):
        requested = self._start()
        legacy = self.logger.read_events()[0].to_dict()
        legacy.pop("request_fingerprint")
        legacy.pop("parent_request_id")
        self.path.write_text(json.dumps(legacy) + "\n", encoding="utf-8")
        logger = self._new_logger(self.path)
        self.assertEqual(len(logger.read_events()), 1)
        before = self.path.read_bytes()
        result = logger.record_confirmation(requested.request_id, self.request, "accepted")
        self.assertEqual((result.ok, result.code), (False, "request_mismatch"))
        self.assertEqual(self.path.read_bytes(), before)

    def test_unknown_request_cannot_receive_lifecycle_event(self):
        result = self.logger.record_confirmation("00000000-0000-0000-0000-000000000000", self.request, "accepted")
        self.assertEqual((result.ok, result.code), (False, "unknown_request"))
        shaped_secret = self.logger.record_confirmation("secret.token.value", self.request, "accepted")
        self.assertEqual((shaped_secret.ok, shaped_secret.code), (False, "invalid_event"))

    def test_retention_enforces_event_count(self):
        logger = self._new_logger(self.path, max_events=2)
        denied = PermissionDecision(self.request.action_id, PermissionLevel.RED, "deny", "policy_denied",
                                    self.request.fingerprint, 1, policy_version=1)
        for _ in range(3):
            result = logger.record_requested(self.request, denied)
            self.assertTrue(result.ok)
        events = logger.read_events()
        self.assertEqual(len(events), 2)

    def test_retention_enforces_byte_limit_without_dropping_new_event(self):
        first = self._new_logger(self.path, max_bytes=700)
        denied = PermissionDecision(self.request.action_id, PermissionLevel.RED, "deny", "policy_denied",
                                    self.request.fingerprint, 1, policy_version=1)
        # Complete, terminal request groups can be retained or evicted as units.
        for _ in range(4):
            result = first.record_requested(self.request, denied)
            self.assertTrue(result.ok)
            self.assertLessEqual(self.path.stat().st_size, 700)
        self.assertEqual(len(first.read_events()), 1)

    def test_retention_never_keeps_later_event_without_lifecycle_start(self):
        logger = self._new_logger(self.path, max_events=1)
        green_request = ActionRequest("system.dark_mode", {"dark": True}, self.source,
                                      self.authority.issue_context())
        green = PermissionDecision(green_request.action_id, PermissionLevel.GREEN, "allow", "allowed",
                                   green_request.fingerprint, 1, policy_version=1)
        requested = logger.record_requested(green_request, green)
        self.assertTrue(requested.ok)
        ready = logger.record_execution_ready(requested.request_id, green_request, green)
        self.assertEqual((ready.ok, ready.code), (False, "retention_limit"))
        events = logger.read_events()
        self.assertEqual([event.event_type for event in events], ["requested"])

    def test_retention_age_never_prunes_active_history(self):
        now = [1000.0]
        logger = self._new_logger(self.path, retention_seconds=10, clock=lambda: now[0])
        request = ActionRequest("system.dark_mode", {"dark": True}, self.source,
                                self.authority.issue_context())
        decision = PermissionDecision(request.action_id, PermissionLevel.GREEN, "allow", "allowed",
                                      request.fingerprint, 1, policy_version=1)
        first = logger.record_requested(request, decision)
        self.assertTrue(logger.record_execution_ready(first.request_id, request, decision).ok)
        before = logger.read_events()
        now[0] += 11
        unrelated = PermissionDecision(self.request.action_id, PermissionLevel.RED, "deny", "denied",
                                       self.request.fingerprint, 1, policy_version=1)
        self.assertTrue(logger.record_requested(self.request, unrelated).ok)
        events = logger.read_events()
        self.assertEqual([event.event_type for event in events[:2]], ["requested", "execution_ready"])
        self.assertEqual(len(events), len(before) + 1)
        self.assertTrue(logger.record_execution_started(first.request_id, request, decision).ok)

    def test_each_required_decision_field_must_be_present_in_persisted_history(self):
        fields = ("permission_level", "decision_outcome", "registry_version", "policy_version")
        for field in fields:
            with self.subTest(field=field):
                requested = self._start()
                self.assertTrue(self.logger.record_confirmation(requested.request_id, self.request, "accepted").ok)
                self.assertTrue(self.logger.record_execution_ready(requested.request_id, self.request,
                                                                   self.decision).ok)
                records = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]
                records[-1][field] = None
                tampered = "".join(json.dumps(record) + "\n" for record in records).encode()
                self.path.write_bytes(tampered)
                logger = self._new_logger(self.path)
                self.assertEqual(logger.read_events().code, "corrupt_log")
                self.assertEqual(self.path.read_bytes(), tampered)
                self.path.unlink()
                self.logger = self._new_logger(self.path)

    def test_persisted_history_rejects_reordered_or_mismatched_events_without_rewrite(self):
        requested = self._start()
        self.logger.record_confirmation(requested.request_id, self.request, "accepted")
        self.logger.record_execution_ready(requested.request_id, self.request, self.decision)
        records = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]
        records[1], records[2] = records[2], records[1]
        tampered = "".join(json.dumps(record) + "\n" for record in records).encode()
        self.path.write_bytes(tampered)
        logger = self._new_logger(self.path)
        self.assertEqual(logger.read_events().code, "corrupt_log")
        result = logger.record_execution_started(requested.request_id, self.request, self.decision)
        self.assertEqual(result.code, "corrupt_log")
        self.assertEqual(self.path.read_bytes(), tampered)

        records[1], records[2] = records[2], records[1]
        records[1]["request_fingerprint"] = "0" * 64
        tampered = "".join(json.dumps(record) + "\n" for record in records).encode()
        self.path.write_bytes(tampered)
        self.assertEqual(logger.read_events().code, "corrupt_log")
        self.assertEqual(self.path.read_bytes(), tampered)

    def test_max_events_one_rejects_new_active_lifecycle_without_truncation(self):
        logger = self._new_logger(self.path, max_events=1)
        green_request = ActionRequest("system.dark_mode", {"dark": True}, self.source,
                                      self.authority.issue_context())
        green = PermissionDecision(green_request.action_id, PermissionLevel.GREEN, "allow", "allowed",
                                   green_request.fingerprint, 1, policy_version=1)
        self.assertTrue(logger.record_requested(green_request, green).ok)
        # A second active request cannot evict the first request's beginning.
        second = ActionRequest("system.dark_mode", {"dark": False}, self.source,
                               self.authority.issue_context())
        second_decision = PermissionDecision(second.action_id, PermissionLevel.GREEN, "allow", "allowed",
                                             second.fingerprint, 1, policy_version=1)
        self.assertEqual(logger.record_requested(second, second_decision).code, "retention_limit")
        self.assertEqual(len(logger.read_events()), 1)

    def test_expired_events_are_removed_by_retention(self):
        now = [1000.0]
        logger = self._new_logger(self.path, retention_seconds=10, clock=lambda: now[0])
        denied = PermissionDecision(self.request.action_id, PermissionLevel.RED, "deny", "denied",
                                    self.request.fingerprint, 1, policy_version=1)
        logger.record_requested(self.request, denied)
        now[0] += 11
        logger.record_requested(self.request, denied)
        self.assertEqual(len(logger.read_events()), 1)

    def test_replace_failure_preserves_existing_history(self):
        self.assertTrue(self._start().ok)
        before = self.path.read_bytes()
        with mock.patch("noxapp.permissions.logging.os.replace", side_effect=OSError("raw secret")):
            result = self.logger.record_requested(self.request, self.decision)
        self.assertEqual(result.code, "replace_failed")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.logger.read_events())
        self.assertFalse(any(p.suffix == ".tmp" for p in self.path.parent.iterdir()))

    def test_interrupted_write_preserves_existing_history_and_reports_failure(self):
        self.assertTrue(self._start().ok)
        before = self.path.read_bytes()
        real_fdopen = __import__("os").fdopen

        class BrokenStream:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.stream.close()

            def write(self, value):
                self.stream.write(value[:4])
                raise OSError("partial write")

            def flush(self):
                self.stream.flush()

            def fileno(self):
                return self.stream.fileno()

        with mock.patch("noxapp.permissions.logging.os.fdopen",
                        side_effect=lambda *a, **k: BrokenStream(real_fdopen(*a, **k))):
            result = self.logger.record_requested(self.request, self.decision)
        self.assertEqual(result.code, "write_failed")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(any(p.suffix == ".tmp" for p in self.path.parent.iterdir()))

    def test_corrupt_and_truncated_logs_are_reported_and_never_overwritten(self):
        for content in (b'{"event_id":', b'{"event_id":"x"}\n'):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                logger = self._new_logger(self.path)
                self.assertFalse(logger.healthy)
                self.assertEqual(logger.read_events().code, "corrupt_log")
                result = logger.record_requested(self.request, self.decision)
                self.assertEqual(result.code, "corrupt_log")
                self.assertEqual(self.path.read_bytes(), content)

    def test_concurrent_writers_preserve_valid_unique_records(self):
        count = 40
        barrier = threading.Barrier(count)

        def write_one(_):
            barrier.wait()
            return self.logger.record_requested(self.request, self.decision)

        with ThreadPoolExecutor(max_workers=count) as pool:
            results = list(pool.map(write_one, range(count)))
        self.assertTrue(all(result.ok for result in results))
        events = self.logger.read_events()
        self.assertEqual(len(events), count)
        self.assertEqual(len({event.event_id for event in events}), count)

    def test_logging_has_no_permission_or_handler_authority(self):
        initial = self.decision.outcome
        result = self._start()
        self.assertEqual(self.decision.outcome, initial)
        self.assertTrue(result.ok)
        self.assertFalse(hasattr(self.logger, "dispatch"))
        self.assertFalse(hasattr(self.logger, "approve"))


if __name__ == "__main__":
    unittest.main()
