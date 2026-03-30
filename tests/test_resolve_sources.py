import json
import unittest
from unittest.mock import MagicMock, patch


class TestCallClaude(unittest.TestCase):
    def _make_response(self, content):
        resp = MagicMock()
        resp.choices = [MagicMock()]
        resp.choices[0].message.content = content
        return resp

    @patch("scripts.resolve_sources.OPENROUTER_API_KEY", "test-key")
    @patch("openai.OpenAI")
    def test_valid_json_response(self, mock_cls):
        expected = {"reddit": {"dedicated": ["testfandom"], "broader": ["books"]}}
        mock_client = MagicMock()
        mock_cls.return_value = mock_client
        mock_client.chat.completions.create.return_value = self._make_response(
            json.dumps(expected)
        )
        from scripts.resolve_sources import call_claude

        result = call_claude({"display_name": "Test Book", "aliases": []})
        assert result == expected

    @patch("scripts.resolve_sources.OPENROUTER_API_KEY", "test-key")
    @patch("openai.OpenAI")
    def test_prose_response_returns_empty(self, mock_cls):
        mock_client = MagicMock()
        mock_cls.return_value = mock_client
        mock_client.chat.completions.create.return_value = self._make_response(
            "I'm not finding a confident match for this book."
        )
        from scripts.resolve_sources import call_claude

        result = call_claude({"display_name": "Unknown Book", "aliases": []})
        assert result == {}

    @patch("scripts.resolve_sources.OPENROUTER_API_KEY", "test-key")
    @patch("openai.OpenAI")
    def test_malformed_json_returns_empty(self, mock_cls):
        mock_client = MagicMock()
        mock_cls.return_value = mock_client
        mock_client.chat.completions.create.return_value = self._make_response(
            '{"reddit": {"dedicated": ["test"]'
        )
        from scripts.resolve_sources import call_claude

        result = call_claude({"display_name": "Broken JSON", "aliases": []})
        assert result == {}

    @patch("scripts.resolve_sources.OPENROUTER_API_KEY", "test-key")
    @patch("openai.OpenAI")
    def test_markdown_fenced_json(self, mock_cls):
        expected = {"wikipedia": {"articles": ["Test (novel)"]}}
        mock_client = MagicMock()
        mock_cls.return_value = mock_client
        mock_client.chat.completions.create.return_value = self._make_response(
            f"```json\n{json.dumps(expected)}\n```"
        )
        from scripts.resolve_sources import call_claude

        result = call_claude({"display_name": "Test", "aliases": []})
        assert result == expected


class TestResolveEmptyProposal(unittest.TestCase):
    @patch("scripts.resolve_sources.get_existing_config")
    @patch("scripts.resolve_sources.get_topic")
    @patch("scripts.resolve_sources.call_claude")
    def test_empty_proposal_returns_none(self, mock_call, mock_topic, mock_config):
        mock_topic.return_value = {"id": 1, "display_name": "Unknown", "aliases": []}
        mock_config.return_value = {}
        mock_call.return_value = {}

        from scripts.resolve_sources import resolve

        result = resolve(1)
        assert result is None


class TestResolveConfigCleanup(unittest.TestCase):
    @patch("scripts.resolve_sources.execute_write")
    @patch("scripts.resolve_sources.validate_goodreads")
    @patch("scripts.resolve_sources.call_claude")
    @patch("scripts.resolve_sources.get_topic")
    @patch("scripts.resolve_sources.get_existing_config")
    def test_resolve_drops_stale_youtube_config(
        self,
        mock_config,
        mock_topic,
        mock_call,
        mock_validate_goodreads,
        mock_execute_write,
    ):
        mock_topic.return_value = {
            "id": 1,
            "display_name": "Test",
            "aliases": [],
        }
        mock_config.return_value = {
            "youtube": {"q": "old query", "start_year": 2020},
            "tiktok": {"group_ids": [8]},
        }
        mock_call.return_value = {
            "goodreads": {"book_id": "123", "title": "Test", "author": "A. Author"},
            "tiktok": {"keywords": ["test author"], "start_year": 2024},
        }
        mock_validate_goodreads.return_value = {
            "book_id": "123",
            "title": "Test",
            "author": "A. Author",
        }
        with patch("scripts.resolve_sources.validate_tiktok") as mock_validate_tiktok:
            mock_validate_tiktok.return_value = {
                "keywords": ["test author"],
                "start_year": 2024,
            }
            from scripts.resolve_sources import resolve

            result = resolve(1)

        assert "youtube" not in result
        assert result["tiktok"]["group_ids"] == [8]
        written_json = mock_execute_write.call_args.args[1][0]
        written = json.loads(written_json)
        assert "youtube" not in written

    @patch("scripts.resolve_sources.get_existing_config")
    @patch("scripts.resolve_sources.get_topic")
    @patch("scripts.resolve_sources.call_claude")
    def test_empty_proposal_preserves_existing_config(
        self, mock_call, mock_topic, mock_config
    ):
        mock_topic.return_value = {
            "id": 1,
            "display_name": "Test",
            "aliases": [],
        }
        mock_config.return_value = {"keepa": {"asins": {"B001": "Test"}}}
        mock_call.return_value = {}

        from scripts.resolve_sources import resolve

        result = resolve(1)
        assert result is None


if __name__ == "__main__":
    unittest.main()
