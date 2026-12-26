import threading
import unittest
from unittest import mock

from noxapp.permissions.confirmation import ConfirmationManager, ConfirmationToken
from noxapp.permissions.models import ActionRequest, PermissionDecision, PermissionLevel, SourceAuthority
from noxapp.permissions.policy import PermissionPolicy
from noxapp.permissions.registry import ActionDefinition, build_default_registry


class FakeClock:
    def __init__(self, now=10.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class ConfirmationManagerTests(unittest.TestCase):
    def setUp(self):
        self.authority = SourceAuthority({"voice", "undo"})
        self.voice = self.authority.issue("voice")
        self.registry = build_default_registry()
        self.policy = PermissionPolicy(self.registry, self.authority, version=3)
        self.clock = FakeClock()
        self.manager = ConfirmationManager(self.policy, ttl_seconds=20, clock=self.clock)
        self.request = ActionRequest("file.delete_to_recycle_bin", {"path": "report.pdf"}, self.voice, "context-1")
        self.calls = []

    def prompt(self, request=None):
        decision, prompt = self.manager.request(request or self.request)
        self.assertEqual(decision.outcome, "confirm")
        self.assertIsNotNone(prompt)
        return prompt

    def authorize(self, request=None, prompt=None):
        prompt = prompt or self.prompt(request)
        result = self.manager.accept(prompt.token, request or self.request)
        self.assertEqual(result.status, "authorized")
        return result.value

    def claim(self, request=None, authorization=None):
        authorization = authorization or self.authorize(request)
        result = self.manager.claim_execution(authorization, request or self.request)
        self.assertEqual(result.status, "claimed")
        return result.value

    def run_claim_outside_manager(self, claim, handler, request=None):
        request = request or self.request
        started = self.manager.start_execution(claim, request)
        if started.status != "running":
            return started
        try:
            value = handler(request)
        except Exception:
            self.manager.finish_execution(claim, failed=True)
            return type("Result", (), {"status": "failed", "value": None})()
        self.manager.finish_execution(claim)
        return type("Result", (), {"status": "complete", "value": value})()

    def test_acceptance_consumes_token_and_returns_immutable_single_use_authorization(self):
        prompt = self.prompt()
        authorization = self.authorize(prompt=prompt)
        replay = self.manager.accept(prompt.token, self.request)
        self.assertEqual(replay.status, "replayed")
        with self.assertRaises(AttributeError):
            authorization.context_id = "other"
        self.assertEqual(self.calls, [])

    def test_token_replay_and_duplicate_claim_cannot_authorize_twice(self):
        prompt = self.prompt()
        authorization = self.authorize(prompt=prompt)
        claim = self.claim(authorization=authorization)
        replay_claim = self.manager.claim_execution(authorization, self.request)
        self.assertNotEqual(replay_claim.status, "claimed")
        result = self.run_claim_outside_manager(claim, lambda req: self.calls.append(req.fingerprint) or "done")
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(self.calls), 1)

    def test_concurrent_claims_allow_only_one_winner(self):
        authorization = self.authorize()
        barrier = threading.Barrier(3)
        outcomes = []

        def claim_worker():
            barrier.wait()
            outcomes.append(self.manager.claim_execution(authorization, self.request))

        threads = [threading.Thread(target=claim_worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join(2)
        self.assertEqual(sum(result.status == "claimed" for result in outcomes), 1)
        self.assertEqual(len(outcomes), 2)

    def test_cancellation_after_acceptance_before_claim_denies_execution(self):
        authorization = self.authorize()
        self.assertEqual(self.manager.cancel_context("context-1"), 1)
        result = self.manager.claim_execution(authorization, self.request)
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(self.calls, [])

    def test_cancellation_after_reservation_before_final_start_denies_execution(self):
        authorization = self.authorize()
        claim = self.claim(authorization=authorization)
        self.assertEqual(self.manager.cancel_context("context-1"), 1)
        self.assertEqual(self.manager.start_execution(claim, self.request).status, "cancelled")
        self.assertEqual(self.calls, [])

    def test_two_concurrent_final_starts_for_one_reservation_have_one_winner(self):
        claim = self.claim()
        gate = threading.Barrier(3)
        outcomes = []

        def start():
            gate.wait()
            outcomes.append(self.manager.start_execution(claim, self.request).status)

        workers = [threading.Thread(target=start), threading.Thread(target=start)]
        for worker in workers:
            worker.start()
        gate.wait()
        for worker in workers:
            worker.join(1)
        self.assertEqual(outcomes.count("running"), 1)
        self.assertEqual(len(outcomes), 2)

    def test_cancellation_after_claim_does_not_wait_or_claim_rollback(self):
        claim = self.claim()
        self.assertEqual(self.manager.start_execution(claim, self.request).status, "running")
        self.assertEqual(self.manager.cancel_context("context-1"), 0)
        # The final gate already committed RUNNING; cancellation cannot roll it back.
        self.calls.append("ran")
        self.assertEqual(self.manager.finish_execution(claim).status, "complete")
        self.assertEqual(self.calls, ["ran"])
        child = ActionRequest("file.delete_to_recycle_bin", {"path": "child.pdf"}, self.voice, "context-1", "parent")
        decision, prompt = self.manager.request(child)
        self.assertEqual(decision.outcome, "deny")
        self.assertIsNone(prompt)

    def test_pending_cancellation_prevents_acceptance(self):
        prompt = self.prompt()
        self.assertEqual(self.manager.cancel_context("context-1"), 1)
        result = self.manager.accept(prompt.token, self.request)
        self.assertEqual(result.status, "cancelled")

    def test_cancelled_context_rejects_nested_child_request(self):
        parent = self.authorize()
        self.manager.cancel_context("context-1")
        child = ActionRequest("file.delete_to_recycle_bin", {"path": "child.pdf"}, self.voice, "context-1", "parent")
        decision, prompt = self.manager.request(child)
        self.assertEqual(decision.outcome, "deny")
        self.assertIsNone(prompt)
        self.assertEqual(self.manager.claim_execution(parent, self.request).status, "cancelled")

    def test_expiry_before_accept_and_between_accept_and_claim(self):
        prompt = self.prompt()
        self.clock.advance(20)
        self.assertEqual(self.manager.accept(prompt.token, self.request).status, "expired")
        authorization = self.authorize()
        self.clock.advance(20)
        self.assertEqual(self.manager.claim_execution(authorization, self.request).status, "expired")

    def test_expire_due_handles_pending_and_authorized_states(self):
        self.prompt()
        authorization = self.authorize()
        self.clock.advance(20)
        self.assertEqual(self.manager.expire_due(), 2)
        self.assertNotEqual(self.manager.claim_execution(authorization, self.request).status, "claimed")

    def test_expired_records_are_cleaned_without_invalidating_active_authorization(self):
        prompt = self.prompt()
        self.clock.advance(10)
        green_request = ActionRequest("system.dark_mode", {"dark": True}, self.voice, "context-green")
        authorization = self.manager.authorize_green(green_request).value
        self.clock.advance(10)
        self.prompt(ActionRequest("file.delete_to_recycle_bin", {"path": "next.pdf"},
                                  self.voice, "context-next"))
        self.assertEqual(self.manager.accept(prompt.token, self.request).status, "expired")
        self.assertEqual(self.manager.claim_execution(authorization, green_request).status, "claimed")

    def test_context_cleanup_preserves_active_authorization_then_retires_on_completion(self):
        authority = SourceAuthority({"voice"}, context_ttl_seconds=5, max_contexts=1,
                                    clock=self.clock)
        voice = authority.issue("voice")
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        manager = ConfirmationManager(policy, ttl_seconds=20, clock=self.clock)
        context_id = authority.issue_context()
        request = ActionRequest("system.dark_mode", {"dark": True}, voice, context_id)
        authorization = manager.authorize_green(request).value
        self.clock.advance(6)
        with self.assertRaises(RuntimeError):
            authority.issue_context()  # active authorization owns a lease, so it is not evicted
        claim = manager.claim_execution(authorization, request)
        self.assertEqual(claim.status, "claimed")
        self.assertEqual(manager.start_execution(claim.value, request).status, "running")
        self.assertEqual(manager.finish_execution(claim.value).status, "complete")
        replacement = authority.issue_context()
        self.assertNotEqual(replacement, context_id)
        self.assertFalse(authority.recognizes_context(context_id))

    def test_parameter_change_invalidates_at_acceptance_and_execution_claim(self):
        prompt = self.prompt()
        changed = ActionRequest("file.delete_to_recycle_bin", {"path": "other.pdf"}, self.voice, "context-1")
        self.assertEqual(self.manager.accept(prompt.token, changed).status, "stale")
        authorization = self.authorize()
        self.assertEqual(self.manager.claim_execution(authorization, changed).status, "stale")

    def test_changed_decision_level_and_outcome_invalidate_same_version_confirmation(self):
        prompt = self.prompt()
        original_decide = self.policy.decide

        def altered_decision(request):
            original = original_decide(request)
            return PermissionDecision(original.action_id, PermissionLevel.GREEN, "allow", original.reason,
                                      original.request_fingerprint, original.registry_version,
                                      policy_version=original.policy_version)

        with mock.patch.object(self.policy, "decide", side_effect=altered_decision):
            result = self.manager.accept(prompt.token, self.request)
        self.assertEqual(result.status, "stale")

    def test_parameter_change_after_reservation_invalidates_final_start(self):
        authorization = self.authorize()
        claim = self.claim(authorization=authorization)
        changed = ActionRequest("file.delete_to_recycle_bin", {"path": "substituted.pdf"},
                                self.voice, "context-1")
        self.assertEqual(self.manager.start_execution(claim, changed).status, "stale")
        self.assertEqual(self.calls, [])

    def test_registry_and_policy_version_changes_invalidate_before_claim(self):
        authorization = self.authorize()
        self.registry.register(ActionDefinition("test.new_action", PermissionLevel.GREEN, {},
                                                frozenset({"voice"}), lambda _params: "test"))
        self.assertEqual(self.manager.claim_execution(authorization, self.request).status, "stale")

        # A fresh approval is invalidated by a centrally versioned policy update.
        request2 = ActionRequest("file.delete_to_recycle_bin", {"path": "another.pdf"}, self.voice, "context-2")
        authorization2 = self.authorize(request2)
        self.policy.bump_version()
        self.assertEqual(self.manager.claim_execution(authorization2, request2).status, "stale")

    def test_handler_runs_outside_lock_and_does_not_block_cancel_or_other_requests(self):
        claim = self.claim()
        entered, release = threading.Event(), threading.Event()
        result = []

        def slow_handler(_request):
            entered.set()
            release.wait(2)
            return "done"

        worker = threading.Thread(target=lambda: result.append(self.run_claim_outside_manager(claim, slow_handler)))
        worker.start()
        self.assertTrue(entered.wait(1))
        cancelled = []
        cancel_thread = threading.Thread(target=lambda: cancelled.append(self.manager.cancel_context("context-1")))
        cancel_thread.start()
        cancel_thread.join(1)
        self.assertFalse(cancel_thread.is_alive())
        self.assertEqual(cancelled, [0])
        child = ActionRequest("file.delete_to_recycle_bin", {"path": "child.pdf"}, self.voice, "context-1", "parent")
        self.assertEqual(self.manager.request(child)[0].outcome, "deny")
        unrelated = ActionRequest("file.delete_to_recycle_bin", {"path": "unrelated.pdf"}, self.voice, "other-context")
        decision, prompt = self.manager.request(unrelated)
        self.assertEqual(decision.outcome, "confirm")
        self.assertIsNotNone(prompt)
        release.set()
        worker.join(2)
        self.assertEqual(result[0].status, "complete")

    def test_worker_thread_can_request_nested_confirmation_without_deadlock(self):
        claim = self.claim()
        nested = ActionRequest("file.delete_to_recycle_bin", {"path": "nested.pdf"}, self.voice, "nested-context", "parent")
        outcomes = []
        worker = threading.Thread(target=lambda: outcomes.append(self.manager.request(nested)))
        execution = self.run_claim_outside_manager(claim, lambda _request: worker.start() or "parent")
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(execution.status, "complete")
        self.assertEqual(outcomes[0][0].outcome, "confirm")

    def test_handler_failure_is_terminal_and_cannot_be_retried(self):
        claim = self.claim()

        def fail(_request):
            self.calls.append("attempt")
            raise RuntimeError("mock failure")

        result = self.run_claim_outside_manager(claim, fail)
        again = self.manager.finish_execution(claim, failed=True)
        self.assertEqual(result.status, "failed")
        self.assertEqual(again.status, "failed")
        self.assertEqual(self.calls, ["attempt"])

    def test_manager_exposes_no_callback_execution_route(self):
        self.assertFalse(hasattr(self.manager, "execute_claim"))

    def test_concurrent_accept_and_cancel_has_defined_outcome(self):
        prompt = self.prompt()
        gate = threading.Barrier(3)
        accepted, cancelled = [], []

        def accept_worker():
            gate.wait()
            accepted.append(self.manager.accept(prompt.token, self.request))

        def cancel_worker():
            gate.wait()
            cancelled.append(self.manager.cancel_context("context-1"))

        workers = [threading.Thread(target=accept_worker), threading.Thread(target=cancel_worker)]
        for worker in workers:
            worker.start()
        gate.wait()
        for worker in workers:
            worker.join(1)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertIn(accepted[0].status, {"authorized", "cancelled"})
        if accepted[0].status == "authorized":
            self.assertEqual(self.manager.claim_execution(accepted[0].value, self.request).status, "cancelled")
        self.assertEqual(self.calls, [])

    def test_concurrent_expiry_and_accept_cannot_execute(self):
        prompt = self.prompt()
        self.clock.advance(20)
        gate = threading.Barrier(3)
        accepted, expired = [], []

        def accept_worker():
            gate.wait()
            accepted.append(self.manager.accept(prompt.token, self.request))

        def expire_worker():
            gate.wait()
            expired.append(self.manager.expire_due())

        workers = [threading.Thread(target=accept_worker), threading.Thread(target=expire_worker)]
        for worker in workers:
            worker.start()
        gate.wait()
        for worker in workers:
            worker.join(1)
        self.assertEqual(accepted[0].status, "expired")
        self.assertIn(expired[0], (0, 1))
        self.assertEqual(self.calls, [])

    def test_concurrent_claim_and_cancel_has_execution_gate_ordering(self):
        authorization = self.authorize()
        gate = threading.Barrier(3)
        claims, cancellations = [], []

        def claim_worker():
            gate.wait()
            claims.append(self.manager.claim_execution(authorization, self.request))

        def cancel_worker():
            gate.wait()
            cancellations.append(self.manager.cancel_context("context-1"))

        workers = [threading.Thread(target=claim_worker), threading.Thread(target=cancel_worker)]
        for worker in workers:
            worker.start()
        gate.wait()
        for worker in workers:
            worker.join(1)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertIn(claims[0].status, {"claimed", "cancelled"})
        if claims[0].status == "claimed":
            result = self.run_claim_outside_manager(claims[0].value,
                                                    lambda _request: self.calls.append("ran") or True)
            self.assertIn(result.status, {"complete", "cancelled"})
            self.assertEqual(self.calls, ["ran"] if result.status == "complete" else [])
        else:
            self.assertEqual(self.calls, [])

    def test_token_identity_rejects_forged_copy(self):
        prompt = self.prompt()
        forged = ConfirmationToken(prompt.token._token_id)
        self.assertEqual(self.manager.accept(forged, self.request).status, "unknown")
        self.assertEqual(self.manager.accept(prompt.token, self.request).status, "authorized")


if __name__ == "__main__":
    unittest.main()
