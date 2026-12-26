import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from noxapp import plugins


class PluginHost(plugins.PluginMixin):
    def __init__(self):
        self.plugins_enabled = True
        self.plugins = []
        self.spoken = []
        self.notifications = []

    def queue_say(self, text, force=False):
        self.spoken.append((text, force))

    def open_url(self, url):
        self.notifications.append(("url", url))

    def notify(self, text, seconds):
        self.notifications.append((text, seconds))


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.host = PluginHost()
        self.path_patch = patch.object(plugins, "PLUGIN_DIR", self.path)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)

    def test_harmless_plugin_load_match_and_run(self):
        (self.path / "safe.py").write_text(
            "def register(api):\n"
            "    api.command(r'hello plugin', lambda api, match: 'Hello from plugin', help='say hello')\n",
            encoding="utf-8")
        self.assertEqual(self.host.load_plugins(), 1)
        matched = self.host.plugin_match("hello plugin")
        self.assertIsNotNone(matched)
        self.assertIsNone(self.host.plugin_match("hello plugin extra"))
        self.host.plugin_run(*matched)
        self.assertEqual(len(self.host.spoken), 1)
        self.assertIn("Hello from plugin", self.host.spoken[0][0])

    def test_bad_plugin_load_is_logged_and_other_plugins_still_load(self):
        (self.path / "broken.py").write_text("raise RuntimeError('load failed')\n", encoding="utf-8")
        (self.path / "ok.py").write_text(
            "def register(api):\n    api.command(r'ok', lambda api, match: 'ok')\n", encoding="utf-8")
        with patch.object(plugins, "log_error") as log_error:
            self.assertEqual(self.host.load_plugins(), 1)
        self.assertTrue(log_error.called)
        self.assertIn("broken.py", log_error.call_args.args[0])

    def test_handler_exception_is_logged_and_reported(self):
        (self.path / "crasher.py").write_text(
            "def fail(api, match):\n    raise ValueError('handler failed')\n"
            "def register(api):\n    api.command(r'crash safely', fail)\n", encoding="utf-8")
        self.host.load_plugins()
        matched = self.host.plugin_match("crash safely")
        with patch.object(plugins, "log_error") as log_error:
            self.assertTrue(self.host.plugin_run(*matched))
        self.assertTrue(log_error.called)
        self.assertEqual(len(self.host.spoken), 1)
        self.assertIn("plugin crashed", self.host.spoken[0][0])

    def test_invalid_regex_is_logged_without_stopping_loading(self):
        (self.path / "invalid_regex.py").write_text(
            "def register(api):\n    api.command(r'[', lambda api, match: None)\n", encoding="utf-8")
        with patch.object(plugins, "log_error") as log_error:
            self.assertEqual(self.host.load_plugins(), 0)
        self.assertTrue(log_error.called)

    def test_explicitly_disabled_plugin_host_never_loads_matches_runs_or_reloads(self):
        self.host.plugins_enabled = False
        (self.path / "should_not_load.py").write_text(
            "raise RuntimeError('plugin module executed')\n", encoding="utf-8")
        with patch.object(plugins.importlib.util, "spec_from_file_location") as load:
            self.assertEqual(self.host.load_plugins(), 0)
            self.assertIsNone(self.host.plugin_match("anything"))
            self.assertFalse(self.host.plugin_run(object(), object()))
            self.assertTrue(self.host.do_plugins("reload"))
        load.assert_not_called()
        self.assertEqual(self.host.plugins, [])
        self.assertIn("Plugins are disabled", self.host.spoken[-1][0])


if __name__ == "__main__":
    unittest.main()
