"""Проверка токена сайта. Игровой API не хранит пароль или сам токен."""

from collections import OrderedDict
from functools import lru_cache
from threading import Lock
from time import monotonic
from typing import Annotated

import httpx
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials

from app.config import Settings, get_settings
from app.dependencies import bearer
from app.security import digest
from app.services import AuthError

ME_URL = "https://gamezavod.com/api/auth/me"
VERIFY_SECONDS = 30


def verify_token(token: str) -> str:
    try:
        response = httpx.get(
            ME_URL,
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
            follow_redirects=False,
        )
    except httpx.HTTPError:
        raise AuthError(503, "Сервис входа временно недоступен") from None
    if response.status_code in (401, 403):
        raise AuthError(response.status_code, "Не удалось подтвердить вход")
    if response.status_code != 200:
        raise AuthError(503, "Сервис входа временно недоступен")
    try:
        data = response.json()
    except ValueError:
        raise AuthError(502, "Ошибка ответа сервиса входа") from None
    account = data.get("id") if isinstance(data, dict) else None
    if (
        not isinstance(account, str)
        or not 1 <= len(account) <= 128
        or account.strip() != account
        or not account.isprintable()
    ):
        raise AuthError(502, "Сервис входа не подтвердил ID аккаунта")
    return account


class GameZavodVerifier:
    """Краткий кэш успешных проверок для частых игровых команд."""

    def __init__(self) -> None:
        self.cache: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self.lock = Lock()

    def account(self, token: str) -> str:
        key = digest(token)
        with self.lock:
            cached = self.cache.get(key)
            if cached and cached[0] > monotonic():
                return cached[1]
        account = verify_token(token)
        with self.lock:
            self.cache[key] = (monotonic() + VERIFY_SECONDS, account)
            self.cache.move_to_end(key)
            if len(self.cache) > 4096:
                self.cache.popitem(last=False)
        return account


@lru_cache
def get_verifier() -> GameZavodVerifier:
    return GameZavodVerifier()


def current_account(
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    verifier: Annotated[GameZavodVerifier, Depends(get_verifier)],
) -> str | None:
    if settings.game_auth_mode == "guest":
        if credentials is not None:
            raise AuthError(403, "Этот сервер работает в гостевом режиме")
        return None
    token = credentials.credentials if credentials else ""
    if (
        not 1 <= len(token) <= 8192
        or not token.isascii()
        or not token.isprintable()
        or " " in token
    ):
        raise AuthError(401, "Войдите в GameZavod")
    return verifier.account(token)
