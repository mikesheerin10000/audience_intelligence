import unittest
from unittest.mock import patch

from engine.topic_resolver import find_matching_topic, generate_slug, normalize_text


class TestNormalizeText(unittest.TestCase):
    def test_lowercase(self):
        assert normalize_text("Cozy Mystery") == "cozy mystery"

    def test_strip_punctuation(self):
        assert normalize_text("cozy-mystery!") == "cozymystery"

    def test_collapse_whitespace(self):
        assert normalize_text("  cozy   mystery  ") == "cozy mystery"

    def test_empty(self):
        assert normalize_text("") == ""

    def test_hashtag(self):
        assert normalize_text("#CozymysteryTok") == "cozymysterytok"


class TestGenerateSlug(unittest.TestCase):
    def test_basic(self):
        assert generate_slug("Cozy Mystery") == "cozy-mystery"

    def test_special_chars(self):
        assert generate_slug("Gay Hockey Romance!") == "gay-hockey-romance"

    def test_multiple_spaces(self):
        assert generate_slug("cozy  mystery  books") == "cozy-mystery-books"

    def test_leading_trailing(self):
        assert generate_slug("  cozy mystery  ") == "cozy-mystery"

    def test_already_slug(self):
        assert generate_slug("cozy-mystery") == "cozy-mystery"


class TestFindMatchingTopic(unittest.TestCase):
    @patch("engine.topic_resolver._load_all_topics")
    def test_exact_match(self, mock_load):
        mock_load.return_value = [
            {
                "id": 1,
                "slug": "cozy-mystery",
                "display_name": "Cozy Mystery",
                "aliases": ["cozy mysteries"],
                "category": "books",
                "status": "active",
            }
        ]
        assert find_matching_topic("cozy mystery") == 1

    @patch("engine.topic_resolver._load_all_topics")
    def test_alias_match(self, mock_load):
        mock_load.return_value = [
            {
                "id": 1,
                "slug": "cozy-mystery",
                "display_name": "Cozy Mystery",
                "aliases": ["cozy mysteries", "cozy mystery books"],
                "category": "books",
                "status": "active",
            }
        ]
        assert find_matching_topic("cozy mystery books") == 1

    @patch("engine.topic_resolver._load_all_topics")
    def test_no_match(self, mock_load):
        mock_load.return_value = [
            {
                "id": 1,
                "slug": "cozy-mystery",
                "display_name": "Cozy Mystery",
                "aliases": [],
                "category": "books",
                "status": "active",
            }
        ]
        result = find_matching_topic("completely unrelated topic xyz")
        assert result is None

    @patch("engine.topic_resolver._load_all_topics")
    def test_empty_topics(self, mock_load):
        mock_load.return_value = []
        assert find_matching_topic("anything") is None


if __name__ == "__main__":
    unittest.main()
