"""Thin HTTP client for the PolicyLens API. The dashboard reads everything
through the API -- it never opens the database itself."""
from __future__ import annotations

import os
from typing import Any, Optional

import requests

DEFAULT_API_URL = "http://127.0.0.1:8000"


class ApiError(RuntimeError):
    pass


class PolicyLensClient:
    def __init__(self, base_url: Optional[str] = None, timeout: float = 30.0, session: Any = None):
        self.base_url = (base_url or os.environ.get("POLICYLENS_API_URL", DEFAULT_API_URL)).rstrip("/")
        self.timeout = timeout
        self._http = session or requests.Session()

    def _get(self, path: str, **params) -> Any:
        params = {k: v for k, v in params.items() if v not in (None, "")}
        try:
            r = self._http.get(f"{self.base_url}{path}", params=params, timeout=self.timeout)
        except requests.RequestException as e:
            raise ApiError(f"Cannot reach the PolicyLens API at {self.base_url}: {e}") from e
        if r.status_code != 200:
            try:
                msg = r.json()["error"]["message"]
            except Exception:
                msg = r.text[:200]
            raise ApiError(f"GET {path} -> {r.status_code}: {msg}")
        return r.json()

    def health(self) -> bool:
        try:
            return self._get("/health").get("status") == "ok"
        except ApiError:
            return False

    def policies(self) -> list[dict]:
        items, page = [], 1
        while True:
            body = self._get("/policies", page=page, page_size=200)
            items.extend(body["items"])
            if page >= body["total_pages"]:
                return items
            page += 1

    def overview(self, policy_id: int) -> dict:
        return self._get(f"/policies/{policy_id}/review/overview")

    def clusters(self, policy_id: int) -> dict:
        return self._get(f"/policies/{policy_id}/review/clusters")

    def terms(self, policy_id: int, top_n: int = 100, **filters) -> dict:
        return self._get(f"/policies/{policy_id}/review/terms", top_n=top_n, **filters)

    def comments(self, policy_id: int, page: int = 1, page_size: int = 25, **filters) -> dict:
        return self._get(f"/policies/{policy_id}/review/comments", page=page, page_size=page_size, **filters)

    def comment_detail(self, comment_id: int) -> dict:
        return self._get(f"/review/comments/{comment_id}")
