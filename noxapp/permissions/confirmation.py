"""Single-use confirmation, reservation, and final execution-gate lifecycle.

No caller-provided handler is invoked while this manager lock is held. The
dispatcher must claim an authorization immediately before invoking its handler.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from .models import ActionRequest, PermissionDecision
from .policy import PermissionPolicy


class ConfirmationToken:
    """Opaque single-use prompt token; manager also verifies object identity."""

    __slots__ = ("_token_id", "_sealed")

    def __init__(self, token_id):
        object.__setattr__(self, "_token_id", token_id)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("ConfirmationToken is immutable")
        object.__setattr__(self, name, value)

    def __repr__(self):
        return "ConfirmationToken(<opaque>)"


class AuthorizationResult:
    """Immutable authorization capability issued only after a valid YELLOW acceptance."""

    __slots__ = ("_authorization_id", "request_fingerprint", "context_id", "registry_version", "policy_version", "_sealed")

    def __init__(self, authorization_id, request_fingerprint, context_id, registry_version, policy_version):
        object.__setattr__(self, "_authorization_id", authorization_id)
        object.__setattr__(self, "request_fingerprint", request_fingerprint)
        object.__setattr__(self, "context_id", context_id)
        object.__setattr__(self, "registry_version", registry_version)
        object.__setattr__(self, "policy_version", policy_version)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("AuthorizationResult is immutable")
        object.__setattr__(self, name, value)

    def __repr__(self):
        return "AuthorizationResult(<opaque>, context=%r)" % self.context_id


class ExecutionClaim:
    """Opaque one-use claim proving the dispatcher crossed the final execution gate."""

    __slots__ = ("_claim_id", "_sealed")

    def __init__(self, claim_id):
        object.__setattr__(self, "_claim_id", claim_id)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("ExecutionClaim is immutable")
        object.__setattr__(self, name, value)

    def __repr__(self):
        return "ExecutionClaim(<opaque>)"


@dataclass(frozen=True)
class ConfirmationPrompt:
    token: ConfirmationToken
    text: str
    expires_at: float
    request_fingerprint: str


class PlanConfirmationToken:
    """Opaque one-use token for an exact ordered action plan."""

    __slots__ = ("_token_id", "_sealed")

    def __init__(self, token_id):
        object.__setattr__(self, "_token_id", token_id)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("PlanConfirmationToken is immutable")
        object.__setattr__(self, name, value)

    def __repr__(self):
        return "PlanConfirmationToken(<opaque>)"


@dataclass(frozen=True)
class PlanConfirmationPrompt:
    token: PlanConfirmationToken
    text: str
    expires_at: float
    plan_fingerprint: str


@dataclass(frozen=True)
class ConfirmationResult:
    status: str
    value: object = None


@dataclass
class _Record:
    request: ActionRequest
    decision: PermissionDecision
    expires_at: float
    state: str
    record_id: str
    token: ConfirmationToken | None = None
    authorization: AuthorizationResult | None = None
    claim: ExecutionClaim | None = None
    handler_started: bool = False
    context_lease: object | None = None


@dataclass
class _PlanRecord:
    requests: tuple[ActionRequest, ...]
    decisions: tuple[PermissionDecision, ...]
    fingerprint: str
    expires_at: float
    token: PlanConfirmationToken
    context_lease: object | None = None


class ConfirmationManager:
    """Manage PENDING → AUTHORIZED → RESERVED → RUNNING → COMPLETE/FAILED."""

    def __setattr__(self, name, value):
        if name == "_policy" and hasattr(self, name):
            raise AttributeError("confirmation policy is immutable after construction")
        object.__setattr__(self, name, value)

    def __init__(self, policy: PermissionPolicy, ttl_seconds=20.0, clock=time.monotonic,
                 max_pending_prompts=1024):
        if not isinstance(ttl_seconds, (int, float)) or isinstance(ttl_seconds, bool) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        if (isinstance(max_pending_prompts, bool) or not isinstance(max_pending_prompts, int)
                or max_pending_prompts < 1):
            raise ValueError("max_pending_prompts must be a positive integer")
        self._policy = policy
        self._ttl = float(ttl_seconds)
        self._max_pending_prompts = max_pending_prompts
        self._clock = clock
        self._lock = threading.RLock()
        self._records = {}
        self._tokens = {}
        self._cancelled_contexts = OrderedDict()
        self._terminal = OrderedDict()
        self._plans = {}
        self._terminal_limit = 1024
        self._cancelled_context_limit = 4096

    @property
    def policy(self):
        """The exact policy instance that owns this manager's authorization state."""
        return self._policy

    def request(self, request: ActionRequest) -> tuple[PermissionDecision, ConfirmationPrompt | None]:
        """Evaluate a request and issue a token only for a current YELLOW decision."""
        if not isinstance(request, ActionRequest):
            raise TypeError("request must be an ActionRequest")
        decision = self._policy.decide(request)  # classifiers/describers run outside the manager lock
        with self._lock:
            self._expire_due_locked()
            if request.context_id in self._cancelled_contexts:
                denied = PermissionDecision(request.action_id, decision.level, "deny", "authorization context is cancelled",
                                            request.fingerprint, decision.registry_version,
                                            policy_version=decision.policy_version)
                return denied, None
            if decision.outcome != "confirm":
                return decision, None
            if self._pending_prompt_count_locked() >= self._max_pending_prompts:
                denied = PermissionDecision(request.action_id, decision.level, "deny",
                                            "confirmation capacity exhausted", request.fingerprint,
                                            decision.registry_version, policy_version=decision.policy_version)
                return denied, None
            token = ConfirmationToken(secrets.token_urlsafe(32))
            expires_at = self._clock() + self._ttl
            lease = self._policy.authority.lease_context(request.context_id)
            record = _Record(request, decision, expires_at, "PENDING", token._token_id,
                             token=token, context_lease=lease)
            self._records[token._token_id] = record
            self._tokens[token._token_id] = token
            return decision, ConfirmationPrompt(token, decision.confirmation_text, expires_at, request.fingerprint)

    def authorize_green(self, request: ActionRequest) -> ConfirmationResult:
        """Issue a version-bound single-use authorization for an allowed GREEN request."""
        if not isinstance(request, ActionRequest):
            return ConfirmationResult("invalid_request")
        decision = self._policy.decide(request)
        with self._policy.version_guard() as policy_version:
            with self._policy.registry.version_guard() as registry_version:
                with self._lock:
                    self._expire_due_locked()
                    if request.context_id in self._cancelled_contexts:
                        return ConfirmationResult("cancelled")
                    if decision.outcome != "allow":
                        return ConfirmationResult("denied")
                    if decision.registry_version != registry_version or decision.policy_version != policy_version:
                        return ConfirmationResult("stale")
                    auth = AuthorizationResult(secrets.token_urlsafe(32), request.fingerprint, request.context_id,
                                               registry_version, policy_version)
                    lease = self._policy.authority.lease_context(request.context_id)
                    self._records[auth._authorization_id] = _Record(
                        request, decision, self._clock() + self._ttl, "AUTHORIZED", auth._authorization_id,
                        authorization=auth, context_lease=lease)
                    return ConfirmationResult("authorized", auth)

    def request_plan(self, requests: tuple[ActionRequest, ...], plan_fingerprint: str,
                     prompt_text: str) -> ConfirmationResult:
        """Create one exact-plan prompt after independently evaluating each child."""
        if (not isinstance(requests, tuple) or not requests or
                any(not isinstance(request, ActionRequest) for request in requests) or
                not isinstance(plan_fingerprint, str) or not plan_fingerprint or
                not isinstance(prompt_text, str) or not prompt_text.strip()):
            return ConfirmationResult("invalid_plan")
        decisions = tuple(self._policy.decide(request) for request in requests)
        if any(decision.outcome == "deny" for decision in decisions):
            return ConfirmationResult("denied")
        if not any(decision.outcome == "confirm" for decision in decisions):
            return ConfirmationResult("not_required")
        if len({request.context_id for request in requests}) != 1:
            return ConfirmationResult("invalid_plan")
        with self._lock:
            self._expire_due_locked()
            context_id = requests[0].context_id
            if context_id in self._cancelled_contexts:
                return ConfirmationResult("cancelled")
            if self._pending_prompt_count_locked() >= self._max_pending_prompts:
                return ConfirmationResult("capacity_exhausted")
            token = PlanConfirmationToken(secrets.token_urlsafe(32))
            expires_at = self._clock() + self._ttl
            lease = self._policy.authority.lease_context(context_id)
            self._plans[token._token_id] = _PlanRecord(requests, decisions, plan_fingerprint,
                                                       expires_at, token, lease)
            return ConfirmationResult("confirmation_required",
                                      PlanConfirmationPrompt(token, prompt_text, expires_at, plan_fingerprint))

    def accept_plan(self, token: PlanConfirmationToken, current_requests: tuple[ActionRequest, ...],
                    current_plan_fingerprint: str) -> ConfirmationResult:
        if not isinstance(current_requests, tuple) or any(not isinstance(r, ActionRequest) for r in current_requests):
            return ConfirmationResult("invalid_plan")
        current_decisions = tuple(self._policy.decide(request) for request in current_requests)
        with self._policy.version_guard() as policy_version:
            with self._policy.registry.version_guard() as registry_version:
                with self._lock:
                    self._expire_due_locked()
                    record = self._plans.get(getattr(token, "_token_id", None)) if isinstance(token, PlanConfirmationToken) else None
                    if record is None or record.token is not token:
                        return ConfirmationResult("replayed" if self._terminal.get(getattr(token, "_token_id", None)) == "accepted" else "unknown")
                    if self._clock() >= record.expires_at:
                        self._plans.pop(token._token_id, None)
                        self._record_terminal(token._token_id, "expired")
                        return ConfirmationResult("expired")
                    if record.requests[0].context_id in self._cancelled_contexts:
                        self._plans.pop(token._token_id, None)
                        self._record_terminal(token._token_id, "cancelled")
                        return ConfirmationResult("cancelled")
                    if (record.fingerprint != current_plan_fingerprint or len(record.requests) != len(current_requests)
                            or any(old.fingerprint != new.fingerprint for old, new in zip(record.requests, current_requests))):
                        self._plans.pop(token._token_id, None)
                        self._record_terminal(token._token_id, "stale")
                        return ConfirmationResult("stale")
                    if any(not self._versions_match(old, new, registry_version, policy_version)
                           for old, new in zip(record.decisions, current_decisions)):
                        self._plans.pop(token._token_id, None)
                        self._record_terminal(token._token_id, "stale")
                        return ConfirmationResult("stale")
                    authorizations = []
                    for request, decision in zip(record.requests, record.decisions):
                        authorization = AuthorizationResult(secrets.token_urlsafe(32), request.fingerprint,
                                                            request.context_id, registry_version, policy_version)
                        self._records[authorization._authorization_id] = _Record(
                            request, decision, record.expires_at, "AUTHORIZED", authorization._authorization_id,
                            authorization=authorization, context_lease=record.context_lease)
                        authorizations.append(authorization)
                    self._plans.pop(token._token_id, None)
                    self._record_terminal(token._token_id, "accepted")
                    return ConfirmationResult("authorized", tuple(authorizations))

    def cancel_plan(self, token: PlanConfirmationToken) -> ConfirmationResult:
        with self._lock:
            if not isinstance(token, PlanConfirmationToken):
                return ConfirmationResult("unknown")
            record = self._plans.get(token._token_id)
            if record is None or record.token is not token:
                return ConfirmationResult(self._terminal.get(token._token_id, "unknown"))
            self._plans.pop(token._token_id, None)
            self._record_terminal(token._token_id, "cancelled")
            return ConfirmationResult("cancelled")

    def accept_green_plan(self, requests: tuple[ActionRequest, ...], plan_fingerprint: str) -> ConfirmationResult:
        """Authorize each independently allowed child in a GREEN-only exact plan."""
        if not isinstance(requests, tuple) or not requests:
            return ConfirmationResult("invalid_plan")
        decisions = tuple(self._policy.decide(request) for request in requests)
        with self._policy.version_guard() as policy_version:
            with self._policy.registry.version_guard() as registry_version:
                with self._lock:
                    self._expire_due_locked()
                    if any(request.context_id in self._cancelled_contexts for request in requests):
                        return ConfirmationResult("cancelled")
                    if any(d.outcome != "allow" or d.registry_version != registry_version or d.policy_version != policy_version for d in decisions):
                        return ConfirmationResult("stale")
                    auths = []
                    lease = self._policy.authority.lease_context(requests[0].context_id)
                    for request, decision in zip(requests, decisions):
                        auth = AuthorizationResult(secrets.token_urlsafe(32), request.fingerprint,
                                                   request.context_id, registry_version, policy_version)
                        self._records[auth._authorization_id] = _Record(
                            request, decision, self._clock() + self._ttl, "AUTHORIZED", auth._authorization_id,
                            authorization=auth, context_lease=lease)
                        auths.append(auth)
                    return ConfirmationResult("authorized", tuple(auths))

    def accept(self, token: ConfirmationToken, current_request: ActionRequest) -> ConfirmationResult:
        """Atomically consume a prompt and return an immutable one-use authorization."""
        if not isinstance(current_request, ActionRequest):
            return ConfirmationResult("invalid_request")
        current_decision = self._policy.decide(current_request)  # no policy callback while manager lock is held
        with self._policy.version_guard() as policy_version:
            with self._policy.registry.version_guard() as registry_version:
                with self._lock:
                    self._expire_due_locked()
                    record, failure = self._pending_token(token)
                    if failure:
                        return ConfirmationResult("replayed" if failure == "accepted" else failure)
                    if self._clock() >= record.expires_at:
                        self._finish(record, "expired")
                        return ConfirmationResult("expired")
                    if record.request.context_id in self._cancelled_contexts:
                        self._finish(record, "cancelled")
                        return ConfirmationResult("cancelled")
                    if current_request.fingerprint != record.request.fingerprint:
                        self._finish(record, "stale")
                        return ConfirmationResult("stale")
                    if not self._versions_match(record.decision, current_decision, registry_version, policy_version):
                        self._finish(record, "stale")
                        return ConfirmationResult("stale")
                    authorization = AuthorizationResult(secrets.token_urlsafe(32), record.request.fingerprint,
                                                        record.request.context_id, registry_version, policy_version)
                    record.authorization = authorization
                    record.context_lease = self._policy.authority.lease_context(record.request.context_id)
                    self._records.pop(record.record_id, None)
                    record.record_id = authorization._authorization_id
                    self._records[record.record_id] = record
                    record.state = "AUTHORIZED"
                    self._tokens.pop(token._token_id, None)
                    self._record_terminal(token._token_id, "accepted")
                    return ConfirmationResult("authorized", authorization)

    def claim_execution(self, authorization: AuthorizationResult,
                        current_request: ActionRequest) -> ConfirmationResult:
        """Atomically reserve one authorization before audit preflight."""
        if not isinstance(current_request, ActionRequest):
            return ConfirmationResult("invalid_request")
        current_decision = self._policy.decide(current_request)
        with self._policy.version_guard() as policy_version:
            with self._policy.registry.version_guard() as registry_version:
                with self._lock:
                    self._expire_due_locked()
                    record = self._authorization_record(authorization)
                    if record is None:
                        return ConfirmationResult(self._terminal.get(getattr(authorization, "_authorization_id", None), "unknown"))
                    if record.state != "AUTHORIZED":
                        return ConfirmationResult(record.state.lower())
                    if record.request.context_id in self._cancelled_contexts:
                        self._finish(record, "cancelled")
                        return ConfirmationResult("cancelled")
                    if self._clock() >= record.expires_at:
                        self._finish(record, "expired")
                        return ConfirmationResult("expired")
                    if current_request.fingerprint != record.request.fingerprint:
                        self._finish(record, "stale")
                        return ConfirmationResult("stale")
                    if not self._versions_match(record.decision, current_decision, registry_version, policy_version):
                        self._finish(record, "stale")
                        return ConfirmationResult("stale")
                    claim = ExecutionClaim(secrets.token_urlsafe(32))
                    record.claim = claim
                    record.state = "RESERVED"
                    return ConfirmationResult("claimed", claim)

    def start_execution(self, claim: ExecutionClaim, current_request: ActionRequest) -> ConfirmationResult:
        """Final atomic gate after required audit preflight; accepts no handler callback."""
        if not isinstance(current_request, ActionRequest):
            return ConfirmationResult("invalid_request")
        decision = self._policy.decide(current_request)
        with self._policy.version_guard() as policy_version:
            with self._policy.registry.version_guard() as registry_version:
                with self._lock:
                    self._expire_due_locked()
                    record = self._claim_record(claim)
                    if record is None:
                        return ConfirmationResult(self._terminal.get(getattr(claim, "_claim_id", None), "unknown"))
                    if record.state != "RESERVED":
                        return ConfirmationResult("replayed")
                    if record.request.context_id in self._cancelled_contexts:
                        self._finish(record, "cancelled")
                        return ConfirmationResult("cancelled")
                    if self._clock() >= record.expires_at:
                        self._finish(record, "expired")
                        return ConfirmationResult("expired")
                    if current_request.fingerprint != record.request.fingerprint:
                        self._finish(record, "stale")
                        return ConfirmationResult("stale")
                    if not self._versions_match(record.decision, decision, registry_version, policy_version):
                        self._finish(record, "stale")
                        return ConfirmationResult("stale")
                    record.state = "RUNNING"
                    return ConfirmationResult("running", record.request)

    def finish_execution(self, claim: ExecutionClaim, failed: bool = False) -> ConfirmationResult:
        """Mark a RUNNING handler terminal without invoking caller code."""
        if not isinstance(failed, bool):
            return ConfirmationResult("invalid_status")
        with self._lock:
            record = self._claim_record(claim)
            if record is None:
                return ConfirmationResult(self._terminal.get(getattr(claim, "_claim_id", None), "unknown"))
            if record.state != "RUNNING":
                return ConfirmationResult("replayed")
            self._finish(record, "failed" if failed else "complete")
            return ConfirmationResult("failed" if failed else "complete")

    def cancel_authorization(self, authorization: AuthorizationResult) -> ConfirmationResult:
        """Revoke one authorization/reservation after a failed required audit write."""
        with self._lock:
            record = self._authorization_record(authorization)
            if record is None:
                return ConfirmationResult("unknown")
            if record.state not in {"AUTHORIZED", "RESERVED"}:
                return ConfirmationResult(record.state.lower())
            self._finish(record, "cancelled")
            return ConfirmationResult("cancelled")

    def reject(self, token: ConfirmationToken) -> ConfirmationResult:
        with self._lock:
            self._expire_due_locked()
            record, failure = self._pending_token(token)
            if failure:
                return ConfirmationResult(failure)
            if self._clock() >= record.expires_at:
                self._finish(record, "expired")
                return ConfirmationResult("expired")
            if record.request.context_id in self._cancelled_contexts:
                self._finish(record, "cancelled")
                return ConfirmationResult("cancelled")
            self._finish(record, "rejected")
            return ConfirmationResult("rejected")

    def expire_due(self) -> int:
        with self._lock:
            return self._expire_due_locked()

    def cancel_context(self, context_id: str) -> int:
        """Cancel pending/authorized records. RUNNING work is not rolled back or awaited."""
        if not isinstance(context_id, str) or not context_id.strip():
            raise ValueError("context_id must be non-empty")
        with self._lock:
            self._cancelled_contexts[context_id] = None
            self._cancelled_contexts.move_to_end(context_id)
            while len(self._cancelled_contexts) > self._cancelled_context_limit:
                self._cancelled_contexts.popitem(last=False)
            self._expire_due_locked()
            affected = 0
            for record in tuple(self._records.values()):
                if record.request.context_id != context_id or record.state not in {"PENDING", "AUTHORIZED", "RESERVED"}:
                    continue
                if record.token:
                    self._tokens.pop(record.token._token_id, None)
                self._finish(record, "cancelled")
                affected += 1
            for key, plan in tuple(self._plans.items()):
                if plan.requests[0].context_id == context_id:
                    self._plans.pop(key, None)
                    self._record_terminal(key, "cancelled")
                    affected += 1
            return affected

    def context_cancelled(self, context_id: str) -> bool:
        with self._lock:
            return context_id in self._cancelled_contexts

    def is_expired(self, expires_at: float) -> bool:
        return self._clock() >= expires_at

    def pending_count(self) -> int:
        with self._lock:
            return sum(record.state == "PENDING" for record in self._records.values())

    def _pending_prompt_count_locked(self):
        return (sum(record.state == "PENDING" for record in self._records.values())
                + len(self._plans))

    def _pending_token(self, token):
        if not isinstance(token, ConfirmationToken):
            return None, "unknown"
        record = self._records.get(token._token_id)
        if record is None or self._tokens.get(token._token_id) is not token or record.token is not token:
            return None, self._terminal.get(token._token_id, "unknown")
        if record.state != "PENDING":
            return None, record.state.lower()
        return record, None

    def _expire_due_locked(self):
        """Discard expired non-running records on every lifecycle operation.

        Terminal IDs remain in the bounded replay cache. RUNNING handlers are
        deliberately excluded because expiry cannot roll back admitted work.
        Caller must hold ``_lock``.
        """
        now = self._clock()
        due = [record for record in self._records.values()
               if record.state in {"PENDING", "AUTHORIZED", "RESERVED"} and now >= record.expires_at]
        for record in due:
            if record.token:
                self._tokens.pop(record.token._token_id, None)
            self._finish(record, "expired")
        due_plans = [record for record in self._plans.values() if now >= record.expires_at]
        for record in due_plans:
            self._plans.pop(record.token._token_id, None)
            self._record_terminal(record.token._token_id, "expired")
        return len(due) + len(due_plans)

    def _authorization_record(self, authorization):
        if not isinstance(authorization, AuthorizationResult):
            return None
        record = self._records.get(authorization._authorization_id)
        return record if record is not None and record.authorization is authorization else None

    def _claim_record(self, claim):
        if not isinstance(claim, ExecutionClaim):
            return None
        for record in self._records.values():
            if record.claim is claim:
                return record
        return None

    @staticmethod
    def _versions_match(original, current, registry_version, policy_version):
        return (current.action_id == original.action_id
                and current.level == original.level
                and current.confirmation_text == original.confirmation_text
                and current.outcome == original.outcome
                and current.outcome in {"allow", "confirm"}
                and current.request_fingerprint == original.request_fingerprint
                and current.registry_version == original.registry_version == registry_version
                and current.policy_version == original.policy_version == policy_version)

    def _finish(self, record, state):
        record.state = state.upper()
        self._records.pop(record.record_id, None)
        if record.claim:
            self._record_terminal(record.claim._claim_id, state)
        if record.token:
            self._tokens.pop(record.token._token_id, None)
        self._record_terminal(record.record_id, state)

    def _record_terminal(self, key, status):
        self._terminal[key] = status
        self._terminal.move_to_end(key)
        while len(self._terminal) > self._terminal_limit:
            self._terminal.popitem(last=False)
