"""Plugins: drop a Python file into the plugins/ folder to add your own voice commands.

A plugin is a file like plugins/dice.py:

    def register(api):
        api.command(r"roll a dice", lambda api, m: "You rolled a %d" % random.randint(1, 6), help="roll a dice")

The handler gets (api, regex match) and returns the sentence for Nox to say (or None to stay quiet).
"""

import importlib.util
import re

from .config import APP_DIR, line
from .system import log_error

PLUGIN_DIR = APP_DIR / "plugins"


class Plugin:
    def __init__(self, name, pattern, handler, help_text):
        self.name = name
        self.rx = re.compile(pattern)
        self.handler = handler
        self.help = help_text


class PluginAPI:
    def __init__(self, host, name, registry):
        self.host = host
        self.name = name
        self._registry = registry

    def command(self, pattern, handler, help=""):
        """Add a voice command. pattern is a regex that must match the whole (lower-case) sentence."""
        self._registry.append(Plugin(self.name, pattern, handler, help or pattern))

    def say(self, text):
        self.host.queue_say(line(text), force=True)

    def open_url(self, url):
        self.host.open_url(url)

    def notify(self, text, seconds=4.0):
        self.host.notify(text, seconds)


class PluginMixin:
    def load_plugins(self):
        if not getattr(self, "plugins_enabled", False):
            self.plugins = []
            return 0
        self.plugins = []
        PLUGIN_DIR.mkdir(exist_ok=True)
        for path in sorted(PLUGIN_DIR.glob("*.py")):
            if path.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location("nox_plugin_" + path.stem, str(path))
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                module.register(PluginAPI(self, path.stem, self.plugins))
            except Exception as exc:
                log_error("plugin %s failed to load: %s" % (path.name, exc))
        return len(self.plugins)

    def disable_plugins(self):
        """Disable discovery and invocation for this host instance."""
        self.plugins_enabled = False
        self.plugins = []

    def plugin_match(self, text):
        if not getattr(self, "plugins_enabled", False):
            return None
        for p in self.plugins:
            m = p.rx.fullmatch(text)
            if m:
                return p, m
        return None

    def plugin_run(self, plugin, match):
        if not getattr(self, "plugins_enabled", False):
            return False
        try:
            result = plugin.handler(PluginAPI(self, plugin.name, self.plugins), match)
        except Exception as exc:
            log_error("plugin %s crashed: %s" % (plugin.name, exc))
            self.queue_say(line("The %s plugin crashed, {t}." % plugin.name), force=True)
            return True
        if result:
            self.queue_say(line(str(result) + ", {t}." if not str(result).rstrip().endswith((".", "!", "?")) else str(result)),
                           force=True)
        return True

    def do_plugins(self, action):
        if not getattr(self, "plugins_enabled", False):
            self.queue_say(line("Plugins are disabled, {t}."), force=True)
            return True
        if action == "reload":
            n = self.load_plugins()
            self.queue_say(line("Loaded %d plugin command%s, {t}." % (n, "" if n == 1 else "s")), force=True)
        else:
            if not self.plugins:
                self.queue_say(line("No plugins yet, {t}. Put a Python file in the plugins folder."), force=True)
            else:
                self.card.show_text("Plugin commands", "\n".join("%s  -  %s" % (p.help, p.name) for p in self.plugins))
                self.queue_say(line("You have %d plugin command%s, {t}." % (len(self.plugins), "" if len(self.plugins) == 1 else "s")),
                               force=True)
        return True
