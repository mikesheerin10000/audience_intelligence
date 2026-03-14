from api.routes import kindle


def test_kindle_module_exposes_expected_public_api():
    expected = {
        "router",
        "_normalize_book_categories",
        "_build_book_summary",
        "_get_keepa_category_context",
    }

    assert expected.issubset(set(kindle.__all__))


def test_kindle_router_keeps_core_endpoint_paths():
    paths = {route.path for route in kindle.router.routes}

    assert "/api/kindle/search" in paths
    assert "/api/kindle/categories" in paths
    assert "/api/kindle/book/{asin}/summary" in paths
    assert "/api/kindle/book/{asin}/full" in paths
    assert "/api/discoveries/google-trends/track" in paths
    assert "/api/discoveries/youtube/track" in paths


def test_category_service_exports_normalization_api():
    from api.services.kindle_categories import normalize_book_categories

    assert callable(normalize_book_categories)


def test_kindle_module_is_package_compatible():
    assert hasattr(kindle, "__path__")
