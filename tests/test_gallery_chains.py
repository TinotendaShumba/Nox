import unittest

from noxapp.chain import parse_chain, validate_intent


def find_app(name):
    return (name, {}) if name in {"word", "notepad"} else None


class GalleryChainTests(unittest.TestCase):
    def test_parse_multistep_gallery_action_and_paste(self):
        steps, problem = parse_chain("copy the second one and paste it in word", find_app, True)
        self.assertIsNone(problem)
        self.assertEqual([(s.kind, s.n, s.app) for s in steps], [("copy", 2, None), ("paste", None, "word")])

    def test_gallery_requirement_and_non_gallery_chain(self):
        steps, problem = parse_chain("save the last one", find_app, False)
        self.assertEqual(steps[0].n, -1)
        self.assertEqual(problem, "nohub")
        # A merged launch+paste is deliberately left to the older single-command handler.
        self.assertIsNone(parse_chain("open word and paste it", find_app, False))

    def test_unrecognized_or_empty_sentences_do_not_parse(self):
        self.assertIsNone(parse_chain("tell me a joke", find_app, True))
        self.assertIsNone(parse_chain("", find_app, True))
        self.assertIsNone(parse_chain("and then", find_app, True))

    def test_intent_validates_allowed_steps_and_boundaries(self):
        steps = validate_intent({"steps": [{"do": "copy", "n": 60}, {"do": "paste", "plain": True}]})
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0].n, 60)
        self.assertTrue(steps[1].plain)
        self.assertEqual(validate_intent({"steps": [{"do": "copy", "n": -1}]} )[0].n, -1)

    def test_intent_rejects_malformed_types_actions_and_indexes(self):
        bad = [None, [], {}, {"steps": []}, {"steps": "copy"},
               {"steps": ["copy"]}, {"steps": [{"do": "shell", "n": 1}]},
               {"steps": [{"do": "copy", "n": True}]}, {"steps": [{"do": "copy", "n": 0}]},
               {"steps": [{"do": "copy", "n": 61}]},
               {"steps": [{"do": "launch"}]},
               {"steps": [{"do": "copy", "n": 1}] * 7}]
        for value in bad:
            with self.subTest(value=value):
                self.assertIsNone(validate_intent(value))


if __name__ == "__main__":
    unittest.main()
