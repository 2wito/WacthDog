import hmac
from typing import Annotated

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

_header = APIKeyHeader(name="X-API-Key", auto_error=False)
GivenKey = Annotated[str | None, Security(_header)]


class ApiKeys:
    """Route dependencies that check the X-API-Key header."""

    def __init__(self, admin: str, sensor: str, open_access: bool = False) -> None:
        self._admin = admin
        self._sensor = sensor
        self._open_access = open_access

    async def require_admin(self, key: GivenKey) -> None:
        self._require(key, self._admin)

    async def require_sensor(self, key: GivenKey) -> None:
        self._require(key, self._sensor)

    async def require_any(self, key: GivenKey) -> None:
        self._require(key, self._admin, self._sensor)

    def _require(self, key: str | None, *accepted: str) -> None:
        if self._open_access:
            return
        given = (key or "").encode()
        # Compared in constant time, so timing does not reveal the key.
        if not any(hmac.compare_digest(given, valid.encode()) for valid in accepted):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Missing or invalid API key",
                headers={"WWW-Authenticate": "ApiKey"},
            )
