from api.routes import kindle


def test_kindle_router_keeps_core_endpoint_paths():
    paths = {route.path for route in kindle.router.routes}

    assert "/api/kindle/search" in paths
    assert "/api/kindle/categories" in paths
    assert "/api/kindle/book/{asin}/summary" in paths
    assert "/api/kindle/book/{asin}/full" in paths
    assert "/api/discoveries/google-trends/track" in paths
    assert "/api/discoveries/youtube/track" in paths


def test_kindle_scan_defaults_share_same_bestseller_limit():
    import sources.kindle as kindle_source
    import scripts.scan_kindle_categories as scan_script

    assert kindle_source.BESTSELLER_LIMIT == scan_script.DEFAULT_TOP_N
