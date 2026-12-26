"""Allowlisted action definitions, parameter validation, and risk classification."""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
import threading
from types import MappingProxyType
from types import MappingProxyType
from typing import Callable, Mapping

from .models import ActionRequest, PermissionLevel, SourceAuthority


class ActionValidationError(ValueError):
    pass


def _is_text(value):
    return isinstance(value, str) and bool(value.strip())


def _is_bool(value):
    return isinstance(value, bool)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_string_list(value):
    return isinstance(value, tuple) and all(isinstance(item, str) for item in value)


@dataclass(frozen=True)
class ActionDefinition:
    action_id: str
    level: PermissionLevel
    parameter_schema: Mapping[str, Callable[[object], bool]]
    sources: frozenset[str]
    description: Callable[[Mapping[str, object]], str]
    classifier: Callable[[Mapping[str, object]], PermissionLevel] | None = None
    executor_key: str | None = None

    def __post_init__(self):
        if not isinstance(self.action_id, str) or not self.action_id:
            raise ValueError("action_id is required")
        if not isinstance(self.level, PermissionLevel):
            raise TypeError("level must be a PermissionLevel")
        object.__setattr__(self, "parameter_schema", MappingProxyType(dict(self.parameter_schema)))
        object.__setattr__(self, "sources", frozenset(self.sources))

    def classify(self, params):
        level = self.classifier(params) if self.classifier else self.level
        if not isinstance(level, PermissionLevel):
            raise ActionValidationError("classifier returned an invalid permission level")
        return max(self.level, level)


class ActionRegistry:
    def __init__(self, definitions=(), version=1):
        self._version = int(version)
        if self._version < 1:
            raise ValueError("registry version must be positive")
        self._definitions = {}
        self._lock = threading.RLock()
        for definition in definitions:
            self.register(definition)
        self._version = int(version)

    @property
    def version(self):
        with self._lock:
            return self._version

    @contextmanager
    def version_guard(self):
        """Hold registry mutations while a caller validates a version-bound transition."""
        with self._lock:
            yield self._version

    def register(self, definition: ActionDefinition):
        if not isinstance(definition, ActionDefinition):
            raise TypeError("definition must be an ActionDefinition")
        if not definition.sources:
            raise ValueError("an action must allow at least one source")
        with self._lock:
            if definition.action_id in self._definitions:
                raise ValueError("duplicate action id: %s" % definition.action_id)
            self._definitions[definition.action_id] = definition
            self._version += 1

    def get(self, action_id):
        with self._lock:
            return self._definitions.get(action_id)

    def snapshot(self):
        with self._lock:
            return self._version, MappingProxyType(dict(self._definitions))

    def validate(self, request: ActionRequest, authority: SourceAuthority, snapshot=None) -> ActionDefinition:
        if not isinstance(request, ActionRequest):
            raise ActionValidationError("request must be an ActionRequest")
        if not authority.recognizes(request.source, request.source_name):
            raise ActionValidationError("source identity was not issued by the trusted authority")
        definitions = snapshot[1] if snapshot is not None else self.snapshot()[1]
        definition = definitions.get(request.action_id)
        if definition is None:
            raise ActionValidationError("unknown action id: %s" % request.action_id)
        if request.source_name not in definition.sources:
            raise ActionValidationError("source is not permitted to request %s" % request.action_id)
        expected = definition.parameter_schema
        missing = set(expected) - set(request.params)
        extra = set(request.params) - set(expected)
        if missing or extra:
            raise ActionValidationError("parameter keys mismatch (missing=%s, extra=%s)" %
                                        (sorted(missing), sorted(extra)))
        for name, validator in expected.items():
            try:
                valid = validator(request.params[name])
            except Exception as exc:
                raise ActionValidationError("invalid parameter %s: %s" % (name, exc)) from exc
            if not valid:
                raise ActionValidationError("invalid parameter: %s" % name)
        return definition

    def definitions(self):
        with self._lock:
            return tuple(self._definitions.values())


def _known_app_level(params):
    return PermissionLevel.GREEN if params["target_kind"] == "known_app" else PermissionLevel.YELLOW


def _routine_level(params):
    return PermissionLevel.YELLOW


def _chain_level(params):
    return PermissionLevel.GREEN


def build_default_registry():
    """Initial reviewed classifications; composite step classification is refined by dispatcher stage."""
    user = frozenset({"voice", "routine", "chain", "plugin", "internal", "undo"})
    pc = frozenset({"voice", "routine", "chain", "internal", "undo"})
    definitions = [
        ActionDefinition("app.open", PermissionLevel.GREEN, {"target_kind": lambda v: v in {"known_app", "uri", "url"},
                          "target": _is_text}, user,
                        lambda p: "Open %s" % p["target"], classifier=_known_app_level),
        ActionDefinition("app.close_process", PermissionLevel.YELLOW,
                          {"process_name": _is_text}, pc, lambda p: "Close %s" % p["process_name"]),
        ActionDefinition("window.close", PermissionLevel.YELLOW,
                          {"target": _is_text}, pc, lambda p: "Close window %s" % p["target"]),
        ActionDefinition("window.layout", PermissionLevel.GREEN,
                          {"operation": lambda v: v in {"snap", "move_monitor", "maximize", "minimize", "focus", "show_desktop"},
                           "target": lambda v: v is None or isinstance(v, str)}, pc,
                          lambda p: "%s window" % p["operation"]),
        ActionDefinition("keyboard.press", PermissionLevel.YELLOW,
                          {"keys": _is_string_list}, pc, lambda p: "Press requested keys"),
        ActionDefinition("keyboard.scroll", PermissionLevel.YELLOW,
                          {"amount": _is_int}, pc, lambda p: "Scroll the active window"),
        ActionDefinition("keyboard.type", PermissionLevel.YELLOW,
                          {"text": _is_text}, pc, lambda p: "Type text into the active window"),
        ActionDefinition("dictation.start", PermissionLevel.YELLOW, {}, pc, lambda p: "Start dictation"),
        ActionDefinition("clipboard.paste", PermissionLevel.YELLOW,
                          {"target": lambda v: v is None or _is_text(v), "plain": _is_bool}, user,
                          lambda p: "Paste clipboard%s" % (" as plain text" if p["plain"] else "")),
        ActionDefinition("system.lock", PermissionLevel.YELLOW, {}, pc, lambda p: "Lock the PC"),
        ActionDefinition("system.sleep", PermissionLevel.YELLOW, {}, pc, lambda p: "Put the PC to sleep"),
        ActionDefinition("system.shutdown_schedule", PermissionLevel.YELLOW,
                          {"seconds": lambda v: _is_int(v) and 1 <= v <= 86400}, pc,
                          lambda p: "Schedule PC shutdown in %d seconds" % p["seconds"]),
        ActionDefinition("system.dark_mode", PermissionLevel.GREEN,
                          {"dark": _is_bool}, pc, lambda p: "Change dark mode"),
        ActionDefinition("system.open_settings", PermissionLevel.GREEN,
                          {"name": lambda v: v in {"wifi", "wi-fi", "network", "bluetooth", "display", "sound", "battery",
                                                   "apps", "windows update", "update", "notifications", "night light", "storage",
                                                   "default apps", "startup", "personalization", "background", "colors", "privacy",
                                                   "keyboard", "mouse", "language", "time", "microphone", "camera", "vpn", "power", "settings"}},
                          pc, lambda p: "Open %s settings" % p["name"]),
        ActionDefinition("system.empty_recycle_bin", PermissionLevel.RED, {}, pc,
                          lambda p: "Empty the Recycle Bin"),
        ActionDefinition("system.ip_lookup", PermissionLevel.GREEN, {}, user,
                          lambda p: "Look up the public IP address"),
        ActionDefinition("file.mkdir", PermissionLevel.GREEN,
                          {"name": _is_text, "parent": _is_text}, pc,
                          lambda p: "Create folder %s" % p["name"]),
        ActionDefinition("file.move", PermissionLevel.YELLOW,
                          {"source": _is_text, "destination": _is_text}, pc,
                          lambda p: "Move %s" % p["source"]),
        ActionDefinition("file.rename", PermissionLevel.YELLOW,
                          {"source": _is_text, "name": _is_text}, pc,
                          lambda p: "Rename %s" % p["source"]),
        ActionDefinition("file.zip", PermissionLevel.GREEN,
                          {"source": _is_text}, pc, lambda p: "Create an archive of %s" % p["source"]),
        ActionDefinition("file.organize", PermissionLevel.YELLOW,
                          {"items": _is_string_list}, pc, lambda p: "Organize %d files" % len(p["items"])),
        ActionDefinition("file.delete_to_recycle_bin", PermissionLevel.YELLOW,
                          {"path": _is_text}, pc, lambda p: "Move %s to the Recycle Bin" % p["path"]),
        ActionDefinition("project.open_code", PermissionLevel.GREEN,
                          {"path": _is_text}, pc, lambda p: "Open project in VS Code"),
        ActionDefinition("project.open_terminal", PermissionLevel.YELLOW,
                          {"path": _is_text}, pc, lambda p: "Open a terminal in the project"),
        ActionDefinition("ollama.start", PermissionLevel.YELLOW, {}, pc,
                          lambda p: "Start Ollama"),
        ActionDefinition("git.read", PermissionLevel.GREEN,
                          {"operation": lambda v: v in {"status", "log", "diff", "branch"}, "project": _is_text}, pc,
                          lambda p: "Run git %s" % p["operation"]),
        ActionDefinition("git.fetch", PermissionLevel.GREEN,
                          {"project": _is_text}, pc, lambda p: "Fetch repository updates"),
        ActionDefinition("git.pull", PermissionLevel.YELLOW,
                          {"project": _is_text}, pc, lambda p: "Pull repository updates"),
        ActionDefinition("git.push", PermissionLevel.YELLOW,
                          {"project": _is_text}, pc, lambda p: "Push repository changes"),
        ActionDefinition("git.commit", PermissionLevel.YELLOW,
                          {"project": _is_text, "message": _is_text}, pc,
                          lambda p: "Commit staged repository changes"),
        ActionDefinition("routine.run", PermissionLevel.YELLOW,
                          {"name": _is_text, "steps": lambda v: isinstance(v, tuple)}, pc,
                          lambda p: "Run routine %s" % p["name"], classifier=_routine_level),
        ActionDefinition("chain.run", PermissionLevel.GREEN,
                          {"steps": lambda v: isinstance(v, tuple)}, user,
                          lambda p: "Run gallery chain", classifier=_chain_level),
        ActionDefinition("undo.execute", PermissionLevel.YELLOW,
                          {"effect": _is_text, "target": lambda v: v is None or _is_text(v)},
                          frozenset({"undo", "internal"}), lambda p: "Undo %s" % p["effect"]),
        ActionDefinition("plugin.invoke", PermissionLevel.RED,
                          {"plugin": _is_text, "command": _is_text}, frozenset({"plugin"}),
                          lambda p: "Run plugin %s" % p["plugin"]),
        ActionDefinition("plugin.reload", PermissionLevel.RED, {}, frozenset({"voice", "internal"}),
                          lambda p: "Reload plugins"),
    ]
    return ActionRegistry(definitions, version=1)
