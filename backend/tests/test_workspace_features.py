import unittest
from unittest.mock import patch

from app.ask import AskRequest, events
from app.repo_versions import VersionPair, comparison, comparison_sources


class WorkspaceFeatureTests(unittest.TestCase):
    def test_name_can_be_resolved_from_pin_without_recent_messages(self):
        request = AskRequest(
            repo_id=1, question="Who is Avery?",
            pins=[{"kind": "note", "title": "Maintainer", "text": "Avery Park is the maintainer."}],
        )
        with (
            patch("app.ask.cache.get") as cache,
            patch("app.answer.hybrid_search") as search,
            patch(
                "app.answer.generate_stream",
                return_value=iter(["CHAT_CONTEXT\n", "You said Avery Park is the maintainer."]),
            ) as model,
        ):
            answer = list(events(request, request.question, 1, "stream"))[-1]["result"]

        self.assertTrue(answer["conversation_context"])
        self.assertIn("Avery Park is the maintainer", model.call_args.args[0])
        search.assert_not_called()
        cache.assert_not_called()

    def test_comparison_bypasses_repository_search_and_returns_patch_citations(self):
        base, head = "a" * 40, "b" * 40
        request = AskRequest(repo_id=1, question="Who added the login middleware?", comparison={"base": base, "head": head})
        diff = {
            "base": base,
            "head": head,
            "url": "https://github.com/test/repo/compare/" + base + "..." + head,
            "files": [{
                "path": "src/login.py", "previous_path": None, "status": "added",
                "additions": 1, "deletions": 0, "patch": "+middleware = AuthMiddleware",
            }],
        }
        with (
            patch("app.ask.comparison", return_value=diff),
            patch("app.ask.who_answer") as expert,
            patch("app.answer.hybrid_search") as search,
            patch("app.answer.generate_stream", return_value=iter(["The diff adds middleware [1]."])),
        ):
            answer = list(events(request, request.question, 1, "stream"))[-1]["result"]

        expert.assert_not_called()
        search.assert_not_called()
        self.assertTrue(answer["grounded"])
        self.assertEqual(answer["comparison"], {"base": base, "head": head})
        self.assertEqual(answer["sources"][0]["preview"]["content"], "+middleware = AuthMiddleware")
        self.assertEqual(answer["sources"][0]["url"], diff["url"])
        self.assertFalse(comparison_sources(diff, "middleware", 2, "docs"))

    def test_comparison_resolves_release_tag_to_immutable_commit(self):
        base, head = "a" * 40, "b" * 40
        with (
            patch("app.repo_versions.repository", return_value={"owner": "test", "name": "repo", "url": "https://github.com/test/repo"}),
            patch("app.repo_versions.github_json", return_value={"sha": base}) as lookup,
            patch("app.repo_versions.github_comparison", return_value={"files": []}) as compare,
        ):
            result = comparison(1, VersionPair(base="v1.2.3", head=head))

        lookup.assert_called_once_with("/repos/test/repo/commits/v1.2.3")
        compare.assert_called_once_with("/repos/test/repo", base, head)
        self.assertEqual(result["base"], base)
