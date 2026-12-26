import unittest
from datetime import datetime

from noxapp.ai_phrases import parse_ai
from noxapp.commands import Commands
from noxapp.parsing import parse_duration, parse_reminder, words_to_digits
from noxapp.pc_phrases import parse_pc


class CommandParsingTests(unittest.TestCase):
    def setUp(self):
        self.commands = Commands(object(), {"apps": {
            "vs code": {"run": "code", "aliases": ["vscode", "code"]},
            "word": {"run": "winword", "aliases": ["microsoft word"]},
        }})

    def test_clean_normalizes_prefix_punctuation_and_politeness(self):
        self.assertEqual(self.commands.clean("Hey Nox, could you open VS Code please?"), "open vs code")
        self.assertEqual(self.commands.clean(""), "")
        with self.assertRaises(AttributeError):
            self.commands.clean(None)

    def test_yes_no_accepts_known_answers_and_rejects_ambiguous_values(self):
        self.assertIs(self.commands.yes_no("YES, please!"), True)
        self.assertIs(self.commands.yes_no("never mind"), False)
        self.assertIsNone(self.commands.yes_no("maybe"))
        self.assertIsNone(self.commands.yes_no(""))

    def test_find_app_handles_aliases_and_empty_or_unmatched_names(self):
        self.assertEqual(self.commands.find_app("Microsoft Word")[0], "word")
        self.assertEqual(self.commands.find_app("vscode")[0], "vs code")
        self.assertIsNone(self.commands.find_app(""))
        self.assertIsNone(self.commands.find_app("not installed"))

    def test_word_and_duration_boundaries(self):
        self.assertEqual(words_to_digits("twenty one minutes"), "21 minutes")
        self.assertEqual(parse_duration("half an hour"), 1800)
        self.assertEqual(parse_duration("2 hours 30 minutes"), 9000)
        self.assertEqual(parse_duration("0 seconds"), None)
        self.assertEqual(parse_duration("no duration"), None)
        self.assertEqual(parse_duration("999999 hours"), 86400)

    def test_reminder_valid_invalid_and_empty(self):
        now = datetime(2025, 1, 1, 10, 0)
        parsed = parse_reminder("remind me to stretch in 5 minutes", now)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], datetime(2025, 1, 1, 10, 5))
        self.assertEqual(parsed[1], "stretch")
        self.assertIsNone(parse_reminder("remind me in nonsense", now))
        self.assertIsNone(parse_reminder("", now))

    def test_pc_parser_returns_intent_without_executing_it(self):
        self.assertEqual(parse_pc("shut down in 30 minutes")[0], "shutdown_in")
        self.assertIsNotNone(parse_pc("empty the recycle bin")[2])
        self.assertIsNone(parse_pc(""))
        with self.assertRaises(TypeError):
            parse_pc(None)

    def test_ai_parser_pure_text_routes_and_rejects_empty_input(self):
        self.assertEqual(parse_ai("summarize this"), ("clip", "summarize", None))
        self.assertEqual(parse_ai("what's on my screen"), ("screen", "describe"))
        self.assertIsNone(parse_ai(""))
        with self.assertRaises(TypeError):
            parse_ai(None)


if __name__ == "__main__":
    unittest.main()
