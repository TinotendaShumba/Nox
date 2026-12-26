import unittest

from noxapp.permissions.models import ActionRequest, PermissionDecision, PermissionLevel, SourceAuthority, TrustedSource
from noxapp.permissions.policy import PermissionPolicy
from noxapp.permissions.registry import ActionDefinition, ActionRegistry, ActionValidationError, build_default_registry


class PermissionRegistryPolicyTests(unittest.TestCase):
    def setUp(self):
        self.authority = SourceAuthority({"voice", "plugin", "undo", "routine", "chain", "internal"})
        self.voice = self.authority.issue("voice")
        self.plugin = self.authority.issue("plugin")
        self.policy = PermissionPolicy(build_default_registry(), self.authority)

    def request(self, action_id, params=None, source=None):
        return ActionRequest(action_id, params or {}, source or self.voice, "test-context")

    def test_green_action_is_allowed_and_bound_to_fingerprint(self):
        request = self.request("system.dark_mode", {"dark": True})
        decision = self.policy.decide(request)
        self.assertEqual((decision.level, decision.outcome), (PermissionLevel.GREEN, "allow"))
        self.assertEqual(decision.request_fingerprint, request.fingerprint)
        self.assertEqual(decision.registry_version, 1)

    def test_yellow_action_requires_descriptive_confirmation(self):
        decision = self.policy.decide(self.request("file.delete_to_recycle_bin", {"path": "report.pdf"}))
        self.assertEqual((decision.level, decision.outcome), (PermissionLevel.YELLOW, "confirm"))
        self.assertIn("report.pdf", decision.confirmation_text)

    def test_red_action_is_denied_by_default(self):
        decision = self.policy.decide(self.request("system.empty_recycle_bin"))
        self.assertEqual((decision.level, decision.outcome), (PermissionLevel.RED, "deny"))
        self.assertIn("denied", decision.reason)

    def test_unknown_action_and_invalid_parameters_are_denied(self):
        unknown = self.policy.decide(self.request("system.run_shell", {"command": "anything"}))
        malformed = self.policy.decide(self.request("system.shutdown_schedule", {"seconds": True}))
        self.assertEqual(unknown.outcome, "deny")
        self.assertIn("unknown action", unknown.reason)
        self.assertEqual(malformed.outcome, "deny")

    def test_parameter_sensitive_app_classification(self):
        known = self.policy.decide(self.request("app.open", {"target_kind": "known_app", "target": "notepad"}))
        arbitrary_uri = self.policy.decide(self.request("app.open", {"target_kind": "uri", "target": "custom:payload"}))
        self.assertEqual((known.level, known.outcome), (PermissionLevel.GREEN, "allow"))
        self.assertEqual((arbitrary_uri.level, arbitrary_uri.outcome), (PermissionLevel.YELLOW, "confirm"))

    def test_caller_cannot_supply_or_lower_risk_level(self):
        # ActionRequest has no caller_level argument; the central registry controls risk.
        with self.assertRaises(TypeError):
            ActionRequest("system.empty_recycle_bin", {}, self.voice, "ctx", caller_level=PermissionLevel.GREEN)
        self.assertEqual(self.policy.decide(self.request("system.empty_recycle_bin")).outcome, "deny")

    def test_unissued_or_wrong_authority_source_is_denied(self):
        foreign_authority = SourceAuthority({"voice"})
        forged = foreign_authority.issue("voice")
        request = self.request("system.dark_mode", {"dark": True}, forged)
        decision = self.policy.decide(request)
        self.assertEqual(decision.outcome, "deny")
        self.assertIn("trusted authority", decision.reason)

    def test_source_allowlist_blocks_plugin_from_internal_undo_action(self):
        request = self.request("undo.execute", {"effect": "move_back", "target": "x"}, self.plugin)
        decision = self.policy.decide(request)
        self.assertEqual(decision.outcome, "deny")
        self.assertIn("not permitted", decision.reason)

    def test_registry_rejects_extra_missing_or_wrong_typed_parameters(self):
        cases = [
            self.request("file.move", {"source": "a"}),
            self.request("file.move", {"source": "a", "destination": "b", "extra": 1}),
            self.request("file.move", {"source": [], "destination": "b"}),
        ]
        for request in cases:
            with self.subTest(params=request.params):
                self.assertEqual(self.policy.decide(request).outcome, "deny")

    def test_registry_rejects_duplicate_and_invalid_definitions(self):
        definition = ActionDefinition("example.action", PermissionLevel.GREEN, {}, frozenset({"voice"}), lambda p: "ok")
        with self.assertRaises(ValueError):
            ActionRegistry([definition, definition])
        with self.assertRaises(ValueError):
            ActionRegistry([ActionDefinition("no.sources", PermissionLevel.GREEN, {}, frozenset(), lambda p: "x")])

    def test_composite_inherits_strictest_decision(self):
        green = self.policy.decide(self.request("system.dark_mode", {"dark": False}))
        yellow = self.policy.decide(self.request("file.move", {"source": "a", "destination": "b"}))
        red = self.policy.decide(self.request("system.empty_recycle_bin"))
        self.assertEqual(self.policy.composite_level([green, yellow]), PermissionLevel.YELLOW)
        self.assertEqual(self.policy.composite_level([green, yellow, red]), PermissionLevel.RED)
        with self.assertRaises(ValueError):
            self.policy.composite_level([])

    def test_parameter_mapping_in_definition_is_immutable(self):
        definition = self.policy.registry.get("file.move")
        with self.assertRaises(TypeError):
            definition.parameter_schema["source"] = lambda value: True


if __name__ == "__main__":
    unittest.main()
