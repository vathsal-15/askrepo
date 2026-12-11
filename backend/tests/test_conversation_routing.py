import unittest
from unittest.mock import patch

from app.ask import AskRequest, events
from app.conversation import asks_about_known_person
from app.who import is_contributor_question


class ConversationRoutingTests(unittest.TestCase):
    def test_name_follow_up_uses_chat_after_unsuccessful_turn(self):
        history = [
            {"question": "Who is the author?", "answer": "Earlier, Avery Park was identified as the author."},
            {"question": "Who is Avery?", "answer": ""},
        ]

        for question in ("Who is avery?", "Who is Avery Park?"):
            with self.subTest(question=question):
                request = AskRequest(repo_id=1, question=question, history=history)

                with (
                    patch("app.ask.who_answer") as expert_finder,
                    patch("app.answer.hybrid_search") as search,
                    patch(
                        "app.answer.generate_stream",
                        return_value=iter(["CHAT_CONTEXT\n", "Earlier we discussed Avery Park as the author."]),
                    ) as model,
                ):
                    items = list(events(request, question, 1, "stream"))

                expert_finder.assert_not_called()
                search.assert_not_called()
                self.assertIn("Avery Park was identified", model.call_args.args[0])
                self.assertTrue(items[-1]["result"]["conversation_context"])
                self.assertEqual(items[-1]["result"]["route"], "search")
                self.assertEqual(items[-1]["result"]["sources"], [])
                self.assertEqual(items[-1]["result"]["answer"], "Earlier we discussed Avery Park as the author.")

    def test_name_match_respects_word_boundaries(self):
        request = AskRequest(
            repo_id=1, question="Who is Ann?",
            history=[{"question": "Who is the author?", "answer": "The author is Joanne."}],
        )
        self.assertFalse(asks_about_known_person(request.question, request.history))

    def test_people_and_contributor_intents_are_distinct(self):
        for question in ("Who is Avery?", "Who is Addie?", "Who has login access?"):
            with self.subTest(question=question):
                self.assertFalse(is_contributor_question(question))

        for question in ("Who worked on the login code?", "Who has fixed this before?", "Who is the maintainer?"):
            with self.subTest(question=question):
                self.assertTrue(is_contributor_question(question))

    def test_contributor_lookup_still_uses_expert_finder(self):
        question = "Who worked on the login code?"
        request = AskRequest(repo_id=1, question=question, path="src/login.py")
        with (
            patch("app.ask.cache.get", return_value=None),
            patch("app.ask.cache.put"),
            patch(
                "app.ask.who_answer",
                return_value={"answer": "Top contributors", "grounded": True, "sources": []},
            ) as expert_finder,
        ):
            result = list(events(request, question, 1, "json"))[-1]["result"]

        self.assertEqual(result["route"], "sql")
        self.assertEqual(expert_finder.call_args.args[2].path, "src/login.py")
