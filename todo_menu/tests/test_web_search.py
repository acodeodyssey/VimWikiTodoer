"""llm.py's web search: SearXNG hits → lines, and chat_json(search=...) puts them into the request."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import llm  # noqa: E402

HITS = {"results": [{"title": "Rektorin", "content": "Angelika  Epple\nist Rektorin.", "url": "https://a"},
                    {"title": "", "content": "", "url": "https://leer"},
                    {"title": "Rektorat", "content": "Mitglieder", "url": "https://b"}]}


def _response(data):
    return mock.MagicMock(__enter__=lambda s: io.BytesIO(json.dumps(data).encode()), __exit__=lambda *a: False)


class WebSearchTests(unittest.TestCase):
    def test_hits_become_lines_without_empty_ones(self):
        with mock.patch.object(llm.urllib.request, "urlopen", return_value=_response(HITS)) as urlopen:
            text = llm.web_search("Rektorin Bielefeld")
        self.assertEqual(text, "- Rektorin: Angelika Epple ist Rektorin. (https://a)\n- Rektorat: Mitglieder (https://b)")
        self.assertIn("/search?q=Rektorin+Bielefeld&format=json", urlopen.call_args[0][0])

    def test_unreachable_or_off_raises_llm_error(self):
        with mock.patch.object(llm.urllib.request, "urlopen", side_effect=OSError("down")):
            self.assertRaises(llm.LLMError, llm.web_search, "x")
        with mock.patch.object(llm, "SEARCH_URL", ""):
            self.assertRaises(llm.LLMError, llm.web_search, "x")

    def test_answer_wrapped_in_a_code_block_is_still_json(self):
        self.assertEqual(llm._as_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_search_plan_hits_go_into_the_request(self):
        sent = []

        def post(payload, timeout):
            sent.append(payload)
            return {"suche": ["Wetter Bielefeld"]} if len(sent) == 1 else {"answer": "sonnig"}

        with mock.patch.object(llm, "_post", side_effect=post), \
                mock.patch.object(llm, "web_search", return_value="- Wetter: sonnig (https://w)"):
            self.assertEqual(llm.chat_json("SYS", "Notizen …\nFrage: Wetter?", search="Wetter?"), {"answer": "sonnig"})
        self.assertEqual(sent[0]["messages"][1]["content"], "Wetter?")  # the plan sees only the question
        self.assertIn("- Wetter: sonnig (https://w)", sent[1]["messages"][1]["content"])

    def test_no_search_wanted_no_search_made(self):
        with mock.patch.object(llm, "_post", side_effect=[{"suche": []}, {"ergebnis": "Mail"}]), \
                mock.patch.object(llm, "web_search") as search:
            self.assertEqual(llm.chat_json("SYS", "Mail schreiben", search=True), {"ergebnis": "Mail"})
        search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
