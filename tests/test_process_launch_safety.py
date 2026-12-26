import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from noxapp import dev, system


class ScreenSaverLaunchTests(unittest.TestCase):
    def setUp(self):
        self.platform_patch = patch.object(system.sys, "platform", "win32")
        self.platform_patch.start()
        self.addCleanup(self.platform_patch.stop)

    def test_array_launch_preserves_spaced_executable_and_quoted_argument(self):
        command = [r"C:\Program Files\My Saver\saver.exe", "--label", "hello there"]
        with patch.object(system.subprocess, "Popen") as popen:
            self.assertTrue(system.start_screensaver(command))
        popen.assert_called_once_with(command, shell=False, creationflags=system.NO_WINDOW)

    def test_shell_metacharacters_in_array_arguments_remain_data(self):
        command = [r"C:\Program Files\Saver\saver.exe", "--text", "A&B | C; $HOME"]
        with patch.object(system.subprocess, "Popen") as popen:
            self.assertTrue(system.start_screensaver(command))
        popen.assert_called_once_with(command, shell=False, creationflags=system.NO_WINDOW)

    def test_legacy_simple_command_is_parsed_without_shell(self):
        legacy = '"C:/Program Files/Saver/saver.exe" --label "hello there"'
        expected = ["C:/Program Files/Saver/saver.exe", "--label", "hello there"]
        self.assertEqual(system.screensaver_command_args(legacy), expected)
        with patch.object(system.subprocess, "Popen") as popen:
            self.assertTrue(system.start_screensaver(legacy))
        popen.assert_called_once_with(expected, shell=False, creationflags=system.NO_WINDOW)

    def test_empty_config_uses_windows_default_screen_saver(self):
        calls = []

        def send_message(*args):
            calls.append(args)
            return 1

        user32 = SimpleNamespace(GetDesktopWindow=lambda: 123, SendMessageW=send_message)
        windll_patch = patch.object(system.ctypes, "windll", SimpleNamespace(user32=user32), create=True)
        windll_patch.start()
        self.addCleanup(windll_patch.stop)
        with patch.object(system.subprocess, "Popen") as popen:
            self.assertTrue(system.start_screensaver([]))
        popen.assert_not_called()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:3], (0x0112, 0xF140))

    def test_malformed_array_and_ambiguous_legacy_commands_are_rejected(self):
        invalid = [1, {}, [""], ["saver.exe", 2], ["saver.exe", ""],
                   "   ", "saver.exe | another.exe", "saver.exe & calc", "saver.exe;calc",
                   "saver.exe > output.txt", '"unterminated',
                   "C:/Program Files/Saver/saver.exe --quiet"]
        with patch.object(system.subprocess, "Popen") as popen:
            for command in invalid:
                with self.subTest(command=command):
                    self.assertIsNone(system.screensaver_command_args(command))
                    self.assertFalse(system.start_screensaver(command))
        popen.assert_not_called()

    def test_v17_empty_string_migrates_in_memory_to_default(self):
        from noxapp.config import DEFAULT_CONFIG
        self.assertEqual(DEFAULT_CONFIG["screensaver"]["command"], [])
        self.assertEqual(system.screensaver_command_args(""), [])


class VSCodeLaunchTests(unittest.TestCase):
    def test_launch_uses_separate_executable_and_project_path_arguments(self):
        executable = r"C:\Program Files\Microsoft VS Code\Code.exe"
        project = Path(r"D:\Projects\A & B\Nox")
        with patch.object(dev, "find_exe", return_value=executable), \
                patch.object(dev.subprocess, "Popen") as popen:
            self.assertTrue(dev.open_in_code(project))
        popen.assert_called_once_with([executable, str(project)], shell=False, creationflags=dev.NO_WINDOW)

    def test_missing_vscode_does_not_launch_process(self):
        with patch.object(dev, "find_exe", return_value=None), \
                patch.object(dev.subprocess, "Popen") as popen:
            self.assertFalse(dev.open_in_code(Path("project")))
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
