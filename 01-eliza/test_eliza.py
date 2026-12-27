import unittest

from eliza import Eliza, normalize, reflect


class ElizaTests(unittest.TestCase):
    def setUp(self):
        self.bot = Eliza(seed=7)

    def test_normalize_keeps_contractions(self):
        self.assertEqual(normalize(" Why can't I sleep?! "), "why can't i sleep")

    def test_reflection_swaps_whole_words(self):
        self.assertEqual(reflect("I told you about my cat"), "you told me about your cat")
        self.assertEqual(reflect("mine"), "yours")

    def test_reflection_you_in_object_position_becomes_me(self):
        self.assertEqual(reflect("my friends hate you"), "your friends hate me")
        self.assertEqual(reflect("you"), "me")
        self.assertEqual(reflect("you to listen"), "me to listen")

    def test_reflection_you_in_subject_position_becomes_i(self):
        self.assertEqual(reflect("you are kind"), "I am kind")
        self.assertEqual(reflect("because you left me"), "because I left you")
        self.assertEqual(reflect("I think you are right"), "you think I am right")

    def test_reflection_only_swaps_verbs_after_pronouns(self):
        self.assertEqual(reflect("my friends are kind"), "your friends are kind")
        self.assertEqual(reflect("I was sad and you were away"), "you were sad and I was away")

    def test_need_reply_uses_me_for_object_you(self):
        bot = Eliza(seed=1)
        reply = bot.respond("I need you to listen")
        self.assertIn("me to listen", reply)
        self.assertNotIn(" I to listen", reply)

    def test_priority_beats_default(self):
        reply = self.bot.respond("I need my family to understand me")
        self.assertIn("your family to understand you", reply)

    def test_family_rule_matches_embedded_word(self):
        reply = self.bot.respond("My mother worries me")
        self.assertIn(reply, {
            "Tell me more about your family.",
            "How do you feel about your family?",
            "Who else in your family comes to mind?",
        })

    def test_empty_input_has_a_safe_response(self):
        self.assertEqual(self.bot.respond("  ?! "), "Please say a little more.")

    def test_goto_target_is_a_universal_rule(self):
        default_rule = self.bot.by_name["default"]
        explore_rule = self.bot.by_name["explore"]
        self.assertIn("goto:explore", default_rule.responses)
        self.assertEqual(explore_rule.pattern.pattern, r"(.*)")
        self.assertLess(explore_rule.priority, default_rule.priority)

        # Seed 0 makes the default rule select ``goto:explore`` first.
        reply = Eliza(seed=0).respond("A completely unfamiliar statement")
        self.assertIn(reply, explore_rule.responses)


if __name__ == "__main__":
    unittest.main()
