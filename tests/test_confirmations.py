import unittest
import time

from noxapp.commands import Reply
from noxapp.conversation import ConversationMixin


class FakeChat:
    def __init__(self):
        self.confirm = False

    def set_confirm(self, value):
        self.confirm = bool(value)


class ConfirmationHost(ConversationMixin):
    def __init__(self):
        self.chat = FakeChat()
        self.pending_confirm = None
        self.say_queue = []
        self.actions_run = 0

    def queue_say(self, text, wave=False, force=False):
        self.say_queue.append((text, wave, force))


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.host = ConfirmationHost()

    def pending(self):
        def action():
            self.host.actions_run += 1
            return True
        self.host.pending_confirm = (Reply(action=action), time.perf_counter() + 20)
        self.host.chat.set_confirm(True)

    def test_acceptance_runs_pending_action_exactly_once(self):
        self.pending()
        self.host.answer_confirm(True)
        self.host.answer_confirm(True)
        self.assertEqual(self.host.actions_run, 1)
        self.assertIsNone(self.host.pending_confirm)
        self.assertFalse(self.host.chat.confirm)

    def test_cancellation_never_runs_action(self):
        self.pending()
        self.host.answer_confirm(False)
        self.assertEqual(self.host.actions_run, 0)
        self.assertIsNone(self.host.pending_confirm)
        self.assertFalse(self.host.chat.confirm)

    def test_expiration_never_runs_action(self):
        self.pending()
        self.host.expire_confirm(time.perf_counter() + 100)
        self.assertEqual(self.host.actions_run, 0)
        self.assertIsNone(self.host.pending_confirm)
        self.assertFalse(self.host.chat.confirm)

    def test_non_expired_confirmation_remains_pending(self):
        self.pending()
        deadline = self.host.pending_confirm[1]
        self.host.expire_confirm(deadline - 1)
        self.assertEqual(self.host.actions_run, 0)
        self.assertIsNotNone(self.host.pending_confirm)


if __name__ == "__main__":
    unittest.main()
