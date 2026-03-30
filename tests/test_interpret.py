from api.routes import interpret


def test_goodreads_avg_rating_uses_rating_specific_copy():
    message = interpret._interpret_metric("goodreads", "avg_rating", 4.3, None, None)

    assert "rating" in message.lower()
    assert "review" not in message.lower()


def test_goodreads_total_reviews_uses_review_activity_copy():
    message = interpret._interpret_metric("goodreads", "total_reviews", 42, None, None)

    assert "review" in message.lower()
