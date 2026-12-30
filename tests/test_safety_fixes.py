import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from noxapp import actionlog, fileops
from noxapp.chains import ChainMixin
from noxapp.commands import Commands, Reply
from noxapp.conversation import ConversationMixin
from noxapp.pc_glue import PCMixin


class Chat:
    def __init__(self):
        self.confirm, self.question, self.shown = False, "", False

    def set_confirm(self, on):
        self.confirm = bool(on)

    def set_question(self, text):
        self.question = text

    def isVisible(self):
        return self.shown


class Memory:
    def bump_chat(self):
        pass


class Host(PCMixin, ChainMixin, ConversationMixin):
    def __init__(self):
        self.chat, self.memory = Chat(), Memory()
        self.cmds = Commands.__new__(Commands)
        self.pending_confirm, self.dictating = None, False
        self.undo_stack, self.last_file, self.file_results = [], None, []
        self.said, self.opened = [], 0

    def queue_say(self, text, wave=False, force=False):
        self.said.append(text)

    def touch(self):
        pass

    def hub_visible(self):
        return False

    def open_chat(self):
        self.opened += 1
        self.chat.shown = True


class ClickOnlyApprovalTests(unittest.TestCase):
    def setUp(self):
        self.host, self.ran = Host(), 0
        self.host.apply_reply(Reply("", confirm="Empty the Recycle Bin, {t}?", action=self.act))

    def act(self):
        self.ran += 1
        return True

    def test_prompt_is_shown_with_its_question_and_box_opened(self):
        self.assertTrue(self.host.chat.confirm)
        self.assertEqual(self.host.opened, 1)
        self.assertIn("Recycle Bin", self.host.chat.question)

    def test_spoken_or_typed_yes_never_approves(self):
        for voice in (True, False):
            self.host.on_chat_submit("yes", voice=voice)
        self.assertEqual(self.ran, 0)
        self.assertIsNotNone(self.host.pending_confirm)

    def test_spoken_no_cancels_and_click_approves_once(self):
        self.host.on_chat_submit("no", voice=True)
        self.host.answer_confirm(True)
        self.assertEqual(self.ran, 0)
        self.host.apply_reply(Reply("", confirm="Again?", action=self.act))
        self.host.answer_confirm(True)
        self.host.answer_confirm(True)
        self.assertEqual(self.ran, 1)


class FileApprovalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "dest").mkdir()
        self.src = self.root / "a.txt"
        self.src.write_text("one")
        self.host = Host()
        self.host.last_file = str(self.src)
        for target, value in ((fileops, "known_folder"), (actionlog, "log")):
            patch = mock.patch.object(target, value)
            fake = patch.start()
            self.addCleanup(patch.stop)
            if value == "known_folder":
                fake.return_value = self.root / "dest"

    def move(self):
        self.host.do_pc("move_file", {"file": "it", "dest": "dest"})

    def test_move_waits_for_a_click(self):
        self.move()
        self.assertTrue(self.src.exists())
        self.host.answer_confirm(True)
        self.assertTrue((self.root / "dest" / "a.txt").exists())

    def test_rename_waits_and_no_leaves_the_file(self):
        self.host.do_pc("rename_file", {"file": "it", "name": "b"})
        self.assertIn("b.txt", self.host.chat.question)
        self.host.answer_confirm(False)
        self.assertTrue(self.src.exists())

    def test_old_yes_does_not_apply_to_a_changed_file(self):
        self.move()
        self.src.write_text("something else entirely")
        self.host.answer_confirm(True)
        self.assertTrue(self.src.exists())

    def test_undo_asks_then_moves_back(self):
        self.move()
        self.host.answer_confirm(True)
        self.host.undo_last()
        self.assertFalse(self.src.exists())
        self.host.answer_confirm(True)
        self.assertEqual(self.src.read_text(), "one")

    def test_undo_asks_and_never_overwrites(self):
        self.move()
        self.host.answer_confirm(True)
        self.host.undo_last()
        self.assertFalse(self.src.exists())
        self.src.write_text("new file at the old name")
        self.host.answer_confirm(True)
        self.assertEqual(self.src.read_text(), "new file at the old name")


CHAT_BOX_CHECK = """
from unittest import mock
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton
from noxapp.chat import ChatBox
app = QApplication([])
box = ChatBox(mock.MagicMock())
answers = []
box.answered.connect(answers.append)
box.set_confirm(True)
box.set_question("Move <b>a.txt</b>?")
box.show()
yes = next(b for b in box.findChildren(QPushButton) if b.text() == "Yes")
assert yes.focusPolicy() == Qt.FocusPolicy.NoFocus
assert box.question.textFormat() == Qt.TextFormat.PlainText
QTest.keyClick(box.line, Qt.Key.Key_Return)
assert answers == []
QTest.mouseClick(yes, Qt.MouseButton.LeftButton)
assert answers == [True]
print("chat-box-ok")
"""


class RealChatBoxTests(unittest.TestCase):
    def test_only_a_mouse_click_can_press_yes(self):
        # Its own process: other tests may already hold a QCoreApplication, which cannot host widgets.
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, "-c", CHAT_BOX_CHECK], capture_output=True, text=True,
                              timeout=60, env=env, cwd=Path(__file__).parents[1])
        self.assertIn("chat-box-ok", done.stdout, done.stderr)


class TypedTextRedactionTests(unittest.TestCase):
    SECRET = "hunter2-correct-horse"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "actions.log"
        patch = mock.patch.object(actionlog, "PATH", self.path)
        patch.start()
        self.addCleanup(patch.stop)

    def type(self, **typer_behaviour):
        host = Host()
        with mock.patch.object(Host, "_need_windows", return_value=False), \
                mock.patch.object(Host, "_release_focus"), \
                mock.patch("noxapp.pc_glue.typer.type_text", **typer_behaviour):
            host.do_pc("type", self.SECRET)

    def test_text_is_not_written(self):
        self.type()
        self.assertNotIn(self.SECRET, self.path.read_text())
        self.assertIn("21 characters", self.path.read_text())

    def test_text_is_not_written_when_typing_fails(self):
        self.type(side_effect=OSError("could not send " + self.SECRET))
        self.assertNotIn(self.SECRET, self.path.read_text())

    def test_old_entries_are_hidden_on_screen(self):
        entry = {"t": int(time.time()), "kind": "typed", "text": self.SECRET}
        self.assertNotIn(self.SECRET, actionlog.describe(entry))


if __name__ == "__main__":
    unittest.main()
