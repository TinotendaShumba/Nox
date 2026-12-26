import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from noxapp import favourites, resume, usage_log
from noxapp.memory import Memory
from noxapp.study import Deck


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.old_items = favourites._items
        self.old_resume = resume._data
        self.addCleanup(setattr, favourites, "_items", self.old_items)
        self.addCleanup(setattr, resume, "_data", self.old_resume)
        self.fav_path_patch = patch.object(favourites, "FAV_PATH", self.root / "favourites.json")
        self.resume_path_patch = patch.object(resume, "RESUME_PATH", self.root / "resume.json")
        self.usage_path_patch = patch.object(usage_log, "PATH", self.root / "usage.json")
        self.fav_path_patch.start()
        self.resume_path_patch.start()
        self.usage_path_patch.start()
        self.addCleanup(self.fav_path_patch.stop)
        self.addCleanup(self.resume_path_patch.stop)
        self.addCleanup(self.usage_path_patch.stop)
        favourites._items = None
        resume._data = None

    def test_memory_round_trip_and_malformed_file_recovery(self):
        path = self.root / "memory.json"
        memory = Memory(path)
        memory.add_fact("  likes   tea ")
        memory.add_reminder(10, "stretch")
        loaded = Memory(path)
        self.assertEqual(loaded.data["facts"], ["likes tea"])
        self.assertEqual(loaded.pop_due(10), [{"at": 10.0, "msg": "stretch"}])
        path.write_text("{bad json", encoding="utf-8")
        self.assertEqual(Memory(path).data["facts"], [])

    def test_favourites_add_remove_deduplicate_and_empty_key(self):
        item = {"title": "Example", "page": "https://example.test/page", "unexpected": "excluded"}
        self.assertTrue(favourites.add(item))
        self.assertFalse(favourites.add(item))
        self.assertFalse(favourites.add({"title": "no key"}))
        self.assertEqual(favourites.load()[0]["title"], "Example")
        self.assertNotIn("unexpected", favourites.load()[0])
        self.assertTrue(favourites.remove(item))
        self.assertFalse(favourites.remove(item))

    def test_resume_thresholds_round_trip_and_clear(self):
        resume.save("clip", 9, 100)
        self.assertEqual(resume.get("clip"), 0)
        resume.save("clip", 20, 100)
        self.assertEqual(resume.get("clip"), 20)
        resume.save("clip", 90, 100)
        self.assertEqual(resume.get("clip"), 0)
        resume.save("clip", 20, 100)
        resume.clear("clip")
        self.assertEqual(resume.get("clip"), 0)
        resume.save("", 25, 100)

    def test_usage_log_empty_values_and_recent_item(self):
        self.assertIsNone(usage_log.last())
        usage_log.note("", "ignored")
        self.assertEqual(usage_log.last()[:2], ("", "ignored"))
        usage_log.note("search", "needle")
        self.assertEqual(usage_log.last()[:2], ("search", "needle"))

    def test_deck_round_trip_due_stats_and_bad_data(self):
        path = self.root / "study.json"
        deck = Deck(path)
        hanzi = next(iter(deck.unseen()))[0]
        deck.mark(hanzi, True, now=100)
        reloaded = Deck(path)
        self.assertEqual(reloaded.cards[hanzi]["seen"], 1)
        self.assertEqual(reloaded.stats(now=100 + 86400)["due"], 1)
        path.write_text("[]", encoding="utf-8")
        self.assertEqual(Deck(path).cards, {})


if __name__ == "__main__":
    unittest.main()
