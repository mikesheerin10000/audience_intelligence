from api.routes import kindle


def test_kindle_router_keeps_core_endpoint_paths():
    paths = {route.path for route in kindle.router.routes}

    assert "/api/kindle/search" in paths
    assert "/api/kindle/categories" in paths
    assert "/api/kindle/book/{asin}/summary" in paths
    assert "/api/kindle/book/{asin}/full" in paths
    assert "/api/discoveries/google-trends/track" in paths
    assert "/api/discoveries/youtube/track" in paths
