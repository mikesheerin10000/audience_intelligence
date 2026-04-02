import json
from unittest.mock import MagicMock, patch

from engine import promoter as promoter_mod
from engine.promoter import auto_promote_alert, build_promote_writes


class TestBuildPromoteWrites:
    @patch("engine.promoter.load_topic_config", return_value={})
    def test_kindle_source_links_asin(self, _mock_cfg):
        alert = {"subject_title": "Fourth Wing"}
        ref = {"asin": "B0BG96KPF5"}
        writes = build_promote_writes(
            topic_id=1, alert_id=10, source="kindle", ref=ref, alert=alert
        )
        sql_strs = [w[0] for w in writes]
        assert any("source_config" in s for s in sql_strs)
        assert any("topic_watchlist" in s for s in sql_strs)
        assert any("discovery_alert" in s for s in sql_strs)

    @patch("engine.promoter.load_topic_config", return_value={})
    def test_tiktok_book_links_groups(self, _mock_cfg):
        alert = {"subject_title": "Fourth Wing"}
        ref = {"book_title": "Fourth Wing", "group_ids": [5, 6]}
        writes = build_promote_writes(
            topic_id=1, alert_id=10, source="tiktok_book", ref=ref, alert=alert
        )
        sql_strs = [w[0] for w in writes]
        assert any("tiktok_book_mention" in s for s in sql_strs)
        assert any("tiktok_hashtag_group" in s for s in sql_strs)

    def test_always_adds_watchlist_and_alert_update(self):
        alert = {"subject_title": "Test"}
        writes = build_promote_writes(
            topic_id=1, alert_id=10, source="unknown", ref={}, alert=alert
        )
        sql_strs = [w[0] for w in writes]
        assert any("topic_watchlist" in s for s in sql_strs)
        assert any("status = 'promoted'" in s for s in sql_strs)

    def test_category_sets_on_topic(self):
        alert = {"subject_title": "Test"}
        writes = build_promote_writes(
            topic_id=1,
            alert_id=10,
            source="kindle",
            ref={},
            alert=alert,
            category="Books",
        )
        assert any("category" in w[0] for w in writes)

    @patch("engine.promoter.load_topic_config", return_value={})
    def test_kindle_source_seeds_reddit_broader_config_from_corroboration(
        self, _mock_cfg
    ):
        alert = {
            "subject_title": "Fourth Wing",
            "subject_author": "Rebecca Yarros",
            "corroboration": {
                "reddit": {
                    "recent_posts": 12,
                    "subreddits": ["Fantasy", "suggestmeabook", "u_noiseprofile"],
                }
            },
        }
        ref = {"asin": "B0BG96KPF5"}

        writes = build_promote_writes(
            topic_id=1, alert_id=10, source="kindle", ref=ref, alert=alert
        )

        source_config_params = [
            params for sql, params in writes if "UPDATE topic SET source_config" in sql
        ]
        assert source_config_params, "expected source_config update"
        config = json.loads(source_config_params[-1][0])
        assert config["reddit"]["broader"] == ["Fantasy", "suggestmeabook"]
        assert config["reddit"]["keywords"] == [
            "Fourth Wing Rebecca Yarros",
            "Fourth Wing",
        ]

    @patch("engine.promoter.load_topic_config", return_value={})
    def test_reddit_seed_ignores_invalid_and_user_profile_names(self, _mock_cfg):
        alert = {
            "subject_title": "Rare Blend",
            "subject_author": "Michelle Naomi Mosley",
            "corroboration": {
                "reddit": {
                    "recent_posts": 8,
                    "subreddits": [
                        "u_Fluid-Image890",
                        "bad-name",
                        "ok_subreddit",
                        "",
                    ],
                }
            },
        }

        writes = build_promote_writes(
            topic_id=1,
            alert_id=10,
            source="tiktok_book",
            ref={"book_title": "Rare Blend", "group_ids": [8]},
            alert=alert,
        )

        source_config_params = [
            params for sql, params in writes if "UPDATE topic SET source_config" in sql
        ]
        config = json.loads(source_config_params[-1][0])
        assert config["reddit"]["broader"] == ["ok_subreddit"]

    @patch("engine.promoter.load_topic_config", return_value={})
    def test_malformed_corroboration_json_does_not_crash_promotion(self, _mock_cfg):
        alert = {
            "subject_title": "Fourth Wing",
            "corroboration": "{not-json",
        }
        ref = {"asin": "B0BG96KPF5"}

        writes = build_promote_writes(
            topic_id=1, alert_id=10, source="kindle", ref=ref, alert=alert
        )

        source_config_params = [
            params for sql, params in writes if "UPDATE topic SET source_config" in sql
        ]
        assert source_config_params, "expected keepa source_config update"
        config = json.loads(source_config_params[-1][0])
        assert config["keepa"]["asins"] == {"B0BG96KPF5": "Fourth Wing"}
        assert "reddit" not in config


class TestAutoPromoteAlert:
    @patch("engine.promoter.subprocess")
    @patch("engine.promoter.get_cursor")
    @patch("engine.promoter.execute_query")
    @patch("engine.topic_resolver.create_topic", return_value=42)
    def test_promotes_new_alert(self, mock_create, mock_query, mock_cursor, mock_sub):
        mock_query.return_value = [
            {
                "id": 1,
                "status": "new",
                "source": "kindle",
                "source_ref": json.dumps({"asin": "B123"}),
                "subject_title": "Test Book",
                "subject_type": "book",
                "subject_author": "Author",
                "details": json.dumps({}),
            }
        ]
        ctx = MagicMock()
        mock_cursor.return_value.__enter__ = MagicMock(return_value=ctx)
        mock_cursor.return_value.__exit__ = MagicMock(return_value=False)

        result = auto_promote_alert(1)
        assert result == 42
        mock_create.assert_called_once_with(
            "Test Book", category="Books", return_meta=True
        )

    @patch("engine.promoter.execute_query")
    def test_skips_already_promoted(self, mock_query):
        mock_query.return_value = [
            {
                "id": 1,
                "status": "promoted",
                "source": "kindle",
                "source_ref": "{}",
                "subject_title": "Test",
                "subject_type": "book",
                "details": "{}",
            }
        ]
        result = auto_promote_alert(1)
        assert result is None

    @patch("engine.promoter.execute_query")
    def test_skips_likely_promo(self, mock_query):
        mock_query.return_value = [
            {
                "id": 1,
                "status": "new",
                "source": "kindle",
                "source_ref": "{}",
                "subject_title": "Promo Book",
                "subject_type": "book",
                "details": json.dumps({"is_likely_promo": True}),
            }
        ]
        result = auto_promote_alert(1)
        assert result is None

    @patch("engine.promoter.execute_query")
    def test_skips_when_not_found(self, mock_query):
        mock_query.return_value = []
        result = auto_promote_alert(1)
        assert result is None

    @patch("engine.promoter.AUTO_PROMOTE_HIGH", False)
    @patch("engine.promoter.execute_query")
    def test_skips_when_disabled(self, mock_query):
        result = auto_promote_alert(1)
        assert result is None
        mock_query.assert_not_called()

    @patch("engine.promoter.execute_write")
    @patch("engine.promoter.get_cursor")
    @patch("engine.promoter.execute_query")
    @patch("engine.topic_resolver.create_topic", return_value=(77, True))
    def test_cleans_up_only_new_topic_when_transaction_fails(
        self, _mock_create, mock_query, mock_cursor, mock_write
    ):
        mock_query.return_value = [
            {
                "id": 1,
                "status": "new",
                "source": "kindle",
                "source_ref": json.dumps({"asin": "B123"}),
                "subject_title": "Test Book",
                "subject_type": "book",
                "details": json.dumps({}),
            }
        ]
        ctx = MagicMock()
        ctx.execute.side_effect = RuntimeError("boom")
        mock_cursor.return_value.__enter__ = MagicMock(return_value=ctx)
        mock_cursor.return_value.__exit__ = MagicMock(return_value=False)

        result = auto_promote_alert(1)

        assert result is None
        mock_write.assert_called_once_with("DELETE FROM topic WHERE id = %s", [77])

    @patch("builtins.open")
    @patch("engine.promoter.subprocess.Popen")
    @patch("engine.promoter.get_cursor")
    @patch("engine.promoter.execute_query")
    @patch("engine.topic_resolver.create_topic", return_value=(42, False))
    def test_spawns_single_setup_flow_after_promotion(
        self, _mock_create, mock_query, mock_cursor, mock_popen, mock_open
    ):
        mock_query.return_value = [
            {
                "id": 1,
                "status": "new",
                "source": "kindle",
                "source_ref": json.dumps({"asin": "B123"}),
                "subject_title": "Test Book",
                "subject_type": "book",
                "details": json.dumps({}),
            }
        ]
        ctx = MagicMock()
        mock_cursor.return_value.__enter__ = MagicMock(return_value=ctx)
        mock_cursor.return_value.__exit__ = MagicMock(return_value=False)
        setup_log = MagicMock()
        mock_open.return_value = setup_log

        result = auto_promote_alert(1)

        assert result == 42
        mock_popen.assert_called_once_with(
            [promoter_mod.PYTHON, "-m", "scripts.setup_topic", "42"],
            stdout=setup_log,
            stderr=setup_log,
        )
        setup_log.close.assert_called_once_with()
