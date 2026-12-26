"""Default-deny permission policy over a validated action registry."""

from .models import ActionRequest, PermissionDecision, PermissionLevel, SourceAuthority
from .registry import ActionRegistry, ActionValidationError
from contextlib import contextmanager
import threading


class PermissionPolicy:
    def __init__(self, registry: ActionRegistry, authority: SourceAuthority, version=1):
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError("policy version must be a positive integer")
        self._registry = registry
        self._authority = authority
        self._version = version
        self._lock = threading.RLock()

    def __setattr__(self, name, value):
        if name in {"_registry", "_authority"} and hasattr(self, name):
            raise AttributeError("policy dependencies are immutable after construction")
        object.__setattr__(self, name, value)

    @property
    def registry(self):
        """The registry fixed at composition time; exposed for read-only inspection."""
        return self._registry

    @property
    def authority(self):
        """The source authority fixed at composition time."""
        return self._authority

    @property
    def version(self):
        with self._lock:
            return self._version

    def bump_version(self):
        """Mark a centrally applied policy change so outstanding approvals become stale."""
        with self._lock:
            self._version += 1
            return self._version

    @contextmanager
    def version_guard(self):
        with self._lock:
            yield self._version

    def decide(self, request: ActionRequest) -> PermissionDecision:
        with self._lock:
            policy_version = self._version
            registry = self._registry
            authority = self._authority
        registry_version, registry_definitions = registry.snapshot()
        try:
            definition = registry.validate(request, authority, (registry_version, registry_definitions))
            level = definition.classify(request.params)
            reason = "classified by action registry"
            if level is PermissionLevel.RED:
                outcome = "deny"
                reason = "RED actions are denied by default"
                confirmation = None
            elif level is PermissionLevel.YELLOW:
                outcome = "confirm"
                reason = "explicit user confirmation required"
                confirmation = definition.description(request.params)
            else:
                outcome = "allow"
                confirmation = None
            return PermissionDecision(request.action_id, level, outcome, reason, request.fingerprint,
                                      registry_version, confirmation, policy_version)
        except (ActionValidationError, TypeError, ValueError, KeyError) as exc:
            return PermissionDecision(request.action_id, PermissionLevel.RED, "deny", str(exc),
                                      request.fingerprint, registry_version, policy_version=policy_version)

    @staticmethod
    def composite_level(decisions):
        decisions = tuple(decisions)
        if not decisions:
            raise ValueError("a composite plan must contain at least one action")
        if any(not isinstance(item, PermissionDecision) for item in decisions):
            raise TypeError("composite entries must be PermissionDecision values")
        return max(item.level for item in decisions)
