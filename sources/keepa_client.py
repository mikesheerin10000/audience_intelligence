from __future__ import annotations

import logging

import requests

from config.settings import KEEPA_API_KEY

logger = logging.getLogger(__name__)

KEEPA_API_BASE = "https://api.keepa.com"
PRODUCT_BATCH_SIZE = 20


class KeepaClient:
    def __init__(self, api_key: str | None = None, raise_on_error: bool = True):
        self._api_key = api_key or KEEPA_API_KEY
        self._raise_on_error = raise_on_error
        self._tokens_left: int | None = None
        self._request_count = 0

    @property
    def tokens_left(self) -> int | None:
        return self._tokens_left

    @property
    def request_count(self) -> int:
        return self._request_count

    def _request(self, path: str, params: dict, timeout: int = 30) -> dict | None:
        self._request_count += 1
        url = f"{KEEPA_API_BASE}/{path}"
        try:
            resp = requests.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
            self._tokens_left = data.get("tokensLeft")
            return data
        except requests.RequestException as exc:
            logger.error("Keepa %s request failed: %s", path, exc)
            if self._raise_on_error:
                raise
            return None

    def fetch_bestsellers(self, node_id: str | int) -> list[str]:
        data = self._request(
            "bestsellers",
            {"key": self._api_key, "domain": 1, "category": node_id},
        )
        if data is None:
            return []
        logger.info("  Tokens remaining: %s", self._tokens_left)
        best_sellers = data.get("bestSellersList", {})
        return best_sellers.get("asinList", [])

    def fetch_products(self, asins: list[str]) -> list[dict]:
        if not asins:
            return []
        all_products: list[dict] = []
        for i in range(0, len(asins), PRODUCT_BATCH_SIZE):
            batch = asins[i : i + PRODUCT_BATCH_SIZE]
            data = self._request(
                "product",
                {
                    "key": self._api_key,
                    "domain": 1,
                    "asin": ",".join(batch),
                    "history": 1,
                    "rating": 1,
                },
                timeout=60,
            )
            if data is None:
                continue
            logger.info("  Tokens remaining: %s", self._tokens_left)
            products = data.get("products", [])
            if isinstance(products, list):
                all_products.extend(products)
        return all_products

    def fetch_product(self, asin: str) -> dict | None:
        results = self.fetch_products([asin])
        return results[0] if results else None
