from typing import Any, Literal

import httpx

from app.db import Instance


class SyncthingError(Exception):
    def __init__(self, message: str, kind: Literal["unreachable", "auth", "hostcheck", "http"], status: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.status = status


class SyncthingClient:
    def __init__(self, instance: Instance):
        self.instance = instance
        self._c = httpx.AsyncClient(
            base_url=instance.base_url,
            verify=instance.verify_tls,
            headers={"X-API-Key": instance.api_key, "Host": instance.host_header},
            timeout=10,
        )

    async def _request(self, method: str, path: str, *, timeout: Any = httpx.USE_CLIENT_DEFAULT, **kw) -> Any:
        try:
            r = await self._c.request(method, path, timeout=timeout, **kw)
        except httpx.HTTPError as e:
            raise SyncthingError(f"{type(e).__name__}: {e}", "unreachable") from e
        if r.status_code >= 400:
            if r.status_code == 403:
                kind = "hostcheck" if "Host check error" in r.text else "auth"
            elif r.status_code == 401:
                kind = "auth"
            else:
                kind = "http"
            raise SyncthingError(f"HTTP {r.status_code}: {r.text[:200]}", kind, r.status_code)
        try:
            return r.json()
        except ValueError:
            return None

    async def get(self, path: str, **params) -> Any:
        return await self._request("GET", path, params=params or None)

    async def post(self, path: str, json: Any = None, **params) -> Any:
        return await self._request("POST", path, json=json, params=params or None)

    async def put(self, path: str, json: Any) -> Any:
        return await self._request("PUT", path, json=json)

    async def patch(self, path: str, json: Any) -> Any:
        return await self._request("PATCH", path, json=json)

    async def delete(self, path: str, **params) -> Any:
        return await self._request("DELETE", path, params=params or None)

    async def events(self, since: int, timeout: int = 60) -> list[dict]:
        t = httpx.Timeout(10, read=timeout + 10)
        r = await self._request("GET", "/rest/events", timeout=t, params={"since": since, "timeout": timeout})
        return r or []

    async def aclose(self) -> None:
        await self._c.aclose()
