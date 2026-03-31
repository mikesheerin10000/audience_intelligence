from __future__ import annotations

import logging

import requests

from config.settings import KEEPA_API_KEY

logger = logging.getLogger(__name__)

KEEPA_API_BASE = "https://api.keepa.com"
PRODUCT_BATCH_SIZE = 20


class KeepaQuotaExhausted(requests.RequestException):
    def __init__(
        self,
        message: str,
        *,
        tokens_left: int | None = None,
        refill_in_minutes: int | None = None,
        status_code: int | None = None,
    ):
        super().__init__(message)
        self.tokens_left = tokens_left
        self.refill_in_minutes = refill_in_minutes
        self.status_code = status_code


class KeepaClient:
    def __init__(self, api_key: str | None = None, raise_on_error: bool = True):
        self._api_key = api_key or KEEPA_API_KEY
        self._raise_on_error = raise_on_error
        self._tokens_left: int | None = None
        self._refill_in_minutes: int | None = None
        self._request_count = 0

    @property
    def tokens_left(self) -> int | None:
        return self._tokens_left

    @property
    def refill_in_minutes(self) -> int | None:
        return self._refill_in_minutes

    @property
    def request_count(self) -> int:
        return self._request_count

    @staticmethod
    def _parse_keepa_metadata(data: dict | None) -> tuple[int | None, int | None]:
        if not isinstance(data, dict):
            return None, None
        tokens_left = data.get("tokensLeft")
        refill_in = data.get("refillIn")
        try:
            parsed_tokens = (
                int(tokens_left) if isinstance(tokens_left, (int, float)) else None
            )
        except (TypeError, ValueError):
            parsed_tokens = None
        try:
            parsed_refill = (
                int(refill_in) if isinstance(refill_in, (int, float)) else None
            )
        except (TypeError, ValueError):
            parsed_refill = None
        return parsed_tokens, parsed_refill

    @classmethod
    def _quota_error_from_response(
        cls, response: requests.Response
    ) -> KeepaQuotaExhausted | None:
        data = None
        try:
            data = response.json()
        except ValueError:
            data = None

        tokens_left, refill_in = cls._parse_keepa_metadata(data)
        body_text = ""
        if isinstance(data, dict):
            message_parts = [
                str(data.get("error") or "").strip(),
                str(data.get("message") or "").strip(),
            ]
            body_text = " ".join(part for part in message_parts if part).strip()
        if not body_text:
            body_text = (response.text or "").strip()
        lowered = body_text.lower()
        exhausted = (
            (tokens_left is not None and tokens_left <= 0)
            or refill_in is not None
            or ("token" in lowered and "exhaust" in lowered)
            or ("token" in lowered and "refill" in lowered)
        )
        if not exhausted:
            return None
        message = body_text or "Keepa tokens exhausted"
        return KeepaQuotaExhausted(
            message,
            tokens_left=tokens_left,
            refill_in_minutes=refill_in,
            status_code=response.status_code,
        )

    def _request(self, path: str, params: dict, timeout: int = 30) -> dict | None:
        self._request_count += 1
        url = f"{KEEPA_API_BASE}/{path}"
        try:
            resp = requests.get(url, params=params, timeout=timeout)
            if resp.status_code >= 400:
                quota_exc = self._quota_error_from_response(resp)
                if quota_exc is not None:
                    self._tokens_left = quota_exc.tokens_left
                    self._refill_in_minutes = quota_exc.refill_in_minutes
                    raise quota_exc
                resp.raise_for_status()
            data = resp.json()
            self._tokens_left, self._refill_in_minutes = self._parse_keepa_metadata(
                data
            )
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
