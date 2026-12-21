"""Thin HTTP client for the PolicyLens API. The dashboard and the application read and write everything
through the API -- they never open the database themselves.

`token` (optional) is a staff session token from POST /auth/login; it is sent as a bearer token. The
client keeps it in memory only."""
from __future__ import annotations

import os
from typing import Any, Optional

import requests

DEFAULT_API_URL = "http://127.0.0.1:8000"


class ApiError(RuntimeError):
    def __init__(self, message: str, status_code: Optional[int] = None, details: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.details = details


class PolicyLensClient:
    def __init__(self, base_url: Optional[str] = None, timeout: float = 30.0, session: Any = None,
                 token: Optional[str] = None):
        self.base_url = (base_url or os.environ.get("POLICYLENS_API_URL", DEFAULT_API_URL)).rstrip("/")
        self.timeout = timeout
        self.token = token
        self._http = session or requests.Session()

    # ---- transport ---------------------------------------------------------------

    def _request(self, method: str, path: str, *, params: Optional[dict] = None, json: Any = None,
                 files: Any = None, data: Optional[dict] = None, raw: bool = False, timeout: Optional[float] = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        url, timeout = f"{self.base_url}{path}", timeout or self.timeout
        try:
            if method == "GET":  # .get, and headers only when needed: the contract the dashboard tests' fakes use
                r = self._http.get(url, params=params, timeout=timeout, **({"headers": headers} if headers else {}))
            else:
                r = self._http.request(method, url, params=params, json=json, files=files, data=data,
                                       headers=headers, timeout=timeout)
        except requests.RequestException as e:
            raise ApiError(f"Cannot reach the PolicyLens API at {self.base_url}: {e}") from e
        if r.status_code >= 400:
            details = None
            try:
                body = r.json()
                msg = body["error"]["message"]
                details = body.get("details")
            except Exception:
                msg = r.text[:200]
            if details and r.status_code == 422:
                msg = "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}" for d in details[:5]) or msg
            raise ApiError(f"{method} {path} -> {r.status_code}: {msg}", r.status_code, details)
        if r.status_code == 204:
            return None
        return r.content if raw else r.json()

    def _get(self, path: str, **params) -> Any:
        return self._request("GET", path, params=params)

    # ---- reviewer dashboard (unchanged API, used by frontend/dashboard/app.py) ----

    def health(self) -> bool:
        try:
            return self._get("/health").get("status") == "ok"
        except ApiError:
            return False

    def policies(self, **filters) -> list[dict]:
        items, page = [], 1
        while True:
            body = self._get("/policies", page=page, page_size=200, **filters)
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

    # ---- auth ------------------------------------------------------------------------

    def auth_status(self) -> dict:
        return self._get("/auth/status")

    def login(self, username: str, password: str) -> dict:
        return self._request("POST", "/auth/login", json={"username": username, "password": password})

    def setup_admin(self, username: str, password: str, setup_token: str, display_name: str = "") -> dict:
        return self._request("POST", "/auth/setup", json={"username": username, "password": password,
                                                          "setup_token": setup_token, "display_name": display_name or None})

    def logout(self) -> None:
        self._request("POST", "/auth/logout")

    def me(self) -> dict:
        return self._get("/auth/me")

    def change_password(self, current: str, new: str) -> None:
        self._request("POST", "/auth/change-password", json={"current_password": current, "new_password": new})

    def users(self) -> list[dict]:
        return self._get("/users")

    def create_user(self, username: str, password: str, role: str, display_name: str = "") -> dict:
        return self._request("POST", "/users", json={"username": username, "password": password, "role": role,
                                                     "display_name": display_name or None})

    def update_user(self, user_id: int, **changes) -> dict:
        return self._request("PATCH", f"/users/{user_id}", json=changes)

    def reset_password(self, user_id: int, new_password: str) -> None:
        self._request("POST", f"/users/{user_id}/reset-password", json={"new_password": new_password})

    # ---- consultations and documents -------------------------------------------------

    def consultation(self, policy_id: int) -> dict:
        return self._get(f"/consultations/{policy_id}")

    def create_consultation(self, **fields) -> dict:
        return self._request("POST", "/policies", json=fields)

    def update_consultation(self, policy_id: int, **fields) -> dict:
        return self._request("PATCH", f"/policies/{policy_id}", json=fields)

    def publish(self, policy_id: int) -> dict:
        return self._request("POST", f"/policies/{policy_id}/publish")

    def close(self, policy_id: int) -> dict:
        return self._request("POST", f"/policies/{policy_id}/close")

    def upload_document(self, policy_id: int, filename: str, content: bytes) -> dict:
        return self._request("POST", f"/policies/{policy_id}/documents", files={"file": (filename, content)}, timeout=120)

    def document_versions(self, policy_id: int) -> list[dict]:
        return self._get(f"/policies/{policy_id}/documents")

    def document_version(self, policy_id: int, version_id: int) -> dict:
        return self._get(f"/policies/{policy_id}/documents/{version_id}")

    # ---- imports -----------------------------------------------------------------------

    def preview_dataset(self, policy_id: int, filename: str, content: bytes) -> dict:
        return self._request("POST", f"/policies/{policy_id}/imports/preview", files={"file": (filename, content)}, timeout=120)

    def import_dataset(self, policy_id: int, filename: str, content: bytes, mapping: dict) -> dict:
        data = {k: v for k, v in mapping.items() if v}
        return self._request("POST", f"/policies/{policy_id}/imports", files={"file": (filename, content)}, data=data,
                             timeout=600)

    def import_runs(self, policy_id: int) -> list[dict]:
        return self._get(f"/policies/{policy_id}/import-runs", page_size=100)["items"]

    # ---- analysis ----------------------------------------------------------------------

    def start_analysis(self, policy_id: int, force_recluster: bool = False) -> dict:
        return self._request("POST", f"/policies/{policy_id}/analysis-jobs", json={"force_recluster": force_recluster})

    def analysis_status(self, policy_id: int) -> dict:
        return self._get(f"/policies/{policy_id}/analysis/status")

    def analysis_jobs(self, policy_id: int, limit: int = 20) -> list[dict]:
        return self._get(f"/policies/{policy_id}/analysis-jobs", limit=limit)

    def analysis_job(self, job_id: int) -> dict:
        return self._get(f"/analysis-jobs/{job_id}")

    def system_info(self) -> dict:
        return self._get("/system/info")

    # ---- analytics and reports ------------------------------------------------------------

    def sections(self, policy_id: int) -> dict:
        return self._get(f"/policies/{policy_id}/review/sections")

    def download(self, policy_id: int, kind: str, fmt: str) -> bytes:
        return self._request("GET", f"/policies/{policy_id}/reports/{kind}.{fmt}", raw=True, timeout=180)

    # ---- public portal ------------------------------------------------------------------

    def public_consultations(self) -> list[dict]:
        return self._get("/public/consultations")

    def public_consultation(self, policy_id: int) -> dict:
        return self._get(f"/public/consultations/{policy_id}")

    def submit_feedback(self, policy_id: int, **payload) -> dict:
        return self._request("POST", f"/public/consultations/{policy_id}/feedback", json=payload)
