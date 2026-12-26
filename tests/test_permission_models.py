import unittest

from noxapp.permissions.models import ActionRequest, PermissionDecision, PermissionLevel, SourceAuthority, TrustedSource


class PermissionModelTests(unittest.TestCase):
    def setUp(self):
        self.authority = SourceAuthority({"voice", "plugin", "undo"})
        self.voice = self.authority.issue("voice")

    def test_source_authority_issues_only_registered_trusted_identity(self):
        self.assertTrue(self.authority.recognizes(self.voice))
        self.assertFalse(self.authority.recognizes(TrustedSource("voice", object(), "fake")))
        with self.assertRaises(ValueError):
            self.authority.issue("admin")
        with self.assertRaises(ValueError):
            SourceAuthority({"Voice"})

    def test_context_capacity_expires_abandoned_ids_but_preserves_leased_contexts(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        authority = SourceAuthority({"voice"}, context_ttl_seconds=5, max_contexts=2, clock=clock)
        leased = authority.issue_context()
        abandoned = authority.issue_context()
        lease = authority.lease_context(leased)
        with self.assertRaises(RuntimeError):
            authority.issue_context()

        clock.now = 6.0
        fresh = authority.issue_context()
        self.assertTrue(authority.recognizes_context(leased))
        self.assertFalse(authority.recognizes_context(abandoned))
        self.assertTrue(authority.recognizes_context(fresh))
        self.assertEqual(authority.context_count, 2)

        self.assertTrue(authority.retire_context(leased))
        self.assertFalse(authority.recognizes_context(leased))
        self.assertIsNotNone(lease)

    def test_issued_source_name_cannot_be_mutated_or_change_request_fingerprint_meaning(self):
        request = ActionRequest("file.move", {"path": "safe.txt"}, self.voice, "ctx")
        fingerprint = request.fingerprint
        with self.assertRaises(AttributeError):
            self.voice._name = "plugin"
        object.__setattr__(self.voice, "_name", "plugin")
        self.assertFalse(self.authority.recognizes(self.voice))
        self.assertEqual(request.fingerprint, fingerprint)
        self.assertEqual(request.source_name, "voice")
        self.assertEqual(request.source.name, "plugin")

    def test_request_deep_freezes_input_and_fingerprint_is_stable(self):
        params = {"path": "folder", "options": ["one", {"enabled": True}]}
        request = ActionRequest("file.move", params, self.voice, "ctx-1")
        expected = request.fingerprint
        params["path"] = "changed"
        params["options"].append("two")
        self.assertEqual(request.params["path"], "folder")
        self.assertEqual(request.fingerprint, expected)
        with self.assertRaises(TypeError):
            request.params["path"] = "changed"
        with self.assertRaises(AttributeError):
            request.action_id = "system.empty_recycle_bin"

    def test_fingerprint_binds_source_context_parent_and_all_parameters(self):
        base = ActionRequest("file.move", {"path": "a"}, self.voice, "ctx")
        variants = [
            ActionRequest("file.move", {"path": "b"}, self.voice, "ctx"),
            ActionRequest("file.move", {"path": "a"}, self.authority.issue("undo"), "ctx"),
            ActionRequest("file.move", {"path": "a"}, self.voice, "other"),
            ActionRequest("file.move", {"path": "a"}, self.voice, "ctx", "parent"),
        ]
        self.assertEqual(len({base.fingerprint, *(r.fingerprint for r in variants)}), 5)

    def test_rejects_invalid_ids_params_context_and_non_json_values(self):
        for action_id in ("", "Upper", "bad id", "x;run"):
            with self.subTest(action_id=action_id), self.assertRaises(ValueError):
                ActionRequest(action_id, {}, self.voice, "ctx")
        with self.assertRaises(TypeError):
            ActionRequest("file.move", [], self.voice, "ctx")
        with self.assertRaises(TypeError):
            ActionRequest("file.move", {"value": object()}, self.voice, "ctx")
        with self.assertRaises(ValueError):
            ActionRequest("file.move", {"value": float("nan")}, self.voice, "ctx")
        with self.assertRaises(ValueError):
            ActionRequest("file.move", {}, self.voice, " ")

    def test_decision_validates_outcome_and_is_immutable(self):
        decision = PermissionDecision("file.move", PermissionLevel.YELLOW, "confirm", "why", "abc", 1, "Move?")
        self.assertEqual(decision.outcome, "confirm")
        with self.assertRaises(AttributeError):
            decision.outcome = "allow"
        with self.assertRaises(ValueError):
            PermissionDecision("file.move", PermissionLevel.YELLOW, "confirm", "why", "abc", 1)
        with self.assertRaises(ValueError):
            PermissionDecision("file.move", PermissionLevel.GREEN, "maybe", "why", "abc", 1)


if __name__ == "__main__":
    unittest.main()
