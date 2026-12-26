"""Stable presentation boundary for replaceable Nox character packages.

The current PaintMixin/Sprites implementation remains the active renderer. This
module defines the interface for later adapters; it does not load external code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Callable, Protocol


CHARACTER_API_VERSION = "1.1"


class AnimationPriority(IntEnum):
    IDLE = 0
    STATE = 10
    EXPRESSION = 20
    USER_EVENT = 30
    SYSTEM_EVENT = 40


class CompletionReason(IntEnum):
    """Why an accepted one-shot event stopped being active."""

    COMPLETED = 0
    INTERRUPTED = 1
    CANCELLED = 2
    SHUTDOWN = 3


# Preserve the API 1.0 callback contract: it reports successful natural completion
# and interruption. Cancellation and shutdown are reported through on_end only.
LEGACY_CALLBACK_REASONS = frozenset({CompletionReason.COMPLETED, CompletionReason.INTERRUPTED})


@dataclass(frozen=True)
class CharacterEvent:
    name: str
    priority: AnimationPriority = AnimationPriority.STATE
    transition_ms: int = 160
    loop: bool | None = None
    one_shot: bool = False
    callback: Callable[[str], None] | None = field(default=None, compare=False, repr=False)
    # Appended after API 1.0 fields to preserve positional constructor compatibility.
    on_end: Callable[[CompletionReason], None] | None = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("event name must be non-empty")
        if not isinstance(self.priority, AnimationPriority):
            raise TypeError("priority must be AnimationPriority")
        if isinstance(self.transition_ms, bool) or not isinstance(self.transition_ms, int) or self.transition_ms < 0:
            raise ValueError("transition_ms must be a non-negative integer")
        if self.loop is not None and not isinstance(self.loop, bool):
            raise TypeError("loop must be bool or None")
        if not isinstance(self.one_shot, bool):
            raise TypeError("one_shot must be bool")
        if self.callback is not None and not callable(self.callback):
            raise TypeError("callback must be callable or None")
        if self.on_end is not None and not callable(self.on_end):
            raise TypeError("on_end must be callable or None")


class CharacterHost(Protocol):
    """Limited presentation callbacks; no access to the Nox window or privileged services."""

    def request_repaint(self) -> None: ...

    def schedule_callback(self, delay_ms: int, callback: Callable[[], None]) -> object: ...

    def cancel_callback(self, handle: object) -> None: ...


class Character(ABC):
    """Presentation-only character contract. Painter and rectangle are Qt objects at runtime."""

    api_version = CHARACTER_API_VERSION

    @abstractmethod
    def attach(self, host: CharacterHost, viewport_size: tuple[int, int]) -> None:
        """Attach once to the narrow host adapter and initialize renderer resources."""

    @abstractmethod
    def play(self, event: CharacterEvent) -> bool:
        """Play a named event; return False for unsupported names so the host can fall back."""

    @abstractmethod
    def set_expression(self, name: str, transition_ms: int = 160) -> bool:
        """Set an expression, returning False when unsupported."""

    @abstractmethod
    def set_state(self, name: str) -> bool:
        """Set a persistent character state such as idle/listening/thinking/talking/sleep."""

    @abstractmethod
    def tick(self, monotonic_seconds: float) -> None:
        """Advance time-based animation; called by the host's UI event loop."""

    @abstractmethod
    def paint(self, painter: object, viewport: object, monotonic_seconds: float) -> None:
        """Draw into the host-provided painter/viewport without taking ownership of either."""

    @abstractmethod
    def shutdown(self) -> None:
        """Stop callbacks/animation and release owned resources; safe to call more than once."""

    def cancel(self, name: str | None = None, priority: AnimationPriority | None = None,
               transition_ms: int | None = None) -> bool:
        """Release an active event. The default implementation reports unsupported."""
        return False

    def set_speech_level(self, level: float | None) -> None:
        """Receive a normalized speech envelope (0..1); None means no speech signal."""
        return None

    def capabilities(self) -> frozenset[str]:
        """Return implemented optional feature IDs; older characters default to none."""
        return frozenset()
